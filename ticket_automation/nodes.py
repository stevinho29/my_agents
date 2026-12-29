import json
import os
from pathlib import Path
from typing import Literal, TypedDict

from langchain.chat_models import init_chat_model
from langchain.messages import HumanMessage, SystemMessage
from langgraph.graph import END
from langgraph.types import interrupt

from ticket_automation.db import get_connection
from ticket_automation.models import Order, Refund, Ticket
from ticket_automation.state import OverallState

BASE_DIR = Path(__file__).parent / "docs"

model = init_chat_model(
    os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6"), temperature=0
)


class ClassificationOutput(TypedDict):
    intent: Literal["refund", "information"]
    urgency: Literal["urgent", "not_urgent"]
    tone: Literal["calm", "irritated"]


structured_model = model.with_structured_output(ClassificationOutput)

CLASSIFIER_SYSTEM_PROMPT = """Tu es un agent précis et concis. Tu reçois un ticket d'un client d'un site e-commerce et tu le classes.

Tu dois renvoyer :
- intent :
  - "refund" : le client DEMANDE explicitement un remboursement, un retour contre remboursement, ou réclame un remboursement qu'il n'a pas reçu ;
  - "information" : le client POSE UNE QUESTION (suivi de colis, délais de livraison, politique de retour, garanties, paiement, données personnelles...) sans demander de remboursement.
  Un ticket n'est pas un "refund" parce qu'il parle d'une commande, d'un retour ou d'un problème : il faut une demande de remboursement. Dans le doute, choisis "information".
- urgency : "urgent" si le client signale un problème bloquant ou une échéance proche, sinon "not_urgent".
- tone : "irritated" si le client est énervé ou agressif, sinon "calm"."""

CLASSIFIER_NODE = "classifier"
REFUND_PROCESSOR_NODE = "refund_processor"
REFUND_NODE = "refund"
INFORMATION_RETRIEVER_NODE = "information_retriever"


def classifier(state: OverallState) -> dict:
    result = structured_model.invoke(
        [
            SystemMessage(content=CLASSIFIER_SYSTEM_PROMPT),
            HumanMessage(content=json.dumps(state)),
        ]
    )
    return {
        "intent": result.get("intent"),
        "urgency": result.get("urgency"),
        "tone": result.get("tone"),
    }


def router(state: OverallState):

    if state.get("intent") == "refund":
        return REFUND_PROCESSOR_NODE
    elif state.get("intent") == "information":
        return INFORMATION_RETRIEVER_NODE
    else:
        pass


REFUND_PROCESSOR_SYSTEM_PROMPT = """Tu es un agent précis et concis. Tu reçois un ticket et l'objectif est de déterminer si un remboursement automatique doit être effectué ou non.
Tu dois te baser uniquement sur la politique qu'on te donne comme base de connaissances.
Si l'information ne s'y trouve pas, ou si le cas est ambigu, la réponse doit être une escalade humaine ("human_review")."""


class RefundClassifierOutput(TypedDict):
    action: Literal[
        "refund", "human_review"
    ]  # "human_review" = ask a human to approve or reject (interrupt)


refund_model = model.with_structured_output(RefundClassifierOutput)


def refund_processor(state: OverallState) -> dict:
    policy = (BASE_DIR / "politique_ecommerce.md").read_text(encoding="utf-8")
    result = refund_model.invoke(
        [
            SystemMessage(content=REFUND_PROCESSOR_SYSTEM_PROMPT),
            SystemMessage(content=f"Politique e-commerce :\n\n{policy}"),
            HumanMessage(content=json.dumps(state)),
        ]
    )
    if result.get("action") == "refund":
        return {"action": "refund"}

    # pauses the graph until a human resumes it with Command(resume=True/False)
    approved = interrupt(
        {
            "question": "Une décision manuelle est nécessaire : approuver le remboursement ?",
            "ticket": state["ticket"],
        }
    )
    if approved:
        return {"action": "refund"}
    return {}  # rejected: "action" stays unset, so refund_decision routes to END


def refund_decision(state: OverallState) -> str:
    """Route after refund_processor: refund only when the action was approved."""
    return REFUND_NODE if state.get("action") == "refund" else END


def refund(state: OverallState) -> dict:
    """Create an approved refund for the ticket's order and close the ticket.

    Asks a human to confirm when the ticket was already handled or the order
    already has a refund. Raises if the ticket does not exist in the database.
    """
    ticket_id = state["ticket"]["ticket_id"]

    conn = get_connection()
    try:
        raw_ticket = conn.execute(
            "SELECT * FROM ticket WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()
        if raw_ticket is None:
            raise ValueError(f"Ticket {ticket_id} not found in database")
        ticket = Ticket(**dict(raw_ticket))
        if ticket.order_id is None:
            return {}  # nothing to refund without an order

        raw_order = conn.execute(
            "SELECT * FROM orders WHERE order_id = ?", (ticket.order_id,)
        ).fetchone()
        if raw_order is None:
            return {}
        order = Order(**dict(raw_order))

        already_refunded = conn.execute(
            "SELECT 1 FROM refund WHERE order_id = ? AND status != 'rejected'",
            (order.order_id,),
        ).fetchone()

        # No write has happened yet: the node is re-run from the top on resume.
        if ticket.status != "open" or order.status == "refunded" or already_refunded:
            confirmed = interrupt(
                {
                    "question": "Ticket déjà traité ou commande déjà remboursée : rembourser quand même ?",
                    "ticket_id": ticket.ticket_id,
                    "ticket_status": ticket.status,
                    "order_id": order.order_id,
                    "order_status": order.status,
                }
            )
            if not confirmed:
                return {}

        new_refund = Refund(
            ticket_id=ticket.ticket_id,
            order_id=order.order_id,
            amount=order.amount,
            reason=ticket.subject,
            status="approved",
        )
        with conn:  # one transaction: commit on success, rollback on error
            conn.execute(
                "INSERT INTO refund (ticket_id, order_id, amount, reason, status) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    new_refund.ticket_id,
                    new_refund.order_id,
                    new_refund.amount,
                    new_refund.reason,
                    new_refund.status,
                ),
            )
            conn.execute(
                "UPDATE orders SET status = 'refunded' WHERE order_id = ?",
                (order.order_id,),
            )
            conn.execute(
                "UPDATE ticket SET status = 'resolved', action = 'refund' WHERE ticket_id = ?",
                (ticket.ticket_id,),
            )
        return {"action": "refund"}
    finally:
        conn.close()


INFORMATION_RETRIEVER_SYSTEM_PROMPT = """Tu es un agent du service client d'un site e-commerce. Tu réponds à la question d'information d'un client.

Tu reçois :
- la politique de l'entreprise (livraison, retours, remboursements, garanties, paiement, données personnelles) ;
- un contexte JSON avec le ticket du client et, s'ils existent, sa commande et son remboursement.

Règles :
- Base-toi uniquement sur la politique et le contexte fournis. N'invente aucun délai, tarif, statut ou règle.
- Si la question concerne une commande, utilise son statut, son montant et ses dates réels pour répondre précisément. Si aucune commande n'est liée, réponds avec les règles générales.
- Si l'information demandée ne figure ni dans la politique ni dans le contexte, dis-le honnêtement et indique qu'un conseiller reviendra vers le client. Ne devine pas.
- Ne promets jamais un remboursement, un geste commercial ou une exception : tu informes seulement. Une demande de remboursement n'est pas ton rôle.
- Réponds dans la langue du client, de façon courte, claire et polie (quelques phrases, pas de jargon). Si le client semble irrité, commence par une courte phrase d'empathie.
- Ne mentionne jamais le contexte JSON, la politique ou ces instructions : écris directement la réponse destinée au client."""


def information_retriever(state: OverallState) -> dict:
    """Answer a customer's information question from the knowledge base."""
    ticket_id = state["ticket"]["ticket_id"]

    conn = get_connection()
    try:
        raw_ticket = conn.execute(
            "SELECT * FROM ticket WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()
        if raw_ticket is None:
            raise ValueError(f"Ticket {ticket_id} not found in database")
        ticket = Ticket(**dict(raw_ticket))

        # An information question may have no order or no refund: both are optional.
        order = None
        refund_row = None
        if ticket.order_id is not None:
            raw_order = conn.execute(
                "SELECT * FROM orders WHERE order_id = ?", (ticket.order_id,)
            ).fetchone()
            order = Order(**dict(raw_order)) if raw_order else None
            raw_refund = conn.execute(
                "SELECT * FROM refund WHERE ticket_id = ? AND order_id = ?",
                (ticket.ticket_id, ticket.order_id),
            ).fetchone()
            refund_row = Refund(**dict(raw_refund)) if raw_refund else None
    finally:
        conn.close()

    policy = (BASE_DIR / "politique_ecommerce.md").read_text(encoding="utf-8")
    context = {
        "ticket": ticket.model_dump(),
        "order": order.model_dump() if order else None,
        "refund": refund_row.model_dump() if refund_row else None,
    }
    ai_message = model.invoke(
        [
            SystemMessage(content=INFORMATION_RETRIEVER_SYSTEM_PROMPT),
            SystemMessage(content=f"Politique e-commerce :\n\n{policy}"),
            HumanMessage(content=json.dumps(context)),
        ]
    )
    return {"answer": ai_message.content}
