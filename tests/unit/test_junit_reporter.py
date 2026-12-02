"""Unit tests for src.reporting.junit_reporter.JUnitReporter (mocked, zero tokens)."""

import xml.etree.ElementTree as ET
from pathlib import Path
import pytest

from src.reporting.junit_reporter import JUnitReporter


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_report():
    """A minimal execution report dict for JUnit testing."""
    return {
        "run_id": "RUN-test123",
        "spec": "tests/sandbox_api/openapi.yaml",
        "tag": "users",
        "base_url": "http://localhost:8123",
        "profile": "free",
        "max_tokens": 15000,
        "summary": {
            "total_tests": 3,
            "passed": 1,
            "failed": 1,
            "skipped": 0,
            "errored": 1,
            "duration_ms": 200.0,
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
            {
                "test_id": "TC-003",
                "endpoint": "/users/1",
                "method": "GET",
                "status": "ERRORED",
                "actual_status_code": None,
                "latency_ms": 25.0,
                "schema_errors": ["connection refused"],
                "request_snapshot": {"method": "GET", "url": "http://localhost:8123/users/1"},
                "response_snapshot": {"error": "connection refused"},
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
def test_junit_reporter_write_creates_file(tmp_path):
    """Writing a report creates the file with valid XML."""
    reporter = JUnitReporter()
    out_path = tmp_path / "report.xml"
    report = {"summary": {"total_tests": 1, "passed": 1, "failed": 0, "errored": 0, "skipped": 0, "duration_ms": 100.0}, "results": []}

    result_path = reporter.write(report, out_path)

    assert result_path == out_path
    assert out_path.exists()
    tree = ET.parse(out_path)
    root = tree.getroot()
    assert root.tag == "testsuite"


def test_junit_reporter_write_creates_directories(tmp_path):
    """Writing a report creates parent directories if needed."""
    reporter = JUnitReporter()
    out_path = tmp_path / "subdir" / "nested" / "report.xml"
    report = {"summary": {"total_tests": 0}, "results": []}

    reporter.write(report, out_path)

    assert out_path.exists()
    assert out_path.is_file()


def test_junit_reporter_testsuite_attributes(tmp_path, sample_report):
    """The <testsuite> element has correct attributes."""
    reporter = JUnitReporter()
    out_path = tmp_path / "report.xml"
    reporter.write(sample_report, out_path)

    tree = ET.parse(out_path)
    root = tree.getroot()

    assert root.get("name") == "qe-agent"
    assert int(root.get("tests")) == 3
    assert int(root.get("failures")) == 1
    assert int(root.get("errors")) == 1
    assert int(root.get("skipped")) == 0
    assert "timestamp" in root.attrib


def test_junit_reporter_testcase_elements(tmp_path, sample_report):
    """Each test case produces a <testcase> element."""
    reporter = JUnitReporter()
    out_path = tmp_path / "report.xml"
    reporter.write(sample_report, out_path)

    tree = ET.parse(out_path)
    root = tree.getroot()
    testcases = root.findall("testcase")

    assert len(testcases) == 3

    # First test case - PASSED
    tc1 = testcases[0]
    assert tc1.get("name") == "GET /users"
    assert tc1.get("classname") == "qe-agent.TC-001"
    assert tc1.find("failure") is None
    assert tc1.find("error") is None

    # Second test case - FAILED
    tc2 = testcases[1]
    assert tc2.get("name") == "POST /users"
    assert tc2.find("failure") is not None
    assert tc2.find("failure").get("message") is not None

    # Third test case - ERRORED
    tc3 = testcases[2]
    assert tc3.get("name") == "GET /users/1"
    assert tc3.find("error") is not None
    assert tc3.find("error").get("message") is not None


def test_junit_reporter_failure_message(tmp_path, sample_report):
    """Failure elements contain expected vs actual status."""
    reporter = JUnitReporter()
    out_path = tmp_path / "report.xml"
    reporter.write(sample_report, out_path)

    tree = ET.parse(out_path)
    root = tree.getroot()
    tc2 = root.findall("testcase")[1]
    failure = tc2.find("failure")

    assert failure is not None
    assert "400" in failure.get("message")
    assert "Expected" in failure.get("message")


def test_junit_reporter_error_message(tmp_path, sample_report):
    """Error elements contain error messages."""
    reporter = JUnitReporter()
    out_path = tmp_path / "report.xml"
    reporter.write(sample_report, out_path)

    tree = ET.parse(out_path)
    root = tree.getroot()
    tc3 = root.findall("testcase")[2]
    error = tc3.find("error")

    assert error is not None
    assert "connection refused" in error.get("message")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
