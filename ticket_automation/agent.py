from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from ticket_automation.nodes import (
    CLASSIFIER_NODE,
    INFORMATION_RETRIEVER_NODE,
    REFUND_NODE,
    REFUND_PROCESSOR_NODE,
    classifier,
    information_retriever,
    refund,
    refund_decision,
    refund_processor,
    router,
)
from ticket_automation.seed import seed
from ticket_automation.state import OverallState

seed()


def agent():
    checkpointer = InMemorySaver()
    graph = StateGraph(OverallState)

    graph.add_node(information_retriever)
    graph.add_node(refund_processor)
    graph.add_node(classifier)
    graph.add_node(refund)

    # add edges
    graph.add_edge(START, CLASSIFIER_NODE)

    graph.add_conditional_edges(
        CLASSIFIER_NODE, router, [REFUND_PROCESSOR_NODE, INFORMATION_RETRIEVER_NODE]
    )
    graph.add_conditional_edges(
        REFUND_PROCESSOR_NODE, refund_decision, [REFUND_NODE, END]
    )
    graph.add_edge(INFORMATION_RETRIEVER_NODE, END)
    graph.add_edge(REFUND_NODE, END)
    result = graph.compile(checkpointer=checkpointer)
    return result
