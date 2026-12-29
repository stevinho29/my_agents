"""Metrics emitted as structured logs (event="metric"), aggregated downstream by run_id.

Tokens and latency per call are also visible in LangSmith traces; these logs make
them available in the log backend (dashboards, alerts).
"""

import functools
import time
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.errors import GraphInterrupt

from committer.const import ALERT_MAX_COST_USD, ALERT_MAX_RUN_LATENCY_S, MODEL_PRICES
from committer.log_config import format_log


def emit_metric(runtime: Any, name: str, value: float, unit: str, **fields) -> None:
    format_log(
        runtime,
        f"metric {name}",
        event="metric",
        metric=name,
        value=value,
        unit=unit,
        **fields,
    )


def emit_alert(runtime: Any, alert: str, text: str, **fields) -> None:
    """An alert is an ERROR log with event="alert": route it from the log backend."""
    format_log(runtime, text, "error", event="alert", alert=alert, **fields)


def check_run_alerts(
    runtime: Any, *, cost_usd: float | None, elapsed_ms: float, apply_failed: bool
) -> None:
    """Per-run thresholds. Rates (error rate) and percentiles (p95) need several
    runs: they are defined on the log backend / LangSmith, see ALERTS.md."""
    if cost_usd is not None and cost_usd > ALERT_MAX_COST_USD:
        emit_alert(
            runtime,
            "run_cost_high",
            f"Run cost {cost_usd} USD exceeds {ALERT_MAX_COST_USD}",
            value=cost_usd,
            threshold=ALERT_MAX_COST_USD,
        )
    if elapsed_ms / 1000 > ALERT_MAX_RUN_LATENCY_S:
        emit_alert(
            runtime,
            "run_latency_high",
            f"Run took {elapsed_ms / 1000:.1f}s, limit is {ALERT_MAX_RUN_LATENCY_S}s",
            value=elapsed_ms,
            threshold=ALERT_MAX_RUN_LATENCY_S * 1000,
        )
    if apply_failed:
        emit_alert(runtime, "apply_commits_failed", "apply_commits failed")


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Estimated USD cost, None when the model has no known price."""
    price = MODEL_PRICES.get(model)
    if price is None:
        return None
    return round((input_tokens * price[0] + output_tokens * price[1]) / 1_000_000, 6)


class UsageCallback(BaseCallbackHandler):
    """Collects token usage of LLM calls (with_structured_output hides usage_metadata)."""

    def __init__(self) -> None:
        self.input_tokens = 0
        self.output_tokens = 0

    def on_llm_end(self, response, **kwargs) -> None:
        for generations in response.generations:
            for generation in generations:
                usage = (
                    getattr(
                        getattr(generation, "message", None), "usage_metadata", None
                    )
                    or {}
                )
                self.input_tokens += usage.get("input_tokens", 0)
                self.output_tokens += usage.get("output_tokens", 0)


def timed_node(func):
    """Emit node_latency_ms for a node; `runtime` must be a parameter of the node."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        runtime = kwargs.get("runtime") or (args[1] if len(args) > 1 else None)
        state = args[0] if args else kwargs.get("state")
        start = time.perf_counter()
        status = "ok"
        try:
            result = func(*args, **kwargs)
            if isinstance(result, dict):
                # cumulated per run; a node can set elapsed_ms itself (reset)
                elapsed = (state or {}).get("elapsed_ms") or 0
                result.setdefault(
                    "elapsed_ms", elapsed + (time.perf_counter() - start) * 1000
                )
            return result
        except GraphInterrupt:
            status = "interrupted"
            raise
        except Exception as e:
            status = "error"
            emit_alert(
                runtime,
                "node_failed",
                f"Node {func.__name__} failed: {e}",
                node=func.__name__,
            )
            raise
        finally:
            emit_metric(
                runtime,
                "node_latency_ms",
                round((time.perf_counter() - start) * 1000, 1),
                "ms",
                node=func.__name__,
                status=status,
            )

    return wrapper
