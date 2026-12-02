"""Unit tests for src.api.request_executor.RequestExecutor."""

import asyncio
from typing import Any

import httpx
import pytest

from src.api.request_executor import RequestExecutor
from src.models.contracts import TestCase


def _make_tc(**kwargs) -> TestCase:
    defaults = {
        "test_id": "TC-1",
        "endpoint": "/users",
        "method": "GET",
        "headers": {},
        "query_params": {},
        "payload": None,
        "expected_status": 200,
        "expected_schema": None,
        "scenario_category": "positive",
    }
    defaults.update(kwargs)
    return TestCase(**defaults)


class TestRequestExecutor:
    def test_execute_returns_passed_when_status_matches(self):
        """A 200 response matching expected 200 returns PASSED."""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"status": "ok"})

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, client=client)

        tc = _make_tc(endpoint="/users", method="GET", expected_status=200)
        result = asyncio.run(executor.execute(tc))

        assert result.status == "PASSED"
        assert result.actual_status_code == 200
        assert result.latency_ms >= 0

    def test_execute_returns_failed_when_status_mismatches(self):
        """A 404 response when expecting 200 returns FAILED."""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"error": "not found"})

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, client=client)

        tc = _make_tc(endpoint="/users/999", method="GET", expected_status=200)
        result = asyncio.run(executor.execute(tc))

        assert result.status == "FAILED"
        assert result.actual_status_code == 404

    def test_execute_returns_errored_on_connection_error(self):
        """A connection error returns ERRORED."""

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, max_retries=1, client=client)

        tc = _make_tc(endpoint="/users", method="GET", expected_status=200)
        result = asyncio.run(executor.execute(tc))

        assert result.status == "ERRORED"
        assert result.actual_status_code is None
        assert "connection refused" in (result.schema_errors or [""])[0]

    def test_auth_header_injected_from_seed_data(self):
        """Authorization header is injected from seed_data when not already set."""

        captured: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["authorization"] = request.headers.get("authorization", "")
            return httpx.Response(200, json={"status": "ok"})

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, client=client)

        tc = _make_tc(endpoint="/admin/secrets", method="GET", expected_status=200)
        seed_data = {"auth_token": "Bearer seed-token-123"}
        result = asyncio.run(executor.execute(tc, seed_data=seed_data))

        assert result.status == "PASSED"
        assert captured["authorization"] == "Bearer seed-token-123"

    def test_path_substitution_from_seed_data(self):
        """{user_id} in the path is replaced from seed_data."""

        captured: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"id": 1, "name": "Alice"})

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, client=client)

        tc = _make_tc(endpoint="/users/{user_id}", method="GET", expected_status=200)
        seed_data = {"user_id": 42}
        result = asyncio.run(executor.execute(tc, seed_data=seed_data))

        assert result.status == "PASSED"
        assert "/users/42" in captured["url"]

    def test_existing_auth_header_not_overwritten(self):
        """An existing Authorization header in test_case is not replaced by seed_data."""

        captured: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["authorization"] = request.headers.get("authorization", "")
            return httpx.Response(200, json={"status": "ok"})

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, client=client)

        tc = _make_tc(
            endpoint="/admin/secrets",
            method="GET",
            expected_status=200,
            headers={"Authorization": "Bearer explicit-token"},
        )
        seed_data = {"auth_token": "Bearer seed-token-123"}
        result = asyncio.run(executor.execute(tc, seed_data=seed_data))

        assert result.status == "PASSED"
        assert captured["authorization"] == "Bearer explicit-token"

    def test_redacted_headers_in_snapshot(self):
        """Authorization header is redacted in request_snapshot."""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"status": "ok"})

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, client=client)

        tc = _make_tc(
            endpoint="/admin/secrets",
            method="GET",
            expected_status=200,
            headers={"Authorization": "Bearer secret-token", "X-API-Key": "secret-key"},
        )
        result = asyncio.run(executor.execute(tc))

        req_headers = result.request_snapshot["headers"]
        assert req_headers["Authorization"] == "**REDACTED**"
        assert req_headers["X-API-Key"] == "**REDACTED**"

    def test_post_sends_json_payload(self):
        """POST requests send the payload as JSON body."""

        received_body: dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            import json as _json

            received_body["data"] = _json.loads(request.content)
            return httpx.Response(201, json={"id": 4, "name": "New"})

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, client=client)

        tc = _make_tc(
            endpoint="/users",
            method="POST",
            expected_status=201,
            payload={"name": "New", "email": "new@example.com", "role": "user"},
        )
        result = asyncio.run(executor.execute(tc))

        assert result.status == "PASSED"
        assert received_body["data"]["name"] == "New"

    def test_get_does_not_send_body(self):
        """GET requests do not send a JSON body."""

        captured: dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["content"] = request.content
            return httpx.Response(200, json=[])

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, client=client)

        tc = _make_tc(endpoint="/users", method="GET", expected_status=200)
        result = asyncio.run(executor.execute(tc))

        assert result.status == "PASSED"
        assert captured["content"] == b""

    def test_query_params_sent(self):
        """Query parameters are included in the request."""

        captured: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["params"] = str(request.url.params)
            return httpx.Response(200, json=[])

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, client=client)

        tc = _make_tc(
            endpoint="/orders",
            method="GET",
            expected_status=200,
            query_params={"status": "paid"},
        )
        result = asyncio.run(executor.execute(tc))

        assert result.status == "PASSED"
        assert "status=paid" in captured["params"]

    def test_result_is_execution_result_type(self):
        """execute() returns an ExecutionResult instance."""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"status": "ok"})

        transport = httpx.MockTransport(handler)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        executor = RequestExecutor(base_url="http://testserver", timeout=5.0, client=client)

        tc = _make_tc()
        result = asyncio.run(executor.execute(tc))

        from src.models.contracts import ExecutionResult
        assert isinstance(result, ExecutionResult)
        assert result.test_id == "TC-1"
        assert result.endpoint == "/users"
        assert result.method == "GET"
