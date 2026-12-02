"""MCP stdio server for the QE Agent.

Exposes deterministic testing capabilities to Cursor CLI via stdio:
- list_endpoints
- get_endpoint_spec
- execute_test_batch
- read_seed_data
- save_execution_report

Designed to work with .cursor/mcp.json registration and spawned/torn down
cleanly per CLI run. Does not invoke the live Cursor agent (no credits consumed).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import TextContent, CallToolResult

from src.api.spec_parser import (
    load_spec,
    resolve_refs,
    strip_prose,
    list_endpoints as spec_list_endpoints,
    slice_by_tag,
    slice_by_endpoint,
    SpecParseError,
)
from src.api.request_executor import RequestExecutor
from src.api.response_validator import ResponseValidator
from src.tracking.token_counter import TokenCounter, count_tokens
from src.models.contracts import TestCase, ExecutionResult

server = MCPServer("qe-agent")

# In-memory state for the MCP server session
_state: dict[str, Any] = {
    "spec": None,
    "spec_path": None,
    "execution_results": [],
    "reports": [],
    "token_counter": TokenCounter(),
}


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
@server.tool()
async def list_endpoints(tag: str | None = None) -> list[TextContent]:
    """List all endpoints (path, method, tags, auth) in the loaded OpenAPI spec."""
    spec = _state["spec"]
    if spec is None:
        return [TextContent(type="text", text=json.dumps({"error": "No spec loaded. Load a spec first."}))]

    if tag:
        sliced = slice_by_tag(spec, tag)
        eps = spec_list_endpoints(sliced)
    else:
        eps = spec_list_endpoints(spec)

    summary = [
        {
            "method": ep["method"],
            "path": ep["path"],
            "tags": ep["tags"],
            "operation_id": ep["operation_id"],
            "auth": ep["auth"],
        }
        for ep in eps
    ]
    return [TextContent(type="text", text=json.dumps({"endpoints": summary, "count": len(summary)}, indent=2))]


@server.tool()
async def get_endpoint_spec(path: str | None = None, method: str | None = None, tag: str | None = None) -> list[TextContent]:
    """Retrieve a compressed, dereferenced spec slice for a specific endpoint or tag."""
    spec = _state["spec"]
    if spec is None:
        return [TextContent(type="text", text=json.dumps({"error": "No spec loaded."}))]

    if path and method:
        sliced = slice_by_endpoint(spec, path, method)
        if sliced is None:
            return [TextContent(type="text", text=json.dumps({"error": f"Endpoint {method.upper()} {path} not found."}))]
        resolved = resolve_refs(sliced)
        stripped = strip_prose(resolved)
    elif tag:
        sliced = slice_by_tag(spec, tag)
        resolved = resolve_refs(sliced)
        stripped = strip_prose(resolved)
    else:
        return [TextContent(type="text", text=json.dumps({"error": "Provide either path+method or tag."}))]

    _state["stripped_spec"] = stripped

    # Estimate tokens for the spec slice
    spec_text = json.dumps(stripped)
    _state["token_counter"].count_input(spec_text)

    return [TextContent(type="text", text=json.dumps(stripped, indent=2))]


@server.tool()
async def execute_test_batch(test_cases: list[dict[str, Any]], base_url: str) -> list[TextContent]:
    """Execute a batch of test cases against the target API and return results."""
    if not test_cases:
        return [TextContent(type="text", text=json.dumps({"error": "No test cases provided."}))]
    if not base_url:
        return [TextContent(type="text", text=json.dumps({"error": "base_url is required."}))]
    base_url = base_url.rstrip("/")

    executor = RequestExecutor(base_url=base_url)
    validator = ResponseValidator()

    results: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    skipped = 0
    errored = 0
    total_latency = 0.0

    for tc_raw in test_cases:
        try:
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
        except Exception as exc:
            results.append({
                "test_id": tc_raw.get("test_id", "unknown"),
                "status": "ERRORED",
                "error": f"Invalid test case: {exc}",
            })
            errored += 1
            continue

        exec_result = await executor.execute(tc)

        # Apply schema validation if an expected schema is present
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

        _state["execution_results"].append(result_dict)

        if final_status == "PASSED":
            passed += 1
        elif final_status == "FAILED":
            failed += 1
        else:
            errored += 1
        total_latency += exec_result.latency_ms

    # Token telemetry
    batch_text = json.dumps(test_cases)
    _state["token_counter"].count_input(batch_text)
    token_summary = _state["token_counter"].count_output(json.dumps(results))

    summary = {
        "total_tests": len(test_cases),
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "errored": errored,
        "duration_ms": round(total_latency, 2),
        "base_url": base_url,
    }

    output = {
        "summary": summary,
        "results": results,
        "token_telemetry": {
            "input_tokens": token_summary.input_tokens,
            "output_tokens": token_summary.output_tokens,
            "total_tokens": token_summary.total_tokens,
            "source": token_summary.source,
            "estimated": token_summary.estimated,
        },
    }

    return [TextContent(type="text", text=json.dumps(output, indent=2))]


@server.tool()
async def read_seed_data(key: str) -> list[TextContent]:
    """Load pre-configured test data or auth tokens for stateful endpoints."""
    return [TextContent(type="text", text=json.dumps({"key": key, "data": None, "note": "Seed data not configured."}))]


@server.tool()
async def save_execution_report(run_id: str, report: dict[str, Any], output_path: str | None = None) -> list[TextContent]:
    """Persist structured execution and telemetry results to a JSON report."""
    out_path = output_path or f"reports/{run_id}.json"
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    report_with_meta = {
        "run_id": run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "report": report,
    }

    path.write_text(json.dumps(report_with_meta, indent=2), encoding="utf-8")
    _state["reports"].append({"run_id": run_id, "path": str(path)})

    return [TextContent(type="text", text=json.dumps({"status": "saved", "path": str(path), "run_id": run_id}))]


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------
async def main() -> None:
    await server.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())
