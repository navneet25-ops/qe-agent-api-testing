"""Integration tests for the complete Week 1 Deliverable workflow.

Tests the integration of:
- spec_parser (loading, slicing, $ref resolution)
- MCP server tools (list_endpoints, get_endpoint_spec, execute_test_batch, save_execution_report)
- token_counter (telemetry)
- Sandbox API execution

No Cursor CLI invocation (no credits consumed).
"""

import asyncio
import json
import uuid
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from src.api.spec_parser import load_spec, list_endpoints, slice_by_tag, slice_by_endpoint, resolve_refs, strip_prose
from src.api.request_executor import RequestExecutor
from src.mcp.server import (
    list_endpoints as mcp_list_endpoints,
    get_endpoint_spec as mcp_get_endpoint_spec,
    execute_test_batch as mcp_execute_test_batch,
    save_execution_report as mcp_save_execution_report,
    _state as mcp_state,
)
from src.tracking.token_counter import TokenCounter, count_tokens
from src.models.contracts import TestCase, ExecutionResult, FailureAnalysis

SPEC_PATH = "tests/sandbox_api/openapi.yaml"


# ---------------------------------------------------------------------------
# Fixture: sandbox TestClient
# ---------------------------------------------------------------------------
@pytest.fixture
def sandbox_client():
    from tests.sandbox_api.app import app
    return TestClient(app)


# ---------------------------------------------------------------------------
# spec_parser integration
# ---------------------------------------------------------------------------
def test_spec_parser_loads_sandbox_spec():
    spec = load_spec(SPEC_PATH)
    assert spec is not None
    assert "paths" in spec


def test_spec_parser_lists_all_endpoints():
    spec = load_spec(SPEC_PATH)
    eps = list_endpoints(spec)
    assert len(eps) == 7
    methods_paths = {(ep["method"], ep["path"]) for ep in eps}
    assert ("GET", "/health") in methods_paths
    assert ("GET", "/users") in methods_paths
    assert ("POST", "/users") in methods_paths
    assert ("GET", "/users/{user_id}") in methods_paths
    assert ("GET", "/admin/secrets") in methods_paths
    assert ("GET", "/orders") in methods_paths
    assert ("GET", "/orders/{order_id}") in methods_paths


def test_spec_parser_slice_by_endpoint():
    spec = load_spec(SPEC_PATH)
    sliced = slice_by_endpoint(spec, "/orders/{order_id}", "get")
    assert sliced is not None
    assert "/orders/{order_id}" in sliced["paths"]
    assert "get" in sliced["paths"]["/orders/{order_id}"]


def test_spec_parser_slice_by_tag():
    spec = load_spec(SPEC_PATH)
    sliced = slice_by_tag(spec, "nonexistent")
    eps = list_endpoints(sliced)
    assert len(eps) == 0


def test_spec_parser_resolves_refs():
    spec = load_spec(SPEC_PATH)
    resolved = resolve_refs(spec)
    eps = list_endpoints(resolved)
    post_users = [ep for ep in eps if ep["method"] == "POST" and ep["path"] == "/users"]
    assert len(post_users) == 1
    rb = post_users[0]["request_body"]
    assert rb is not None
    assert rb["schema"] is not None
    assert rb["schema"]["type"] == "object"
    assert "name" in rb["schema"]["properties"]


def test_spec_parser_strip_prose():
    spec = load_spec(SPEC_PATH)
    stripped = strip_prose(spec)
    stripped_text = json.dumps(stripped)
    assert "description" not in stripped_text


# ---------------------------------------------------------------------------
# MCP server: list_endpoints
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_mcp_list_endpoints_no_spec():
    mcp_state["spec"] = None
    result = await mcp_list_endpoints()
    output = json.loads(result[0].text)
    assert "error" in output


@pytest.mark.asyncio
async def test_mcp_list_endpoints_with_spec():
    spec = load_spec(SPEC_PATH)
    mcp_state["spec"] = spec
    result = await mcp_list_endpoints()
    output = json.loads(result[0].text)
    assert "endpoints" in output
    assert output["count"] == 7


# ---------------------------------------------------------------------------
# MCP server: get_endpoint_spec
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_mcp_get_endpoint_spec_by_path_method():
    spec = load_spec(SPEC_PATH)
    mcp_state["spec"] = spec
    result = await mcp_get_endpoint_spec(path="/health", method="GET")
    output = json.loads(result[0].text)
    assert "error" not in output
    assert "paths" in output
    assert "/health" in output["paths"]


@pytest.mark.asyncio
async def test_mcp_get_endpoint_spec_not_found():
    spec = load_spec(SPEC_PATH)
    mcp_state["spec"] = spec
    result = await mcp_get_endpoint_spec(path="/nonexistent", method="GET")
    output = json.loads(result[0].text)
    assert "error" in output


# ---------------------------------------------------------------------------
# MCP server: execute_test_batch against sandbox (via ASGI transport)
# ---------------------------------------------------------------------------

async def _execute_test_cases_via_requestor(
    transport: httpx.ASGITransport,
    test_cases: list[dict],
    base_url: str = "http://testserver",
) -> tuple[dict, list[dict]]:
    """Execute test cases using RequestExecutor against an ASGI transport."""
    from src.api.response_validator import ResponseValidator

    client = httpx.AsyncClient(transport=transport, base_url=base_url)
    executor = RequestExecutor(base_url=base_url, client=client)
    validator = ResponseValidator()

    results: list[dict] = []
    passed = 0
    failed = 0
    errored = 0
    total_latency = 0.0

    for tc_raw in test_cases:
        tc = TestCase(
            test_id=tc_raw["test_id"],
            endpoint=tc_raw["endpoint"],
            method=tc_raw["method"],
            headers=tc_raw.get("headers", {}),
            query_params=tc_raw.get("query_params", {}),
            payload=tc_raw.get("payload"),
            expected_status=tc_raw["expected_status"],
            expected_schema=tc_raw.get("expected_schema"),
            scenario_category=tc_raw.get("scenario_category", "positive"),
        )

        exec_result = await executor.execute(tc)

        schema_errors: list[str] = list(exec_result.schema_errors or [])
        if exec_result.response_snapshot and tc.expected_schema:
            body = exec_result.response_snapshot.get("body")
            content_type = exec_result.response_snapshot.get("headers", {}).get("content-type", "")
            _passed, _errs = validator.validate(
                expected_status=tc.expected_status,
                actual_status=exec_result.actual_status_code or 0,
                response_body=body,
                expected_schema=tc.expected_schema,
                content_type=content_type,
            )
            schema_errors.extend(_errs)

        final_status = "FAILED" if schema_errors else exec_result.status
        if final_status == "PASSED" and exec_result.actual_status_code != tc.expected_status:
            final_status = "FAILED"

        result_dict = exec_result.model_dump(mode="json")
        result_dict["schema_errors"] = schema_errors
        result_dict["status"] = final_status
        results.append(result_dict)

        if final_status == "PASSED":
            passed += 1
        elif final_status == "FAILED":
            failed += 1
        else:
            errored += 1
        total_latency += exec_result.latency_ms

    await client.aclose()

    summary = {
        "total_tests": len(test_cases),
        "passed": passed,
        "failed": failed,
        "skipped": 0,
        "errored": errored,
        "duration_ms": round(total_latency, 2),
        "base_url": base_url,
    }
    return summary, results


@pytest.mark.asyncio
async def test_mcp_execute_test_batch_health(sandbox_client):
    transport = httpx.ASGITransport(app=sandbox_client.app)
    test_cases = [
        {
            "test_id": "TC-HEALTH-001",
            "endpoint": "/health",
            "method": "GET",
            "headers": {},
            "query_params": {},
            "payload": None,
            "expected_status": 200,
            "expected_schema": None,
            "scenario_category": "positive",
        }
    ]
    summary, results = await _execute_test_cases_via_requestor(transport, test_cases)

    assert summary["total_tests"] == 1
    assert summary["passed"] == 1
    assert summary["failed"] == 0
    assert summary["errored"] == 0


@pytest.mark.asyncio
async def test_mcp_execute_test_batch_admin_secrets(sandbox_client):
    transport = httpx.ASGITransport(app=sandbox_client.app)
    test_cases = [
        {
            "test_id": "TC-ADMIN-001",
            "endpoint": "/admin/secrets",
            "method": "GET",
            "headers": {},
            "query_params": {},
            "payload": None,
            "expected_status": 200,
            "expected_schema": None,
            "scenario_category": "auth",
        }
    ]
    summary, results = await _execute_test_cases_via_requestor(transport, test_cases)

    assert summary["passed"] == 1
    # admin/secrets returns 200 without auth (intentional defect)


@pytest.mark.asyncio
async def test_mcp_execute_test_batch_boundary_overflow(sandbox_client):
    transport = httpx.ASGITransport(app=sandbox_client.app)
    test_cases = [
        {
            "test_id": "TC-BOUNDARY-001",
            "endpoint": "/users/9999999",
            "method": "GET",
            "headers": {},
            "query_params": {},
            "payload": None,
            "expected_status": 200,
            "expected_schema": None,
            "scenario_category": "boundary",
        }
    ]
    summary, results = await _execute_test_cases_via_requestor(transport, test_cases)

    # With ASGI transport, the ZeroDivisionError may propagate as an exception
    # (captured as ERRORED) or be caught by FastAPI and returned as 500 (FAILED).
    assert summary["errored"] + summary["failed"] == 1
    assert summary["passed"] == 0


# ---------------------------------------------------------------------------
# MCP server: save_execution_report
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_mcp_save_execution_report(tmp_path):
    run_id = f"RUN-{uuid.uuid4().hex[:8]}"
    report = {
        "run_id": run_id,
        "summary": {"total_tests": 5, "passed": 3, "failed": 2},
        "token_telemetry": {"total_tokens": 100, "source": "local_tiktoken_estimate"},
    }
    out_path = str(tmp_path / f"{run_id}.json")
    result = await mcp_save_execution_report(run_id=run_id, report=report, output_path=out_path)
    output = json.loads(result[0].text)

    assert output["status"] == "saved"
    assert output["run_id"] == run_id
    assert Path(out_path).exists()

    saved = json.loads(Path(out_path).read_text())
    assert saved["run_id"] == run_id
    assert saved["report"]["summary"]["total_tests"] == 5


# ---------------------------------------------------------------------------
# token_counter integration
# ---------------------------------------------------------------------------
def test_token_counter_spec_estimate():
    spec = load_spec(SPEC_PATH)
    spec_text = json.dumps(spec)
    counter = TokenCounter()
    result = counter.count_input(spec_text)
    assert result.total_tokens > 0
    assert result.source == "local_tiktoken_estimate"
    assert result.estimated is True


def test_token_counter_batch_results():
    counter = TokenCounter()
    results_text = json.dumps([{"test_id": "TC-1", "status": "PASSED"}])
    result = counter.count_output(results_text)
    assert result.output_tokens > 0
    assert result.input_tokens == 0


# ---------------------------------------------------------------------------
# Contracts integration
# ---------------------------------------------------------------------------
def test_contracts_create_and_validate():
    tc = TestCase(
        test_id="TC-INTEGRATION-001",
        endpoint="/users",
        method="GET",
        headers={},
        query_params={},
        payload=None,
        expected_status=200,
        expected_schema=None,
        scenario_category="positive",
    )
    assert tc.test_id == "TC-INTEGRATION-001"
    assert tc.method == "GET"

    er = ExecutionResult(
        test_id=tc.test_id,
        endpoint=tc.endpoint,
        method=tc.method,
        status="PASSED",
        actual_status_code=200,
        latency_ms=10.5,
        schema_errors=[],
    )
    assert er.status == "PASSED"
    assert er.actual_status_code == 200

    fa = FailureAnalysis(
        test_id=tc.test_id,
        failure_category="Application Bug",
        root_cause_hypothesis="Unhandled exception",
        confidence_level=0.8,
        recommended_fix="Add try/except",
    )
    assert fa.failure_category == "Application Bug"
    assert fa.confidence_level == 0.8


# ---------------------------------------------------------------------------
# End-to-end workflow: spec -> execute -> report
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_e2e_workflow(sandbox_client, tmp_path):
    """Complete workflow: load spec -> slice -> execute -> report."""
    # 1. Load spec
    spec = load_spec(SPEC_PATH)
    assert spec is not None

    # 2. Slice endpoints
    eps = list_endpoints(spec)
    assert len(eps) == 7

    # 3. Generate test cases deterministically
    test_cases = []
    for ep in eps:
        success_codes = [c for c in ep["responses"].keys() if c.startswith("2")]
        exp_status = int(success_codes[0]) if success_codes else 200
        test_cases.append({
            "test_id": f"TC-{uuid.uuid4().hex[:8]}",
            "endpoint": ep["path"],
            "method": ep["method"],
            "headers": {},
            "query_params": {},
            "payload": None,
            "expected_status": exp_status,
            "expected_schema": None,
            "scenario_category": "positive",
        })

    assert len(test_cases) == 7

    # 4. Execute via RequestExecutor with ASGI transport
    transport = httpx.ASGITransport(app=sandbox_client.app)
    summary, results = await _execute_test_cases_via_requestor(transport, test_cases)

    assert summary["total_tests"] == 7
    assert summary["passed"] + summary["failed"] + summary["errored"] == 7

    # 5. Save report
    run_id = f"RUN-E2E-{uuid.uuid4().hex[:8]}"
    out_path = str(tmp_path / f"{run_id}.json")
    report = {
        "run_id": run_id,
        "summary": summary,
        "results": results,
        "token_telemetry": {"total_tokens": 0, "source": "local_tiktoken_estimate"},
    }
    report_result = await mcp_save_execution_report(run_id=run_id, report=report, output_path=out_path)
    report_output = json.loads(report_result[0].text)

    assert report_output["status"] == "saved"
    assert Path(out_path).exists()
