"""Shared helpers for pre-flight AI budget checks and post-call accounting."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.tracking.token_counter import count_tokens

if TYPE_CHECKING:
    from src.agent.model_router import ModelRouter

# Conservative default for output sizing when blocking before a Cursor call.
DEFAULT_OUTPUT_TOKEN_RESERVE = 2048


def estimate_call_tokens(prompt: str, output_reserve: int = DEFAULT_OUTPUT_TOKEN_RESERVE) -> tuple[int, int]:
    """Return (estimated_input, estimated_output) for a single Cursor invocation."""
    estimated_input = count_tokens(prompt).total_tokens
    return estimated_input, max(0, output_reserve)


def resolve_usage_tokens(
    prompt: str,
    raw_output: str,
    parse_telemetry: dict[str, Any],
) -> tuple[int, int, bool]:
    """Provider usage when present; otherwise tiktoken on prompt + output."""
    input_tokens = int(parse_telemetry.get("input_tokens") or 0)
    output_tokens = int(parse_telemetry.get("output_tokens") or 0)
    estimated = bool(parse_telemetry.get("estimated", True))

    if input_tokens <= 0:
        input_tokens = count_tokens(prompt).total_tokens
        estimated = True
    if output_tokens <= 0:
        output_tokens = count_tokens(raw_output, is_output=True).total_tokens
        estimated = True

    return input_tokens, output_tokens, estimated


def record_ai_usage(
    router: ModelRouter | None,
    profile: str,
    input_tokens: int,
    output_tokens: int,
) -> None:
    """Accumulate token/cost totals on the router tracker after a Cursor call."""
    if router is None or router.token_tracker is None:
        return
    cost_result = router.cost_calculator.compute_cost(profile, input_tokens, output_tokens)
    router.token_tracker.accumulate(input_tokens, output_tokens, cost_result.total_cost_usd)