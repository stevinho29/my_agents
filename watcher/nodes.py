import os

from langchain.chat_models import init_chat_model
from langchain.messages import HumanMessage, SystemMessage
from langgraph.types import Send

from watcher.state import WatcherState, WorkerState

model = init_chat_model(
    os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6"), temperature=0
)

model_evaluator = init_chat_model("claude-opus-5-5", temperature=0)

SPLITTER_SYSTEM_PROMPT = """Tu es un assistant concis. tu dois découper le thème suivant en une liste de questions. pas plus de 10 questions
l'objectif est de pouvoir approfondir le sujet en répondant à ces questions. la réponse doit contenir uniquement les questions séparé par //
exemple: que signifie onirologie ? // l'onirologue soigne quoi // que signigie le style onirique"""


def subject_splitter(state: WatcherState) -> dict:
    """
    Split the subject into a list of questions.
    """

    result = model.invoke(
        [
            SystemMessage(content=SPLITTER_SYSTEM_PROMPT),
            HumanMessage(content=state["subject"]),
        ]
    )
    questions = result.content.split("//")
    return {"questions": questions}


WORKER_SYSTEM_PROMPT = """Tu es un assistant concis. tu dois me trouver les informations nécessaires sur une certaine question
la question fait partie d'un lot de questions dont les réponses seront alors synthétisées pour donner un rapport complet sur un sujet précis.
 toi tu ne réponds qu'à une seule question qui t'es présentée"""


def worker(state: WorkerState) -> dict:
    print(state["question"])
    answer = model.invoke(
        [
            SystemMessage(content=WORKER_SYSTEM_PROMPT),
            HumanMessage(content=state["question"]),
        ]
    )

    return {"answers": [answer.content]}


def evaluator():
    pass


def assign_question_to_workers(state: WatcherState) -> dict:
    """
    Assign each question to a worker.
    """

    return [Send("worker", {"question": s}) for s in state["questions"]]


SYNTHETIZER_SYSTEM_PROMPT = """Tu es un agent concis. tu me dois synthétiser un ensemble d'informations qui répondent chacune à une question
autour d'un même sujet. tu dois donc générer une synthèse cohérente et concise qui peut servir comme support de veille technologique"""


def synthetizer(state: WatcherState):
    """Synthesize full report from sections"""

    # List of completed sections
    answers = state["answers"]
    print(answers)
    # Format completed section to str to use as context for final sections
    report_sections = "\n\n---\n\n".join(answers)

    report = model.invoke(
        [
            SystemMessage(content=SYNTHETIZER_SYSTEM_PROMPT),
            HumanMessage(content=report_sections),
        ]
    )

    return {"report": report.content}
