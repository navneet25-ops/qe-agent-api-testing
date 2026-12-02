"""Unit tests for src.agent.cursor_client.CursorClient retry logic (mocked, no tokens).

All Cursor CLI invocations are mocked — no ``agent -p`` call is ever made,
so zero Cursor tokens/credits are consumed by these tests.
"""

from unittest.mock import MagicMock, patch
import subprocess

import pytest

from src.agent.cursor_client import CursorClient, CursorClientError


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def client():
    """CursorClient with mocked binary availability and auth."""
    with patch("shutil.which", return_value="/usr/local/bin/agent"), patch(
        "pathlib.Path.exists", return_value=True
    ):
        yield CursorClient(model="auto", max_retries=2, retry_delay=0.01)


# ---------------------------------------------------------------------------
# generate() retries on transient errors
# ---------------------------------------------------------------------------
def test_generate_retries_on_timeout(client):
    """Transient timeout triggers retry and eventual success."""
    fake_output = '{"test_id": "TC-001", "failure_category": "Application Bug"}'

    call_count = 0

    def fake_run(cmd, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise subprocess.TimeoutExpired(cmd="agent", timeout=120)
        return MagicMock(returncode=0, stdout=fake_output, stderr="")

    with patch("src.agent.cursor_client.subprocess.run", side_effect=fake_run):
        result = client.generate("test prompt")
        assert result == fake_output
        assert call_count == 3  # 1 initial + 2 retries


def test_generate_retries_on_nonzero_exit(client):
    """Non-zero exit code triggers retry and eventual success."""
    fake_output = '{"test_id": "TC-001", "failure_category": "Application Bug"}'

    call_count = 0

    def fake_run(cmd, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count < 2:
            return MagicMock(returncode=1, stdout="", stderr="temporary error")
        return MagicMock(returncode=0, stdout=fake_output, stderr="")

    with patch("src.agent.cursor_client.subprocess.run", side_effect=fake_run):
        result = client.generate("test prompt")
        assert result == fake_output
        assert call_count == 2  # 1 initial + 1 retry


def test_generate_raises_after_max_retries(client):
    """After max retries, CursorClientError is raised."""
    def fake_run(cmd, **kwargs):
        return MagicMock(returncode=1, stdout="", stderr="persistent error")

    with patch("src.agent.cursor_client.subprocess.run", side_effect=fake_run):
        with pytest.raises(CursorClientError, match="exited with code 1"):
            client.generate("test prompt")


def test_generate_raises_on_timeout_after_retries(client):
    """Timeout after all retries raises CursorClientError."""
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd="agent", timeout=120)

    with patch("src.agent.cursor_client.subprocess.run", side_effect=fake_run):
        with pytest.raises(CursorClientError, match="timed out"):
            client.generate("test prompt")


def test_generate_no_retry_on_auth_error(client):
    """Auth errors are not retried."""
    def fake_run(cmd, **kwargs):
        return MagicMock(returncode=1, stdout="", stderr="auth required")

    with patch("src.agent.cursor_client.subprocess.run", side_effect=fake_run):
        with pytest.raises(CursorClientError, match="auth"):
            client.generate("test prompt")


def test_generate_no_retry_on_binary_missing(client):
    """Missing binary is not retried."""
    with patch("shutil.which", return_value=None):
        client_no_binary = CursorClient(model="auto")
        with pytest.raises(CursorClientError, match="not found on PATH"):
            client_no_binary.generate("test prompt")


# ---------------------------------------------------------------------------
# _invoke_once
# ---------------------------------------------------------------------------
def test_invoke_once_returns_stdout(client):
    """_invoke_once returns stdout on success."""
    fake_output = '{"test_id": "TC-001"}'
    with patch(
        "src.agent.cursor_client.subprocess.run",
        return_value=MagicMock(returncode=0, stdout=fake_output, stderr=""),
    ):
        result = client._invoke_once("gpt-5.3-codex-low", "test prompt")
        assert result == fake_output


def test_invoke_once_raises_on_nonzero_exit(client):
    """_invoke_once raises CursorClientError on non-zero exit."""
    with patch(
        "src.agent.cursor_client.subprocess.run",
        return_value=MagicMock(returncode=1, stdout="", stderr="boom"),
    ):
        with pytest.raises(CursorClientError, match="boom"):
            client._invoke_once("gpt-5.3-codex-low", "test prompt")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
