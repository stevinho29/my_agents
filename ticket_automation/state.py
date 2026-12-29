from typing import Literal, TypedDict


class TicketInput(TypedDict):
    ticket_id: str
    customer_email: str  # sert à retrouver le client dans la base
    subject: str
    body: str  # le texte libre du client
    received_at: str  # date ISO


class OverallState(TypedDict):
    ticket: TicketInput
    intent: Literal["refund", "information"]
    urgency: Literal["urgent", "not_urgent"]
    tone: Literal["calm", "irritated"]
    action: Literal["human_review", "refund"]
    answer: str
