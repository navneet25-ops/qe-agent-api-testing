"""Deterministic API request executor.

Runs HTTP requests against a target API using HTTPX, with auth injection,
bounded retries, configurable timeouts, and seed-data path substitution.

No AI is involved here — purely deterministic Python execution.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import httpx

from src.models.contracts import ExecutionResult, TestCase
from src.utils.redactor import redact_headers


class RequestExecutor:
    """Executes a single TestCase against a target API deterministically."""

    def __init__(
        self,
        base_url: str,
        timeout: float = 30.0,
        max_retries: int = 2,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self._client = client

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    async def execute(
        self,
        test_case: TestCase,
        seed_data: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        """Execute one TestCase and return an ExecutionResult.

        Parameters
        ----------
        test_case:
            The Pydantic-validated test case to execute.
        seed_data:
            Optional mapping of seed values (e.g. auth tokens, pre-seeded IDs)
            used to substitute path params and inject auth headers.
        """
        seed_data = seed_data or {}
        # Flatten nested seed data (e.g. {"users": {"valid_user_id": 1}} -> {"valid_user_id": 1})
        flat_seed: dict[str, Any] = {}
        for _group, _values in seed_data.items():
            if isinstance(_values, dict):
                flat_seed.update(_values)
            else:
                flat_seed[_group] = _values
        url = self._build_url(test_case.endpoint, flat_seed)
        headers = self._build_headers(test_case.headers, flat_seed)
        query_params = dict(test_case.query_params)
        payload = self._build_payload(test_case.method, test_case.payload, flat_seed)

        start = datetime.now(timezone.utc)

        try:
            if self._client is not None:
                resp = await self._request_with_retries(
                    self._client,
                    test_case.method,
                    url,
                    headers=headers,
                    params=query_params,
                    json=payload,
                )
            else:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await self._request_with_retries(
                        client,
                        test_case.method,
                        url,
                        headers=headers,
                        params=query_params,
                        json=payload,
                    )
            end = datetime.now(timezone.utc)
            latency_ms = round((end - start).total_seconds() * 1000, 2)

            actual_status = resp.status_code
            schema_errors: list[str] = []

            response_body: Any = None
            if resp.headers.get("content-type", "").startswith("application/json"):
                try:
                    response_body = resp.json()
                except Exception:
                    response_body = None
                    schema_errors.append("Response body is not valid JSON")

            result = ExecutionResult(
                test_id=test_case.test_id,
                endpoint=test_case.endpoint,
                method=test_case.method,
                status="PASSED" if actual_status == test_case.expected_status else "FAILED",
                actual_status_code=actual_status,
                latency_ms=latency_ms,
                schema_errors=schema_errors,
                request_snapshot={
                    "method": test_case.method,
                    "url": url,
                    "headers": redact_headers(headers),
                    "query_params": query_params,
                    "payload": payload,
                },
                response_snapshot={
                    "status_code": actual_status,
                    "headers": redact_headers(dict(resp.headers)),
                    "body_preview": resp.text[:500],
                    "body": response_body,
                },
            )

        except Exception as exc:
            end = datetime.now(timezone.utc)
            latency_ms = round((end - start).total_seconds() * 1000, 2)
            result = ExecutionResult(
                test_id=test_case.test_id,
                endpoint=test_case.endpoint,
                method=test_case.method,
                status="ERRORED",
                actual_status_code=None,
                latency_ms=latency_ms,
                schema_errors=[str(exc)],
                request_snapshot={
                    "method": test_case.method,
                    "url": url,
                    "headers": redact_headers(headers),
                },
                response_snapshot={"error": str(exc)},
            )

        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _build_url(self, endpoint: str, seed_data: dict[str, Any]) -> str:
        """Substitute path parameters (e.g. {user_id}) from seed_data."""
        url = f"{self.base_url}{endpoint}"
        # Replace {param} placeholders with seed values when available.
        import re

        def replacer(match: Any) -> str:
            param = match.group(1)
            return str(seed_data.get(param, match.group(0)))

        url = re.sub(r"\{(\w+)\}", replacer, url)
        return url

    def _build_headers(
        self,
        headers: dict[str, str],
        seed_data: dict[str, Any],
    ) -> dict[str, str]:
        """Merge test_case headers with auth injected from seed_data."""
        merged = dict(headers)
        # Inject Authorization from seed_data if present and not already set.
        if "authorization" not in {k.lower() for k in merged}:
            auth = seed_data.get("auth_token") or seed_data.get("authorization")
            if auth:
                merged["Authorization"] = auth
        # Inject X-API-Key from seed_data if present.
        if "x-api-key" not in {k.lower() for k in merged}:
            api_key = seed_data.get("x_api_key") or seed_data.get("x-api-key")
            if api_key:
                merged["X-API-Key"] = api_key
        return merged

    def _build_payload(
        self,
        method: str,
        payload: Any,
        seed_data: dict[str, Any],
    ) -> Any:
        """Return the request body for methods that support a body."""
        if method not in ("POST", "PUT", "PATCH"):
            return None
        return payload

    async def _request_with_retries(
        self,
        client: httpx.AsyncClient,
        method: str,
        url: str,
        **kwargs: Any,
    ) -> httpx.Response:
        """Send a request with bounded exponential-backoff retries on network errors."""
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                return await client.request(method, url, **kwargs)
            except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    import asyncio

                    await asyncio.sleep(0.5 * (2 ** attempt))
        if last_exc is not None:
            raise last_exc
        # Should not reach here, but satisfy type checkers.
        raise RuntimeError("Request failed without a recoverable exception")
