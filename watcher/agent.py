from langgraph.graph import END, START, StateGraph

from watcher.nodes import (
    assign_question_to_workers,
    subject_splitter,
    synthetizer,
    worker,
)
from watcher.state import WatcherState


def agent():
    graph = StateGraph(WatcherState)

    graph.add_node(subject_splitter)
    graph.add_node(worker)
    graph.add_node(synthetizer)

    graph.add_edge(START, "subject_splitter")
    graph.add_conditional_edges(
        "subject_splitter", assign_question_to_workers, ["worker"]
    )
    graph.add_edge("worker", "synthetizer")
    graph.add_edge("synthetizer", END)

    # Compile the workflow
    agent = graph.compile()
    return agent
