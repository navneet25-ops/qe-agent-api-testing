"""Unit tests for src.reporting.json_reporter.JSONReporter (mocked, zero tokens)."""

import json
from pathlib import Path
import pytest

from src.reporting.json_reporter import JSONReporter


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_report():
    """A minimal execution report dict."""
    return {
        "run_id": "RUN-test123",
        "spec": "tests/sandbox_api/openapi.yaml",
        "tag": "users",
        "base_url": "http://localhost:8123",
        "profile": "free",
        "max_tokens": 15000,
        "summary": {
            "total_tests": 3,
            "passed": 2,
            "failed": 1,
            "skipped": 0,
            "errored": 0,
            "duration_ms": 150.5,
            "base_url": "http://localhost:8123",
        },
        "results": [
            {
                "test_id": "TC-001",
                "endpoint": "/users",
                "method": "GET",
                "status": "PASSED",
                "actual_status_code": 200,
                "latency_ms": 50.0,
                "schema_errors": [],
                "request_snapshot": {"method": "GET", "url": "http://localhost:8123/users"},
                "response_snapshot": {"status_code": 200, "body": {"id": 1}},
            },
            {
                "test_id": "TC-002",
                "endpoint": "/users",
                "method": "POST",
                "status": "FAILED",
                "actual_status_code": 400,
                "latency_ms": 100.5,
                "schema_errors": ["Missing required field: name"],
                "request_snapshot": {"method": "POST", "url": "http://localhost:8123/users"},
                "response_snapshot": {"status_code": 400, "body": {"error": "bad request"}},
            },
        ],
        "token_telemetry": {
            "input_tokens": 100,
            "output_tokens": 50,
            "total_tokens": 150,
            "source": "local_tiktoken_estimate",
            "estimated": True,
        },
        "status": "COMPLETED_WITH_FAILURES",
    }


# ---------------------------------------------------------------------------
# write()
# ---------------------------------------------------------------------------
def test_json_reporter_write_creates_file(tmp_path):
    """Writing a report creates the file with valid JSON."""
    reporter = JSONReporter()
    out_path = tmp_path / "report.json"
    report = {"run_id": "RUN-test", "summary": {"total_tests": 1}}

    result_path = reporter.write(report, out_path)

    assert result_path == out_path
    assert out_path.exists()
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert data["run_id"] == "RUN-test"
    assert data["summary"]["total_tests"] == 1
    assert data["report_format"] == "json"
    assert data["report_format_version"] == "1.0"
    assert "generated_at" in data


def test_json_reporter_write_creates_directories(tmp_path):
    """Writing a report creates parent directories if needed."""
    reporter = JSONReporter()
    out_path = tmp_path / "subdir" / "nested" / "report.json"
    report = {"run_id": "RUN-test"}

    reporter.write(report, out_path)

    assert out_path.exists()
    assert out_path.is_file()


def test_json_reporter_write_includes_all_fields(tmp_path, sample_report):
    """The written report includes all original fields plus metadata."""
    reporter = JSONReporter()
    out_path = tmp_path / "report.json"

    reporter.write(sample_report, out_path)
    data = json.loads(out_path.read_text(encoding="utf-8"))

    assert data["run_id"] == sample_report["run_id"]
    assert data["spec"] == sample_report["spec"]
    assert data["tag"] == sample_report["tag"]
    assert data["profile"] == sample_report["profile"]
    assert data["summary"] == sample_report["summary"]
    assert len(data["results"]) == 2
    assert data["token_telemetry"] == sample_report["token_telemetry"]
    assert data["status"] == sample_report["status"]
    assert data["report_format"] == "json"
    assert data["report_format_version"] == "1.0"


# ---------------------------------------------------------------------------
# read()
# ---------------------------------------------------------------------------
def test_json_reporter_read(tmp_path):
    """Reading a report file returns the parsed JSON."""
    reporter = JSONReporter()
    out_path = tmp_path / "report.json"
    report = {"run_id": "RUN-test", "summary": {"total_tests": 1}}
    out_path.write_text(json.dumps(report), encoding="utf-8")

    data = reporter.read(out_path)
    assert data == report


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
