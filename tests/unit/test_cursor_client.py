"""Unit tests for src.agent.cursor_client.CursorClient (mocked, no tokens).

All Cursor CLI invocations are mocked — no ``agent -p`` call is ever made,
so zero Cursor tokens/credits are consumed by these tests.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.agent.cursor_client import CursorClient, CursorClientError


# ---------------------------------------------------------------------------
# Fixtures: control binary availability and auth state without touching disk
# ---------------------------------------------------------------------------
@pytest.fixture
def client_no_binary():
    """CursorClient with no 'agent' binary on PATH."""
    with patch("shutil.which", return_value=None):
        yield CursorClient(model="auto")


@pytest.fixture
def client_binary_no_auth():
    """CursorClient with binary present but not authenticated."""
    with patch("shutil.which", return_value="/usr/local/bin/agent"), patch(
        "pathlib.Path.exists", return_value=False
    ):
        yield CursorClient(model="auto")


@pytest.fixture
def client_binary_auth():
    """CursorClient with binary present and authenticated."""
    with patch("shutil.which", return_value="/usr/local/bin/agent"), patch(
        "pathlib.Path.exists", return_value=True
    ):
        yield CursorClient(model="auto")


# ---------------------------------------------------------------------------
# is_available / is_authenticated / preflight_check
# ---------------------------------------------------------------------------
def test_is_available_false_when_no_binary(client_no_binary):
    assert client_no_binary.is_available() is False


def test_is_available_true_when_binary_present(client_binary_auth):
    assert client_binary_auth.is_available() is True


def test_is_authenticated_false(client_binary_no_auth):
    assert client_binary_no_auth.is_authenticated() is False


def test_preflight_raises_when_no_binary(client_no_binary):
    with pytest.raises(CursorClientError, match="not found on PATH"):
        client_no_binary.preflight_check()


def test_preflight_raises_when_not_authenticated(client_binary_no_auth):
    with pytest.raises(CursorClientError, match="not authenticated"):
        client_binary_no_auth.preflight_check()


def test_preflight_passes_when_available_and_auth(client_binary_auth):
    # Should not raise
    client_binary_auth.preflight_check()


# ---------------------------------------------------------------------------
# generate() — mocked subprocess, no real Cursor CLI invocation
# ---------------------------------------------------------------------------
def test_generate_returns_raw_output(client_binary_auth):
    fake_output = json.dumps(
        [
            {
                "test_id": "TC-AI-001",
                "endpoint": "/users",
                "method": "GET",
                "headers": {"Content-Type": "application/json"},
                "query_params": {},
                "payload": None,
                "expected_status": 200,
                "expected_schema": None,
                "scenario_category": "positive",
            }
        ]
    )

    with patch(
        "src.agent.cursor_client.subprocess.run",
        return_value=MagicMock(returncode=0, stdout=fake_output, stderr=""),
    ):
        result = client_binary_auth.generate("Generate test cases for /users")

    assert result == fake_output


def test_generate_raises_on_nonzero_exit(client_binary_auth):
    with patch(
        "src.agent.cursor_client.subprocess.run",
        return_value=MagicMock(returncode=1, stdout="", stderr="auth required"),
    ):
        with pytest.raises(CursorClientError, match="exited with code 1"):
            client_binary_auth.generate("prompt")


def test_generate_raises_on_timeout(client_binary_auth):
    with patch(
        "src.agent.cursor_client.subprocess.run",
        side_effect=__import__("subprocess").TimeoutExpired(cmd="agent", timeout=120),
    ):
        with pytest.raises(CursorClientError, match="timed out"):
            client_binary_auth.generate("prompt")


def test_generate_uses_custom_model(client_binary_auth):
    captured_cmd = {}

    def fake_run(cmd, **kwargs):
        captured_cmd["cmd"] = cmd
        return MagicMock(returncode=0, stdout="[]", stderr="")

    with patch("src.agent.cursor_client.subprocess.run", side_effect=fake_run):
        client_binary_auth.generate("prompt", model="gpt-4o-mini")

    assert "--model" in captured_cmd["cmd"]
    model_idx = captured_cmd["cmd"].index("--model")
    assert captured_cmd["cmd"][model_idx + 1] == "gpt-4o-mini"


# ---------------------------------------------------------------------------
# parse_telemetry
# ---------------------------------------------------------------------------
def test_parse_telemetry_extracts_counts(client_binary_auth):
    output = json.dumps(
        {
            "telemetry": {
                "input_tokens": 1200,
                "output_tokens": 800,
                "estimated": False,
            }
        }
    )
    tel = client_binary_auth.parse_telemetry(output)
    assert tel["input_tokens"] == 1200
    assert tel["output_tokens"] == 800
    assert tel["total_tokens"] == 2000
    assert tel["source"] == "cursor_cli_json"
    assert tel["estimated"] is False


def test_parse_telemetry_handles_missing_telemetry(client_binary_auth):
    output = json.dumps({"result": "ok"})
    tel = client_binary_auth.parse_telemetry(output)
    assert tel["input_tokens"] == 0
    assert tel["output_tokens"] == 0
    assert tel["total_tokens"] == 0
    assert tel["estimated"] is True


def test_parse_telemetry_handles_invalid_json(client_binary_auth):
    tel = client_binary_auth.parse_telemetry("not json at all")
    assert tel["input_tokens"] == 0
    assert tel["total_tokens"] == 0
    assert "Could not parse" in tel["note"]


# ---------------------------------------------------------------------------
# Confirmation that no real subprocess is invoked in these tests
# ---------------------------------------------------------------------------
def test_no_real_agent_invocation(client_binary_auth):
    """Verify that generate() does not call the real agent binary."""
    with patch("src.agent.cursor_client.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="[]", stderr="")
        client_binary_auth.generate("test prompt")
        mock_run.assert_called_once()
        # The command should start with the mocked binary path, not a real one.
        assert mock_run.call_args[0][0][0] == "/usr/local/bin/agent"
