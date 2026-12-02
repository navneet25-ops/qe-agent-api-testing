"""AI Test Case Generator (deterministic, offline).

Generates Pydantic-validated ``TestCase`` objects from a sliced OpenAPI spec
across multiple scenario categories:

- positive: valid request, expect 2xx
- negative: missing required field / invalid type / null, expect 4xx
- boundary: min/max lengths, numeric limits, empty arrays
- auth: missing/invalid Authorization header, expect 401/403
- schema: response schema validation target, expect 2xx

By default, generation is fully deterministic (no Cursor CLI, zero credits
consumed). Pass ``use_ai=True`` to route through Cursor CLI's headless
``agent -p`` command — **this consumes Cursor tokens/credits**.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.agent.cursor_client import CursorClient, CursorClientError
from src.agent.model_router import ModelRouter
from src.tracking.ai_budget import DEFAULT_OUTPUT_TOKEN_RESERVE, record_ai_usage, resolve_usage_tokens
from src.tracking.exceptions import BudgetExceededError
from src.api.spec_parser import list_endpoints
from src.models.contracts import TestCase
from src.tracking.token_counter import TokenCounter

# Default payload values per JSON schema type.
_TYPE_DEFAULTS: dict[str, Any] = {
    "string": "test_value",
    "integer": 1,
    "number": 1.5,
    "boolean": True,
    "array": ["item1"],
    "object": {},
}

# Boundary values per type used for boundary-value scenarios.
_TYPE_BOUNDARY: dict[str, Any] = {
    "string": "",
    "integer": 999999,
    "number": 999999.5,
    "boolean": False,
    "array": [],
    "object": {},
}

# Invalid (wrong-type) values per type used for negative scenarios.
_TYPE_INVALID: dict[str, Any] = {
    "string": 123,
    "integer": "not_an_integer",
    "number": "not_a_number",
    "boolean": "not_a_boolean",
    "array": "not_an_array",
    "object": "not_an_object",
}

VALID_CATEGORIES = {"positive", "negative", "boundary", "auth", "schema"}

# Maximum number of bounded JSON retry attempts when Cursor output fails
# Pydantic validation. Each retry consumes additional tokens.
MAX_AI_RETRIES = 2

# Location of the versioned system prompt template.
_PROMPT_TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "config" / "prompt_templates" / "test_generation.txt"


def _default_for_type(schema: dict[str, Any]) -> Any:
    """Return a default value for a JSON schema type."""
    if not isinstance(schema, dict):
        return None
    type_name = schema.get("type")
    if type_name in _TYPE_DEFAULTS:
        return _TYPE_DEFAULTS[type_name]
    if "$ref" in schema:
        return None
    return None


def _build_valid_payload(schema: Any) -> Any:
    """Build a valid request payload from a request-body schema."""
    if not isinstance(schema, dict):
        return None
    properties = schema.get("properties", {})
    required = set(schema.get("required", []))
    payload: dict[str, Any] = {}
    for prop_name, prop_schema in properties.items():
        if prop_name in required:
            payload[prop_name] = _default_for_type(prop_schema)
        else:
            payload[prop_name] = _default_for_type(prop_schema)
    return payload or None


def _build_boundary_payload(schema: Any) -> Any:
    """Build a boundary-value request payload from a request-body schema."""
    if not isinstance(schema, dict):
        return None
    properties = schema.get("properties", {})
    required = set(schema.get("required", []))
    payload: dict[str, Any] = {}
    for prop_name, prop_schema in properties.items():
        if prop_name in required:
            ptype = prop_schema.get("type") if isinstance(prop_schema, dict) else None
            payload[prop_name] = _TYPE_BOUNDARY.get(ptype, "")
    return payload or None


def _build_negative_payload(schema: Any) -> Any:
    """Build an invalid-type request payload (wrong type for a required field)."""
    if not isinstance(schema, dict):
        return None
    properties = schema.get("properties", {})
    required = set(schema.get("required", []))
    payload: dict[str, Any] = {}
    for prop_name, prop_schema in properties.items():
        if prop_name in required:
            ptype = prop_schema.get("type") if isinstance(prop_schema, dict) else None
            payload[prop_name] = _TYPE_INVALID.get(ptype, "invalid")
    return payload or None


def _missing_required_payload(schema: Any) -> Any:
    """Build a payload missing all required fields (negative scenario)."""
    if not isinstance(schema, dict):
        return None
    properties = schema.get("properties", {})
    required = set(schema.get("required", []))
    payload: dict[str, Any] = {}
    for prop_name in properties:
        if prop_name not in required:
            payload[prop_name] = _default_for_type(properties[prop_name])
    return payload or {}


def _has_auth(endpoint: dict[str, Any]) -> bool:
    """Return True if the endpoint declares an auth scheme."""
    return bool(endpoint.get("auth"))


def _expected_status_for(endpoint: dict[str, Any], category: str) -> int:
    """Pick an expected status code for a category."""
    responses = endpoint.get("responses", {}) or {}
    codes = list(responses.keys())
    success_codes = [int(c) for c in codes if c.startswith("2")]
    error_codes = [int(c) for c in codes if c.startswith("4")]
    server_codes = [int(c) for c in codes if c.startswith("5")]

    if category == "positive":
        return success_codes[0] if success_codes else 200
    if category in ("negative", "auth"):
        return error_codes[0] if error_codes else (401 if category == "auth" else 400)
    if category == "boundary":
        return server_codes[0] if server_codes else (error_codes[0] if error_codes else 400)
    if category == "schema":
        return success_codes[0] if success_codes else 200
    return 200


def _schema_for_status(endpoint: dict[str, Any], status: int) -> dict[str, Any] | None:
    """Extract the response schema for a given status code."""
    responses = endpoint.get("responses", {}) or {}
    key = str(status)
    if key in responses:
        return responses[key].get("schema")
    # Fall back to the first success response schema.
    for code, resp in responses.items():
        if code.startswith("2"):
            return resp.get("schema")
    return None


def _payload_signature(payload: Any) -> str:
    """Stable signature for a payload used in dedup keys."""
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def _load_system_prompt() -> str:
    """Load the versioned system prompt template."""
    if _PROMPT_TEMPLATE_PATH.exists():
        return _PROMPT_TEMPLATE_PATH.read_text(encoding="utf-8")
    return ""


def _build_ai_prompt(spec_slice: dict[str, Any], categories: list[str]) -> str:
    """Build the full prompt for Cursor CLI AI generation.

    Combines the system prompt template with the sliced OpenAPI spec and
    category instructions. This prompt is sent to Cursor CLI and **consumes
    tokens**.
    """
    system_prompt = _load_system_prompt()
    spec_text = json.dumps(spec_slice, indent=2)
    cat_list = ", ".join(sorted(categories))

    return (
        f"{system_prompt}\n\n"
        f"Generate test cases for these categories: {cat_list}\n\n"
        f"Sliced OpenAPI spec:\n{spec_text}\n\n"
        f"Output: JSON array only."
    )


def _parse_ai_output(raw_output: str) -> list[dict[str, Any]]:
    """Parse a JSON array of test cases from Cursor CLI output.

    Strips common markdown fences and trailing prose before parsing.
    Cursor CLI wraps output in a {"type":"result","result":"[...]"} envelope;
    the inner result string is extracted before parsing.
    Raises ValueError if the output is not valid JSON or not a list.
    """
    text = raw_output.strip()

    # Remove markdown code fences if present.
    if text.startswith("```"):
        lines = text.split("\n")
        # Drop the opening fence line.
        lines = lines[1:]
        # Drop the closing fence line if present.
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


class TestCaseGenerator:
    """Generator of Pydantic-validated TestCase objects.

    Supports two modes:

    - Deterministic (default, ``use_ai=False``): builds cases from JSON Schema
      types directly. Zero Cursor tokens consumed.
    - AI-backed (``use_ai=True``): invokes Cursor CLI's headless ``agent -p``
      to generate cases. **Consumes Cursor tokens/credits.**
    """

    def __init__(self) -> None:
        self.counter = TokenCounter()
        self.generated_at = datetime.now(timezone.utc).isoformat()
        self._cursor_client: CursorClient | None = None
        self._ai_used: bool = False
        self._last_telemetry: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def generate(
        self,
        spec_slice: dict[str, Any],
        categories: list[str] | None = None,
        profile: str = "free",
        use_ai: bool = False,
        budget_router: ModelRouter | None = None,
    ) -> list[TestCase]:
        """Generate test cases from a sliced OpenAPI spec.

        Parameters
        ----------
        spec_slice:
            A full or sliced OpenAPI spec dict (already dereferenced/stripped).
        categories:
            Subset of scenario categories to generate. Defaults to all five.
        profile:
            Model profile name (telemetry labeling only).
        use_ai:
            When True, invokes Cursor CLI's ``agent -p`` to generate cases.
            **Consumes Cursor tokens/credits.** When False (default), uses
            deterministic offline generation (zero credits).

        Returns
        -------
        list[TestCase]
            Pydantic-validated test cases.

        Raises
        ------
        CursorClientError
            If ``use_ai=True`` and Cursor CLI is unavailable or fails.
        """
        if categories is None:
            categories = sorted(VALID_CATEGORIES)
        categories = [c for c in categories if c in VALID_CATEGORIES]

        if use_ai:
            return self._generate_via_ai(spec_slice, categories, profile, budget_router=budget_router)

        # Deterministic offline path (zero Cursor credits).
        return self._generate_deterministic(spec_slice, categories)

    # ------------------------------------------------------------------
    # Deterministic generation (zero credits)
    # ------------------------------------------------------------------
    def _generate_deterministic(
        self,
        spec_slice: dict[str, Any],
        categories: list[str],
    ) -> list[TestCase]:
        endpoints = list_endpoints(spec_slice)
        raw_cases: list[dict[str, Any]] = []

        for ep in endpoints:
            method = ep["method"]
            path = ep["path"]
            request_body = ep.get("request_body") or {}
            body_schema = request_body.get("schema")
            body_required = request_body.get("required", False)
            auth = ep.get("auth", [])
            responses = ep.get("responses", {}) or {}

            for category in categories:
                case = self._build_case(
                    method=method,
                    path=path,
                    category=category,
                    body_schema=body_schema,
                    body_required=body_required,
                    auth=auth,
                    responses=responses,
                )
                if case is not None:
                    raw_cases.append(case)

        return self._validate_and_dedup(raw_cases)

    # ------------------------------------------------------------------
    # AI-backed generation (consumes Cursor tokens)
    # ------------------------------------------------------------------
    def _generate_via_ai(
        self,
        spec_slice: dict[str, Any],
        categories: list[str],
        profile: str,
        *,
        budget_router: ModelRouter | None = None,
    ) -> list[TestCase]:
        """Generate test cases via Cursor CLI headless invocation.

        **Consumes Cursor tokens/credits.** Only called when use_ai=True.
        """
        self._cursor_client = CursorClient(model="auto" if profile == "free" else profile)

        prompt = _build_ai_prompt(spec_slice, categories)

        # Bounded retry: on Pydantic validation error, feed error back to
        # Cursor CLI and retry (max MAX_AI_RETRIES). Each attempt consumes
        # additional tokens.
        last_error: str | None = None
        for attempt in range(MAX_AI_RETRIES + 1):
            try:
                if budget_router is not None:
                    selection = budget_router.ensure_ai_call_allowed(
                        ModelRouter.STAGE_GENERATION,
                        profile,
                        prompt,
                        output_token_reserve=DEFAULT_OUTPUT_TOKEN_RESERVE,
                    )
                    if selection.downgraded:
                        profile = selection.profile
                    self._cursor_client = CursorClient(model=selection.model)

                raw_output = self._cursor_client.generate(prompt)
                raw_cases = _parse_ai_output(raw_output)

                tel_raw = self._cursor_client.parse_telemetry(raw_output)
                in_t, out_t, estimated = resolve_usage_tokens(prompt, raw_output, tel_raw)
                self._ai_used = True
                self._last_telemetry = {
                    "profile": profile,
                    "source": tel_raw.get("source", "cursor_cli_json"),
                    "estimated": estimated,
                    "input_tokens": in_t,
                    "output_tokens": out_t,
                    "total_tokens": in_t + out_t,
                    "ai_used": True,
                }
                record_ai_usage(budget_router, profile, in_t, out_t)

                self.counter.count_input(json.dumps({"input_tokens": in_t}))
                self.counter.count_output(json.dumps({"output_tokens": out_t}))

                return self._validate_and_dedup(raw_cases)

            except BudgetExceededError:
                raise
            except (CursorClientError, json.JSONDecodeError, ValueError) as exc:
                last_error = str(exc)
                if attempt < MAX_AI_RETRIES:
                    # Feed validation error back to Cursor CLI for retry.
                    prompt = (
                        f"{prompt}\n\n"
                        f"The previous output failed validation. Error: {last_error}\n"
                        f"Re-emit ONLY a corrected JSON array of test cases."
                    )
                    continue
                # Exhausted retries — fall back to deterministic generation.
                # This ensures the CLI never hard-fails when AI is unavailable.
                break

        # Fall back to deterministic generation after AI retries exhausted.
        return self._generate_deterministic(spec_slice, categories)

    # ------------------------------------------------------------------
    # Validation & deduplication (shared by both paths)
    # ------------------------------------------------------------------
    def _validate_and_dedup(
        self,
        raw_cases: list[dict[str, Any]],
    ) -> list[TestCase]:
        """Validate raw case dicts via Pydantic and remove duplicates."""
        validated: list[TestCase] = []
        seen: set[str] = set()

        for raw in raw_cases:
            try:
                tc = TestCase(
                    test_id=raw["test_id"],
                    endpoint=raw["endpoint"],
                    method=raw["method"],
                    headers=raw.get("headers", {}),
                    query_params=raw.get("query_params", {}),
                    payload=raw.get("payload"),
                    expected_status=raw["expected_status"],
                    expected_schema=raw.get("expected_schema"),
                    scenario_category=raw["scenario_category"],
                )
            except Exception:
                # Skip cases that fail Pydantic validation.
                continue

            dedup_key = (
                tc.endpoint,
                tc.method,
                tc.scenario_category,
                _payload_signature(tc.payload),
            )
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            validated.append(tc)

        return validated

    # ------------------------------------------------------------------
    # Case builders (deterministic fallback only)
    # ------------------------------------------------------------------
    def _build_case(
        self,
        *,
        method: str,
        path: str,
        category: str,
        body_schema: Any,
        body_required: bool,
        auth: list[str],
        responses: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Build a single raw test-case dict for a category (deterministic)."""
        tc_id = f"TC-{uuid.uuid4().hex[:8]}"
        headers = {"Content-Type": "application/json"}
        query_params: dict[str, str] = {}
        payload: Any = None
        expected_status = _expected_status_for(
            {"responses": responses, "auth": auth}, category
        )
        expected_schema = _schema_for_status({"responses": responses}, expected_status)

        if category == "positive":
            if body_required and body_schema is not None:
                payload = _build_valid_payload(body_schema)
            else:
                payload = None

        elif category == "negative":
            if body_required and body_schema is not None:
                payload = _build_negative_payload(body_schema)
                if payload is None or payload == {}:
                    payload = _missing_required_payload(body_schema)
            else:
                payload = None

        elif category == "boundary":
            if body_required and body_schema is not None:
                payload = _build_boundary_payload(body_schema)
            else:
                payload = None

        elif category == "auth":
            if body_required and body_schema is not None:
                payload = _build_valid_payload(body_schema)
            if _has_auth({"auth": auth}):
                headers = {}
            expected_status = 401 if _has_auth({"auth": auth}) else expected_status

        elif category == "schema":
            if body_required and body_schema is not None:
                payload = _build_valid_payload(body_schema)
            else:
                payload = None

        return {
            "test_id": tc_id,
            "endpoint": path,
            "method": method,
            "headers": headers,
            "query_params": query_params,
            "payload": payload,
            "expected_status": expected_status,
            "expected_schema": expected_schema,
            "scenario_category": category,
        }

    # ------------------------------------------------------------------
    # Telemetry
    # ------------------------------------------------------------------
    def telemetry(self) -> dict[str, Any]:
        """Return the last token-count summary."""
        if self._last_telemetry:
            return dict(self._last_telemetry)
        return {
            "profile": "free",
            "source": "local_tiktoken_estimate",
            "estimated": True,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "ai_used": self._ai_used,
        }

