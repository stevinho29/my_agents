import hashlib

from langgraph.graph import END, START, StateGraph

from committer.log_config import setup_logging
from committer.nodes import (
    MODEL_NAME,
    apply_commits,
    exclude_files,
    execute_tools,
    generate_list_of_commits,
    is_there_any_unstaged_file,
    path_analyser,
    rollback,
    route_after_apply,
    route_after_generation,
)
from committer.persistence import get_checkpointer, get_store
from committer.prompts import COMMIT_GENERATOR_SYSTEM_PROMPT
from committer.state import CommitterState

# short hash of the system prompt: traces can be grouped by prompt version
PROMPT_VERSION = hashlib.sha256(COMMIT_GENERATOR_SYSTEM_PROMPT.encode()).hexdigest()[:8]


def agent():
    setup_logging()
    graph = StateGraph(CommitterState)

    graph.add_node(path_analyser)
    graph.add_node(is_there_any_unstaged_file)
    graph.add_node(exclude_files)
    graph.add_node(generate_list_of_commits)
    graph.add_node(execute_tools)
    graph.add_node(apply_commits)
    graph.add_node(rollback)

    graph.add_edge(START, "path_analyser")
    graph.add_conditional_edges(
        "path_analyser", is_there_any_unstaged_file, ["exclude_files", END]
    )
    graph.add_edge("exclude_files", "generate_list_of_commits")
    graph.add_conditional_edges(
        "generate_list_of_commits",
        route_after_generation,
        ["execute_tools", "apply_commits"],
    )
    graph.add_edge("execute_tools", "generate_list_of_commits")
    graph.add_conditional_edges("apply_commits", route_after_apply, ["rollback", END])
    graph.add_edge("rollback", END)

    compiled = graph.compile(
        checkpointer=get_checkpointer(), store=get_store()
    ).with_config(
        run_name="committer",
        tags=["committer"],
        metadata={"model": MODEL_NAME, "prompt_version": PROMPT_VERSION},
    )
    return compiled
