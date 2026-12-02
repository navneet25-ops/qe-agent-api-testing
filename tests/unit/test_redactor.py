"""Unit tests for src.utils.redactor (redaction utilities).

Zero Cursor tokens consumed — pure Python unit tests.
"""

import pytest

from src.utils.redactor import (
    REDACTED_VALUE,
    redact_dict,
    redact_headers,
    redact_list,
    redact_snapshot,
    redact_text,
    redact_value,
)


# ---------------------------------------------------------------------------
# redact_headers
# ---------------------------------------------------------------------------
def test_redact_headers_masks_authorization():
    """Authorization header value is redacted."""
    result = redact_headers({"Authorization": "Bearer secret-token-123"})
    assert result["Authorization"] == REDACTED_VALUE


def test_redact_headers_masks_x_api_key():
    """X-API-Key header value is redacted."""
    result = redact_headers({"X-API-Key": "sk-1234567890"})
    assert result["X-API-Key"] == REDACTED_VALUE


def test_redact_headers_masks_cookie():
    """Cookie header value is redacted."""
    result = redact_headers({"Cookie": "session=abc123"})
    assert result["Cookie"] == REDACTED_VALUE


def test_redact_headers_case_insensitive():
    """Header name matching is case-insensitive."""
    result = redact_headers({"AUTHORIZATION": "Bearer token"})
    assert result["AUTHORIZATION"] == REDACTED_VALUE
    result = redact_headers({"authorization": "Bearer token"})
    assert result["authorization"] == REDACTED_VALUE


def test_redact_headers_keeps_non_secret():
    """Non-secret headers are preserved."""
    result = redact_headers({"Content-Type": "application/json", "Accept": "application/json"})
    assert result["Content-Type"] == "application/json"
    assert result["Accept"] == "application/json"


def test_redact_headers_empty():
    """Empty dict returns empty dict."""
    assert redact_headers({}) == {}


# ---------------------------------------------------------------------------
# redact_value
# ---------------------------------------------------------------------------
def test_redact_value_masks_secret_keys():
    """Secret key names are redacted."""
    assert redact_value("password", "hunter2") == REDACTED_VALUE
    assert redact_value("api_key", "sk-123") == REDACTED_VALUE
    assert redact_value("auth_token", "tok-abc") == REDACTED_VALUE
    assert redact_value("client_secret", "secret-xyz") == REDACTED_VALUE


def test_redact_value_keeps_non_secret():
    """Non-secret key values are preserved."""
    assert redact_value("username", "alice") == "alice"
    assert redact_value("endpoint", "/users") == "/users"
    assert redact_value("count", 42) == 42


def test_redact_value_partial_match():
    """Keys containing secret substrings are redacted."""
    assert redact_value("my_api_key", "sk-123") == REDACTED_VALUE
    assert redact_value("access_token_expires", "3600") == REDACTED_VALUE


# ---------------------------------------------------------------------------
# redact_dict
# ---------------------------------------------------------------------------
def test_redact_dict_redacts_secret_keys():
    """Secret keys in a dict are redacted."""
    data = {"username": "alice", "password": "hunter2", "api_key": "sk-123"}
    result = redact_dict(data)
    assert result["username"] == "alice"
    assert result["password"] == REDACTED_VALUE
    assert result["api_key"] == REDACTED_VALUE


def test_redact_dict_recurses_into_nested_dicts():
    """Nested dicts are redacted recursively."""
    data = {"user": {"username": "alice", "password": "hunter2"}}
    result = redact_dict(data)
    assert result["user"]["username"] == "alice"
    assert result["user"]["password"] == REDACTED_VALUE


def test_redact_dict_redacts_list_items():
    """List items that are dicts are redacted."""
    data = {"items": [{"username": "alice", "password": "hunter2"}, {"username": "bob", "password": "secret"}]}
    result = redact_dict(data)
    assert result["items"][0]["username"] == "alice"
    assert result["items"][0]["password"] == REDACTED_VALUE
    assert result["items"][1]["username"] == "bob"
    assert result["items"][1]["password"] == REDACTED_VALUE


# ---------------------------------------------------------------------------
# redact_list
# ---------------------------------------------------------------------------
def test_redact_list_redacts_dict_items():
    """Dict items in a list are redacted."""
    data = [{"username": "alice", "password": "hunter2"}, {"username": "bob", "password": "secret"}]
    result = redact_list(data)
    assert result[0]["username"] == "alice"
    assert result[0]["password"] == REDACTED_VALUE
    assert result[1]["username"] == "bob"
    assert result[1]["password"] == REDACTED_VALUE


# ---------------------------------------------------------------------------
# redact_text
# ---------------------------------------------------------------------------
def test_redact_text_masks_bearer_token():
    """Bearer tokens in Authorization headers are redacted."""
    text = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    result = redact_text(text)
    assert "Bearer" not in result
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in result
    assert "**REDACTED**" in result


def test_redact_text_masks_api_key_in_query():
    """API keys in query strings are redacted."""
    text = "GET /users?api_key=sk-1234567890&format=json"
    result = redact_text(text)
    assert "sk-1234567890" not in result
    assert "**REDACTED**" in result


def test_redact_text_masks_basic_auth():
    """Basic auth credentials in URLs are redacted."""
    text = "http://user:pass@example.com/api"
    result = redact_text(text)
    assert "user:pass" not in result
    assert "**REDACTED**:**REDACTED**" in result


# ---------------------------------------------------------------------------
# redact_snapshot
# ---------------------------------------------------------------------------
def test_redact_snapshot_redacts_headers():
    """Headers in snapshots are redacted."""
    snapshot = {
        "method": "GET",
        "url": "http://localhost:8123/users",
        "headers": {"Authorization": "Bearer secret-token", "Content-Type": "application/json"},
    }
    result = redact_snapshot(snapshot)
    assert result["headers"]["Authorization"] == REDACTED_VALUE
    assert result["headers"]["Content-Type"] == "application/json"


def test_redact_snapshot_redacts_response_headers():
    """Response headers in snapshots are redacted."""
    snapshot = {
        "status_code": 200,
        "headers": {"Authorization": "Bearer token", "Content-Type": "application/json"},
    }
    result = redact_snapshot(snapshot)
    assert result["headers"]["Authorization"] == REDACTED_VALUE


def test_redact_snapshot_preserves_non_secret():
    """Non-secret snapshot fields are preserved."""
    snapshot = {
        "method": "GET",
        "url": "http://localhost:8123/users",
        "status_code": 200,
    }
    result = redact_snapshot(snapshot)
    assert result["method"] == "GET"
    assert result["url"] == "http://localhost:8123/users"
    assert result["status_code"] == 200


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
