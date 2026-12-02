"""Unit tests for src.models.contracts — Pydantic data contracts.

Zero Cursor tokens consumed — pure Python unit tests.
"""

import pytest
from pydantic import ValidationError

from src.models.contracts import TestCase, ExecutionResult, FailureAnalysis
from datetime import datetime, timezone


# ---------------------------------------------------------------------------
# TestCase
# ---------------------------------------------------------------------------
def test_test_case_minimal():
    """Creating a valid TestCase with required fields."""
    tc = TestCase(
        test_id="TC-001",
        endpoint="/users",
        method="GET",
        expected_status=200,
        scenario_category="positive",
    )
    assert tc.test_id == "TC-001"
    assert tc.endpoint == "/users"
    assert tc.method == "GET"
    assert tc.expected_status == 200
    assert tc.scenario_category == "positive"


def test_test_case_all_fields():
    """Creating a TestCase with all fields populated."""
    tc = TestCase(
        test_id="TC-002",
        endpoint="/users/{id}",
        method="POST",
        headers={"Content-Type": "application/json"},
        query_params={"limit": "10"},
        payload={"name": "alice"},
        expected_status=201,
        expected_schema={"type": "object"},
        scenario_category="negative",
    )
    assert tc.headers == {"Content-Type": "application/json"}
    assert tc.query_params == {"limit": "10"}
    assert tc.payload == {"name": "alice"}
    assert tc.expected_schema == {"type": "object"}


def test_test_case_forbids_extra_fields():
    """Extra fields are rejected by Pydantic (extra='forbid')."""
    with pytest.raises(ValidationError):
        TestCase(
            test_id="TC-003",
            endpoint="/users",
            method="GET",
            expected_status=200,
            scenario_category="positive",
            extra_field="not allowed",
        )


def test_test_case_missing_required_raises():
    """Missing required fields raise ValidationError."""
    with pytest.raises(ValidationError):
        TestCase(test_id="TC-004")


def test_test_case_defaults():
    """Default values for optional fields."""
    tc = TestCase(
        test_id="TC-005",
        endpoint="/users",
        method="GET",
        expected_status=200,
        scenario_category="positive",
    )
    assert tc.headers == {}
    assert tc.query_params == {}
    assert tc.payload is None
    assert tc.expected_schema is None
    assert isinstance(tc.created_at, datetime)


def test_test_case_created_at_auto():
    """created_at is auto-populated with a datetime."""
    tc = TestCase(
        test_id="TC-006",
        endpoint="/users",
        method="GET",
        expected_status=200,
        scenario_category="positive",
    )
    assert isinstance(tc.created_at, datetime)


# ---------------------------------------------------------------------------
# ExecutionResult
# ---------------------------------------------------------------------------
def test_execution_result_minimal():
    """Creating a valid ExecutionResult."""
    er = ExecutionResult(
        test_id="TC-001",
        endpoint="/users",
        method="GET",
        status="PASSED",
        actual_status_code=200,
    )
    assert er.test_id == "TC-001"
    assert er.status == "PASSED"
    assert er.actual_status_code == 200


def test_execution_result_all_fields():
    """Creating an ExecutionResult with all fields."""
    er = ExecutionResult(
        test_id="TC-002",
        endpoint="/users/{id}",
        method="POST",
        status="FAILED",
        actual_status_code=400,
        latency_ms=120.5,
        schema_errors=["Missing field: name"],
        request_snapshot={"method": "POST", "headers": {"Authorization": "**REDACTED**"}},
        response_snapshot={"status_code": 400, "body": {"error": "bad"}},
    )
    assert er.latency_ms == 120.5
    assert er.schema_errors == ["Missing field: name"]
    assert er.request_snapshot["headers"]["Authorization"] == "**REDACTED**"


def test_execution_result_defaults():
    """Default values for optional fields."""
    er = ExecutionResult(
        test_id="TC-003",
        endpoint="/users",
        method="GET",
        status="PASSED",
    )
    assert er.actual_status_code is None
    assert er.latency_ms == 0.0
    assert er.schema_errors == []
    assert er.request_snapshot is None
    assert er.response_snapshot is None
    assert isinstance(er.executed_at, datetime)


def test_execution_result_forbids_extra():
    """Extra fields are rejected."""
    with pytest.raises(ValidationError):
        ExecutionResult(
            test_id="TC-004",
            endpoint="/users",
            method="GET",
            status="PASSED",
            extra_field="no",
        )


# ---------------------------------------------------------------------------
# FailureAnalysis
# ---------------------------------------------------------------------------
def test_failure_analysis_minimal():
    """Creating a valid FailureAnalysis."""
    fa = FailureAnalysis(
        test_id="TC-001",
        failure_category="Application Bug",
        root_cause_hypothesis="Server returned 500 on overflow",
        confidence_level=0.5,
        recommended_fix="Add input validation",
    )
    assert fa.test_id == "TC-001"
    assert fa.failure_category == "Application Bug"
    assert fa.confidence_level == 0.5  # default? No, required field...


def test_failure_analysis_all_fields():
    """Creating a FailureAnalysis with all fields."""
    fa = FailureAnalysis(
        test_id="TC-002",
        failure_category="Auth/Permission Error",
        root_cause_hypothesis="Missing auth header",
        confidence_level=0.95,
        recommended_fix="Add auth middleware",
    )
    assert fa.test_id == "TC-002"
    assert fa.failure_category == "Auth/Permission Error"
    assert fa.confidence_level == 0.95
    assert fa.recommended_fix == "Add auth middleware"


def test_failure_analysis_confidence_bounds():
    """Confidence level must be between 0 and 1."""
    # Valid boundary
    fa = FailureAnalysis(
        test_id="TC-003",
        failure_category="Application Bug",
        root_cause_hypothesis="test",
        confidence_level=0.0,
        recommended_fix="fix",
    )
    assert fa.confidence_level == 0.0

    fa = FailureAnalysis(
        test_id="TC-004",
        failure_category="Application Bug",
        root_cause_hypothesis="test",
        confidence_level=1.0,
        recommended_fix="fix",
    )
    assert fa.confidence_level == 1.0


def test_failure_analysis_confidence_out_of_range():
    """Confidence outside 0-1 raises ValidationError."""
    with pytest.raises(ValidationError):
        FailureAnalysis(
            test_id="TC-005",
            failure_category="Application Bug",
            root_cause_hypothesis="test",
            confidence_level=1.5,
            recommended_fix="fix",
        )

    with pytest.raises(ValidationError):
        FailureAnalysis(
            test_id="TC-006",
            failure_category="Application Bug",
            root_cause_hypothesis="test",
            confidence_level=-0.1,
            recommended_fix="fix",
        )


def test_failure_analysis_forbids_extra():
    """Extra fields are rejected."""
    with pytest.raises(ValidationError):
        FailureAnalysis(
            test_id="TC-007",
            failure_category="Application Bug",
            root_cause_hypothesis="test",
            confidence_level=0.5,
            recommended_fix="fix",
            extra_field="no",
        )


def test_failure_analysis_created_at_auto():
    """analyzed_at is auto-populated."""
    fa = FailureAnalysis(
        test_id="TC-008",
        failure_category="Application Bug",
        root_cause_hypothesis="test",
        confidence_level=0.5,
        recommended_fix="fix",
    )
    assert isinstance(fa.analyzed_at, datetime)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
