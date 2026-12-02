"""Unit tests for src.analyzer.failure_analyzer.FailureAnalyzer (mocked, no tokens).

All Cursor CLI invocations are mocked — no ``agent -p`` call is ever made,
so zero Cursor tokens/credits are consumed by these tests.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from src.analyzer.failure_analyzer import FailureAnalyzer
from src.models.contracts import FailureAnalysis


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def failed_results():
    """A list of failed execution results for triage testing."""
    return [
        {
            "test_id": "TC-001",
            "endpoint": "/users/9999999",
            "method": "GET",
            "status": "FAILED",
            "actual_status_code": 500,
            "schema_errors": [],
            "request_snapshot": {"method": "GET", "url": "http://testserver/users/9999999"},
            "response_snapshot": {"status_code": 500, "body_preview": "Internal Server Error"},
        },
        {
            "test_id": "TC-002",
            "endpoint": "/users",
            "method": "GET",
            "status": "FAILED",
            "actual_status_code": 401,
            "schema_errors": [],
            "request_snapshot": {"method": "GET", "headers": {}},
            "response_snapshot": {"status_code": 401, "body_preview": "Unauthorized"},
        },
        {
            "test_id": "TC-003",
            "endpoint": "/users/1",
            "method": "GET",
            "status": "FAILED",
            "actual_status_code": 200,
            "schema_errors": ["Missing required field: name"],
            "request_snapshot": {"method": "GET"},
            "response_snapshot": {"status_code": 200, "body": {"id": 1}},
        },
        {
            "test_id": "TC-004",
            "endpoint": "/users/42",
            "method": "GET",
            "status": "FAILED",
            "actual_status_code": None,
            "schema_errors": ["connection refused"],
            "request_snapshot": {"method": "GET"},
            "response_snapshot": {"error": "connection refused"},
        },
    ]


@pytest.fixture
def passing_results():
    """A list of passing execution results (should produce no triage output)."""
    return [
        {
            "test_id": "TC-100",
            "endpoint": "/health",
            "method": "GET",
            "status": "PASSED",
            "actual_status_code": 200,
            "schema_errors": [],
        },
    ]


# ---------------------------------------------------------------------------
# Deterministic triage (use_ai=False, zero tokens)
# ---------------------------------------------------------------------------
def test_deterministic_triage_no_failures_returns_empty(passing_results):
    """When no results failed, triage returns empty list."""
    analyzer = FailureAnalyzer()
    analyses = analyzer.triage(passing_results, use_ai=False)
    assert analyses == []


def test_deterministic_triage_application_bug(failed_results):
    """500 status → Application Bug category."""
    analyzer = FailureAnalyzer()
    analyses = analyzer.triage(failed_results, use_ai=False)
    by_id = {a.test_id: a for a in analyses}

    fa = by_id["TC-001"]
    assert isinstance(fa, FailureAnalysis)
    assert fa.failure_category == "Application Bug"
    assert fa.confidence_level >= 0.0 and fa.confidence_level <= 1.0
    assert fa.root_cause_hypothesis
    assert fa.recommended_fix


def test_deterministic_triage_auth_error(failed_results):
    """401 status → Auth/Permission Error category."""
    analyzer = FailureAnalyzer()
    analyses = analyzer.triage(failed_results, use_ai=False)
    by_id = {a.test_id: a for a in analyses}

    fa = by_id["TC-002"]
    assert fa.failure_category == "Auth/Permission Error"
    assert fa.confidence_level >= 0.0 and fa.confidence_level <= 1.0


def test_deterministic_triage_schema_mismatch(failed_results):
    """Schema errors → Contract/Schema Mismatch category."""
    analyzer = FailureAnalyzer()
    analyses = analyzer.triage(failed_results, use_ai=False)
    by_id = {a.test_id: a for a in analyses}

    fa = by_id["TC-003"]
    assert fa.failure_category == "Contract/Schema Mismatch"


def test_deterministic_triage_environment_timeout(failed_results):
    """None status code → Environment/Timeout category."""
    analyzer = FailureAnalyzer()
    analyses = analyzer.triage(failed_results, use_ai=False)
    by_id = {a.test_id: a for a in analyses}

    fa = by_id["TC-004"]
    assert fa.failure_category == "Environment/Timeout"


# ---------------------------------------------------------------------------
# AI-backed triage (use_ai=True, mocked CursorClient, zero tokens)
# ---------------------------------------------------------------------------
def test_ai_triage_uses_cursor_client(failed_results):
    """When use_ai=True, CursorClient.generate is invoked."""
    fake_output = json.dumps(
        [
            {
                "test_id": "TC-001",
                "failure_category": "Application Bug",
                "root_cause_hypothesis": "Server crashed on large integer",
                "confidence_level": 0.95,
                "recommended_fix": "Add input validation for integer overflow",
            }
        ]
    )

    with patch(
        "src.analyzer.failure_analyzer.CursorClient.generate",
        return_value=fake_output,
    ), patch(
        "src.analyzer.failure_analyzer.CursorClient.is_available",
        return_value=True,
    ), patch(
        "src.analyzer.failure_analyzer.CursorClient.is_authenticated",
        return_value=True,
    ):
        analyzer = FailureAnalyzer()
        analyses = analyzer.triage(failed_results, profile="free", use_ai=True)

    # Should have one analysis (TC-001 matched by test_id)
    assert len(analyses) == 1
    assert analyses[0].test_id == "TC-001"
    assert analyses[0].failure_category == "Application Bug"
    assert analyses[0].confidence_level == 0.95
    assert analyzer.ai_used is True


def test_ai_triage_deduplicates_by_test_id(failed_results):
    """Duplicate test_ids in AI output are deduplicated."""
    fake_output = json.dumps(
        [
            {
                "test_id": "TC-001",
                "failure_category": "Application Bug",
                "root_cause_hypothesis": "hypothesis 1",
                "confidence_level": 0.9,
                "recommended_fix": "fix 1",
            },
            {
                "test_id": "TC-001",
                "failure_category": "Auth/Permission Error",
                "root_cause_hypothesis": "hypothesis 2",
                "confidence_level": 0.8,
                "recommended_fix": "fix 2",
            },
        ]
    )

    with patch(
        "src.analyzer.failure_analyzer.CursorClient.generate",
        return_value=fake_output,
    ), patch(
        "src.analyzer.failure_analyzer.CursorClient.is_available",
        return_value=True,
    ), patch(
        "src.analyzer.failure_analyzer.CursorClient.is_authenticated",
        return_value=True,
    ):
        analyzer = FailureAnalyzer()
        analyses = analyzer.triage(failed_results, profile="free", use_ai=True)

    assert len(analyses) == 1
    assert analyses[0].test_id == "TC-001"


def test_ai_triage_falls_back_to_deterministic_on_error(failed_results):
    """When CursorClient raises, falls back to deterministic categorization."""
    with patch(
        "src.analyzer.failure_analyzer.CursorClient.generate",
        side_effect=Exception("Cursor CLI unavailable"),
    ), patch(
        "src.analyzer.failure_analyzer.CursorClient.is_available",
        return_value=True,
    ), patch(
        "src.analyzer.failure_analyzer.CursorClient.is_authenticated",
        return_value=True,
    ):
        analyzer = FailureAnalyzer()
        analyses = analyzer.triage(failed_results, profile="free", use_ai=True)

    # Should fall back to deterministic for all failed results
    assert len(analyses) == len(failed_results)
    assert analyzer.ai_used is False


def test_ai_triage_telemetry(failed_results):
    """Telemetry is populated after AI triage."""
    fake_output = json.dumps(
        [
            {
                "test_id": "TC-001",
                "failure_category": "Application Bug",
                "root_cause_hypothesis": "hypothesis",
                "confidence_level": 0.9,
                "recommended_fix": "fix",
            }
        ]
    )

    with patch(
        "src.analyzer.failure_analyzer.CursorClient.generate",
        return_value=fake_output,
    ), patch(
        "src.analyzer.failure_analyzer.CursorClient.parse_telemetry",
        return_value={
            "source": "cursor_cli_json",
            "estimated": False,
            "input_tokens": 1200,
            "output_tokens": 800,
            "total_tokens": 2000,
        },
    ), patch(
        "src.analyzer.failure_analyzer.CursorClient.is_available",
        return_value=True,
    ), patch(
        "src.analyzer.failure_analyzer.CursorClient.is_authenticated",
        return_value=True,
    ):
        analyzer = FailureAnalyzer()
        analyzer.triage(failed_results, profile="free", use_ai=True)

    tel = analyzer.telemetry
    assert tel["input_tokens"] == 1200
    assert tel["output_tokens"] == 800
    assert tel["total_tokens"] == 2000
    assert tel["ai_used"] is True


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
