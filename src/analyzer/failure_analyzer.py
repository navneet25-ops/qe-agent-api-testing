"""AI Failure Analyzer.

Triage failed API test execution results into structured ``FailureAnalysis``
objects with root-cause category, hypothesis, confidence, and recommended fix.

By default, triage is fully deterministic (no Cursor CLI, zero credits
consumed). Pass ``use_ai=True`` to route through Cursor CLI's headless
``agent -p`` command — **this consumes Cursor tokens/credits**.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.agent.cursor_client import CursorClient, CursorClientError
from src.agent.model_router import ModelRouter
from src.models.contracts import ExecutionResult, FailureAnalysis
from src.tracking.ai_budget import DEFAULT_OUTPUT_TOKEN_RESERVE, record_ai_usage, resolve_usage_tokens
from src.tracking.exceptions import BudgetExceededError

VALID_CATEGORIES = {
    "Application Bug",
    "Contract/Schema Mismatch",
    "Auth/Permission Error",
    "Test Data / State Dependency",
    "Environment/Timeout",
}

MAX_AI_RETRIES = 2

_PROMPT_TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "config" / "prompt_templates" / "failure_analysis.txt"


def _load_system_prompt() -> str:
    """Load the versioned failure analysis system prompt template."""
    if _PROMPT_TEMPLATE_PATH.exists():
        return _PROMPT_TEMPLATE_PATH.read_text(encoding="utf-8")
    return ""


def _build_ai_prompt(results: list[dict[str, Any]]) -> str:
    """Build the full prompt for Cursor CLI failure triage.

    This prompt is sent to Cursor CLI and **consumes tokens**.
    """
    system_prompt = _load_system_prompt()
    results_text = json.dumps(results, indent=2)

    return (
        f"{system_prompt}\n\n"
        f"Triage these failed test results:\n{results_text}\n\n"
        f"Output: JSON array only."
    )


def _parse_ai_output(raw_output: str) -> list[dict[str, Any]]:
    """Parse a JSON array of failure analyses from Cursor CLI output.

    Strips common markdown fences and trailing prose before parsing.
    Cursor CLI wraps output in a {"type":"result","result":"[...]"} envelope;
    the inner result string is extracted before parsing.
    Raises ValueError if the output is not valid JSON or not a list.
    """
    text = raw_output.strip()

    if text.startswith("```"):
        lines = text.split("\n")
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    data = json.loads(text)

    # Cursor CLI wraps output in an envelope with a "result" string field.
    if isinstance(data, dict):
        if data.get("is_error"):
            raise ValueError(f"Cursor CLI returned an error: {data.get('error', 'unknown')}")
        inner = data.get("result")
        if isinstance(inner, str):
            text = inner
        else:
            raise ValueError(f"Expected a JSON array, got {type(data).__name__}")

    parsed = json.loads(text)
    if not isinstance(parsed, list):
        raise ValueError(f"Expected a JSON array, got {type(parsed).__name__}")
    return parsed


def _deterministic_categorize(result: dict[str, Any]) -> FailureAnalysis:
    """Categorize a failed result deterministically (zero Cursor credits).

    Heuristics based on status code, schema errors, and error messages.
    """
    test_id = result.get("test_id", "unknown")
    actual_status = result.get("actual_status_code")
    schema_errors = result.get("schema_errors") or []
    request_snapshot = result.get("request_snapshot") or {}
    response_snapshot = result.get("response_snapshot") or {}

    status_str = str(actual_status) if actual_status is not None else "unknown"

    # Determine category by heuristic
    if actual_status is None:
        # Connection error / timeout → Environment/Timeout
        category = "Environment/Timeout"
        hypothesis = "Request could not reach the server (connection error, timeout, or service unavailable)."
        confidence = 0.85
        fix = "Check network connectivity, verify the base URL is reachable, and confirm the sandbox/server is running."
    elif actual_status >= 500:
        category = "Application Bug"
        hypothesis = f"Server returned HTTP {status_str}, indicating an unhandled server-side error or crash."
        confidence = 0.9
        fix = "Inspect server logs for stack traces, reproduce with the failing payload, and fix the backend code."
    elif actual_status in (401, 403):
        category = "Auth/Permission Error"
        hypothesis = f"Server returned HTTP {status_str}, indicating missing or invalid authentication/authorization credentials."
        confidence = 0.9
        fix = "Verify auth token validity, check header name/format, and confirm the test user has required permissions."
    elif actual_status == 404:
        category = "Test Data / State Dependency"
        hypothesis = f"Server returned HTTP {status_str}, indicating the requested resource was not found (bad test data or missing setup)."
        confidence = 0.8
        fix = "Verify seeded IDs exist, check path parameter substitution, and ensure test data setup ran before execution."
    elif schema_errors:
        category = "Contract/Schema Mismatch"
        hypothesis = f"Response body does not match expected schema: {'; '.join(schema_errors[:2])}"
        confidence = 0.85
        fix = "Update the expected schema to match the actual response, or fix the backend to return the contracted shape."
    else:
        category = "Application Bug"
        hypothesis = f"Test failed with HTTP {status_str} for an unexpected reason."
        confidence = 0.5
        fix = "Review request/response snapshots and server logs to identify the root cause."

    return FailureAnalysis(
        test_id=test_id,
        failure_category=category,
        root_cause_hypothesis=hypothesis,
        confidence_level=confidence,
        recommended_fix=fix,
    )


class FailureAnalyzer:
    """Analyzer of failed test results.

    Supports two modes:

    - Deterministic (default, ``use_ai=False``): categorizes failures using
      heuristics based on status codes and schema errors. Zero Cursor tokens
      consumed.
    - AI-backed (``use_ai=True``): invokes Cursor CLI's headless ``agent -p``
      to triage failures. **Consumes Cursor tokens/credits.**
    """

    def __init__(self) -> None:
        self._cursor_client: CursorClient | None = None
        self._ai_used: bool = False
        self._last_telemetry: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def triage(
        self,
        results: list[dict[str, Any]],
        profile: str = "free",
        use_ai: bool = False,
        budget_router: ModelRouter | None = None,
    ) -> list[FailureAnalysis]:
        """Triage failed test execution results.

        Parameters
        ----------
        results:
            List of execution result dicts (from ``ExecutionResult.model_dump``).
        profile:
            Model profile name (telemetry labeling only).
        use_ai:
            When True, invokes Cursor CLI's ``agent -p`` to triage failures.
            **Consumes Cursor tokens/credits.** When False (default), uses
            deterministic offline categorization (zero credits).

        Returns
        -------
        list[FailureAnalysis]
            Pydantic-validated failure analyses for each failed result.

        Raises
        ------
        CursorClientError
            If ``use_ai=True`` and Cursor CLI is unavailable or fails.
        """
        # Filter only failed results — never send passing tests to AI
        failed_results = [r for r in results if r.get("status") == "FAILED"]

        if not failed_results:
            return []

        if use_ai:
            return self._triage_via_ai(failed_results, profile, budget_router=budget_router)

        # Deterministic offline path (zero Cursor credits).
        return [_deterministic_categorize(r) for r in failed_results]

    # ------------------------------------------------------------------
    # AI-backed triage (consumes Cursor tokens)
    # ------------------------------------------------------------------
    def _triage_via_ai(
        self,
        failed_results: list[dict[str, Any]],
        profile: str,
        *,
        budget_router: ModelRouter | None = None,
    ) -> list[FailureAnalysis]:
        """Triage failures via Cursor CLI headless invocation.

        **Consumes Cursor tokens/credits.** Only called when use_ai=True.
        """
        self._cursor_client = CursorClient(model="auto" if profile == "free" else profile)

        prompt = _build_ai_prompt(failed_results)

        # Bounded retry: on Pydantic validation error, feed error back to
        # Cursor CLI and retry (max MAX_AI_RETRIES). Each attempt consumes
        # additional tokens.
        last_error: str | None = None
        for attempt in range(MAX_AI_RETRIES + 1):
            try:
                if budget_router is not None:
                    selection = budget_router.ensure_ai_call_allowed(
                        ModelRouter.STAGE_TRIAGE,
                        profile,
                        prompt,
                        output_token_reserve=DEFAULT_OUTPUT_TOKEN_RESERVE,
                    )
                    if selection.downgraded:
                        profile = selection.profile
                    self._cursor_client = CursorClient(model=selection.model)

                raw_output = self._cursor_client.generate(prompt)
                raw_analyses = _parse_ai_output(raw_output)

                telemetry = self._cursor_client.parse_telemetry(raw_output)
                in_t, out_t, estimated = resolve_usage_tokens(prompt, raw_output, telemetry)
                record_ai_usage(budget_router, profile, in_t, out_t)

                validated: list[FailureAnalysis] = []
                seen: set[str] = set()
                for raw in raw_analyses:
                    try:
                        fa = FailureAnalysis(
                            test_id=raw["test_id"],
                            failure_category=raw["failure_category"],
                            root_cause_hypothesis=raw["root_cause_hypothesis"],
                            confidence_level=float(raw["confidence_level"]),
                            recommended_fix=raw["recommended_fix"],
                        )
                    except Exception:
                        continue

                    if fa.test_id in seen:
                        continue
                    seen.add(fa.test_id)
                    validated.append(fa)

                self._ai_used = True
                self._last_telemetry = {
                    "profile": profile,
                    "source": telemetry.get("source", "cursor_cli_json"),
                    "estimated": estimated,
                    "input_tokens": in_t,
                    "output_tokens": out_t,
                    "total_tokens": in_t + out_t,
                    "ai_used": True,
                }
                return validated

            except BudgetExceededError:
                raise
            except (CursorClientError, json.JSONDecodeError, ValueError, Exception) as exc:
                last_error = str(exc)
                if attempt < MAX_AI_RETRIES:
                    prompt = (
                        f"{prompt}\n\n"
                        f"The previous output failed validation. Error: {last_error}\n"
                        f"Re-emit ONLY a corrected JSON array of failure analyses."
                    )
                    continue
                # Exhausted retries — fall back to deterministic categorization.
                break

        # Fall back to deterministic categorization after AI retries exhausted.
        return [_deterministic_categorize(r) for r in failed_results]

    # ------------------------------------------------------------------
    # Telemetry
    # ------------------------------------------------------------------
    @property
    def ai_used(self) -> bool:
        """Return True if AI-backed triage was used (not deterministic fallback)."""
        return self._ai_used

    @property
    def telemetry(self) -> dict[str, Any]:
        """Return the last token-count summary."""
        tel = self._last_telemetry
        return {
            "profile": tel.get("profile", "free"),
            "source": tel.get("source", "local_tiktoken_estimate"),
            "estimated": tel.get("estimated", True),
            "input_tokens": tel.get("input_tokens", 0),
            "output_tokens": tel.get("output_tokens", 0),
            "total_tokens": tel.get("total_tokens", 0),
            "ai_used": self._ai_used,
        }
