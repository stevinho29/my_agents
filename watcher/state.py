import operator
from typing import Annotated, TypedDict


class WatcherState(TypedDict):
    """
    State for the Watcher agent.
    """

    subject: str
    questions: list[str]
    answers: Annotated[list[str], operator.add]
    report: Annotated[str, "the output of the agent, a report on the subject"]


class WorkerState(TypedDict):
    question: str
    answers: list[str]
