import os

NO_UNSTAGED_FILE = "nothing to commit, working tree clean"
EXCLUSION_LIST = [
    ".env",
    ".venv",
    ".vscode/",
    ".pytest_cache/",
    ".deepeval/",
    ".langgraph_api/",
]
GIT_STATUS_COMMAND_TEXT = '(use"gitadd<file>..."toincludeinwhatwillbecommitted)'

# max number of LLM <-> tools round trips before forcing a final answer
MAX_TOOL_ROUNDS = 3

# USD per million tokens (input, output), used to estimate the cost of a run.
# Estimates only: check the current Anthropic pricing, override with MODEL_PRICES if needed.
MODEL_PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-4-6": (3.0, 15.0),
}

# Per-run alert thresholds (override with environment variables)
ALERT_MAX_COST_USD = float(os.environ.get("ALERT_MAX_COST_USD", "0.50"))
ALERT_MAX_RUN_LATENCY_S = float(os.environ.get("ALERT_MAX_RUN_LATENCY_S", "120"))

# invalid answers accepted when the user reviews the plan, then the plan is rejected
MAX_REVIEW_ATTEMPTS = 3
