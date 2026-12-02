"""Unit tests for src.generator.test_generator.TestCaseGenerator."""

import json

import pytest

from src.api.spec_parser import load_spec
from src.generator import TestCaseGenerator, VALID_CATEGORIES
from src.models.contracts import TestCase


SPEC_PATH = "tests/sandbox_api/openapi.yaml"


def _load_sliced(tag: str | None = None):
    spec = load_spec(SPEC_PATH)
    if tag:
        from src.api.spec_parser import slice_by_tag
        return slice_by_tag(spec, tag)
    return spec


def test_valid_categories():
    assert VALID_CATEGORIES == {"positive", "negative", "boundary", "auth", "schema"}


def test_generate_returns_pydantic_models():
    gen = TestCaseGenerator()
    cases = gen.generate(_load_sliced("users"))
    assert len(cases) > 0
    for tc in cases:
        assert isinstance(tc, TestCase)
        assert tc.test_id
        assert tc.endpoint
        assert tc.method in {"GET", "POST", "PUT", "PATCH", "DELETE"}
        assert tc.scenario_category in VALID_CATEGORIES
        assert isinstance(tc.expected_status, int)
        assert isinstance(tc.headers, dict)


def test_generate_all_categories_present():
    gen = TestCaseGenerator()
    cases = gen.generate(_load_sliced())
    categories = {tc.scenario_category for tc in cases}
    assert categories == VALID_CATEGORIES


def test_generate_tag_filter():
    gen = TestCaseGenerator()
    cases = gen.generate(_load_sliced("users"))
    assert all(tc.endpoint.startswith("/users") for tc in cases)


def test_deduplication_removes_duplicates():
    gen = TestCaseGenerator()
    cases = gen.generate(_load_sliced())
    # Build dedup keys and confirm no duplicates.
    seen = set()
    for tc in cases:
        key = (tc.endpoint, tc.method, tc.scenario_category,
               json.dumps(tc.payload, sort_keys=True) if tc.payload is not None else "None")
        assert key not in seen, f"Duplicate test case found: {key}"
        seen.add(key)


def test_negative_has_invalid_payload_or_missing_required():
    gen = TestCaseGenerator()
    cases = gen.generate(_load_sliced("users"))
    negative = [tc for tc in cases if tc.scenario_category == "negative"]
    assert len(negative) > 0
    for tc in negative:
        # POST /users requires name + email; negative should omit a required field
        # or use a wrong type.
        if tc.method == "POST" and tc.endpoint == "/users":
            assert tc.payload is not None
            keys = set(tc.payload.keys()) if isinstance(tc.payload, dict) else set()
            required = {"name", "email"}
            # Either missing a required field or wrong type present.
            assert not required.issubset(keys) or any(
                not isinstance(v, str) for v in tc.payload.values() if isinstance(v, str) is False
            )


def test_auth_drops_header_when_auth_required():
    gen = TestCaseGenerator()
    cases = gen.generate(_load_sliced())
    auth_cases = [tc for tc in cases if tc.scenario_category == "auth" and tc.endpoint == "/admin/secrets"]
    assert len(auth_cases) > 0
    for tc in auth_cases:
        assert tc.headers == {} or "Authorization" not in tc.headers
        assert tc.expected_status == 401


def test_telemetry_estimated():
    gen = TestCaseGenerator()
    gen.generate(_load_sliced())
    tel = gen.telemetry()
    assert tel["estimated"] is True
    assert tel["source"] == "local_tiktoken_estimate"


def test_generate_json_serializable():
    gen = TestCaseGenerator()
    cases = gen.generate(_load_sliced())
    payload = json.dumps([tc.model_dump(mode="json") for tc in cases])
    assert payload
    data = json.loads(payload)
    assert isinstance(data, list)
    assert len(data) == len(cases)


def test_custom_categories_subset():
    gen = TestCaseGenerator()
    cases = gen.generate(_load_sliced(), categories=["positive", "schema"])
    categories = {tc.scenario_category for tc in cases}
    assert categories == {"positive", "schema"}


def test_empty_spec_produces_no_cases():
    gen = TestCaseGenerator()
    cases = gen.generate({"openapi": "3.0.0", "info": {}, "paths": {}})
    assert cases == []


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
