"""Cursor CLI client for headless AI invocation.

Wraps ``agent -p --output-format json --model <model> --force`` to invoke
Cursor's AI models for test case generation and failure triage.

**Token warning:** Every invocation of :meth:`generate` sends prompts to
Cursor's AI models and consumes tokens/credits from your Cursor subscription.
The default ``free`` profile uses Cursor's included/free models ($0 marginal
cost but consumes subscription tokens). Paid profiles (``balanced``,
``performance``) consume paid credits.

This client is only invoked when the CLI is called with ``--ai``. Without
``--ai``, deterministic offline generation is used (zero credits consumed).
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time
from typing import Any


class CursorClientError(Exception):
    """Raised when Cursor CLI is unavailable, unauthenticated, or fails."""


class CursorClient:
    """Headless Cursor CLI wrapper for AI-powered test generation.

    Parameters
    ----------
    model:
        Cursor model name or ``"auto"`` for the free/included router.
        Paid models (e.g. ``gpt-5.3-codex-low``, ``claude-opus-5-think``)
        consume credits according to your Cursor plan.
    timeout:
        Maximum seconds to wait for a Cursor CLI response.
    max_retries:
        Maximum number of retry attempts for transient failures (timeouts,
        non-zero exit codes). Defaults to 2.
    retry_delay:
        Base delay in seconds between retries. Actual delay uses exponential
        backoff: ``retry_delay * 2^attempt``.
    """

    def __init__(
        self,
        model: str = "auto",
        timeout: float = 120.0,
        max_retries: int = 2,
        retry_delay: float = 1.0,
    ) -> None:
        self.model = self._resolve_model(model)
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self._agent_binary = shutil.which("agent")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _resolve_model(self, model: str) -> str:
        """Resolve a profile name to its Cursor CLI model name.

        If ``model`` is already a valid Cursor CLI model name (e.g. ``auto``,
        ``gpt-5.3-codex-low``), it is returned as-is. If it matches a profile
        name from ``config/config.yaml`` (e.g. ``balanced``, ``performance``),
        the corresponding model name is returned.
        """
        # Known Cursor CLI model names that don't need resolution
        known_models = {
            "auto", "gpt-5.3-codex-low", "gpt-5.3-codex-low-fast",
            "gpt-5.3-codex", "gpt-5.3-codex-fast",
            "gpt-5.3-codex-high", "gpt-5.3-codex-high-fast",
            "gpt-5.3-codex-xhigh", "gpt-5.3-codex-xhigh-fast",
            "gpt-5.2", "composer-2.5", "claude-opus-5-think",
        }
        if model in known_models:
            return model

        # Try to resolve profile name from config.yaml
        from pathlib import Path
        import yaml

        config_path = Path("config/config.yaml")
        if config_path.exists():
            try:
                with open(config_path, encoding="utf-8") as f:
                    config = yaml.safe_load(f)
                profiles = config.get("ai", {}).get("profiles", {})
                if model in profiles:
                    return profiles[model].get("model", model)
            except (json.JSONDecodeError, OSError, yaml.YAMLError):
                pass

        return model

    # ------------------------------------------------------------------
    # Availability checks
    # ------------------------------------------------------------------
    def is_available(self) -> bool:
        """Return True if the ``agent`` binary is installed and on PATH."""
        return self._agent_binary is not None

    def is_authenticated(self) -> bool:
        """Return True if the user appears logged into Cursor.

        Checks ~/.cursor/cli-config.json for an authInfo block (created by
        ``agent login``). Falls back to checking for common session files.
        """
        import json
        from pathlib import Path

        home = Path.home()

        # Primary: Cursor CLI stores auth in cli-config.json authInfo block
        cli_config = home / ".cursor" / "cli-config.json"
        if cli_config.exists():
            try:
                data = json.loads(cli_config.read_text(encoding="utf-8"))
                if data.get("authInfo"):
                    return True
            except (json.JSONDecodeError, OSError):
                pass

        # Fallback: check for common session files
        candidates = [
            home / ".cursor" / "session.json",
            home / ".cursor" / "config.json",
            home / ".config" / "Cursor" / "session.json",
        ]
        return any(c.exists() for c in candidates)

    def preflight_check(self) -> None:
        """Raise :class:`CursorClientError` if Cursor CLI cannot be used."""
        if not self.is_available():
            raise CursorClientError(
                "Cursor CLI ('agent') binary not found on PATH. "
                "Install Cursor CLI or run without --ai for deterministic generation."
            )
        if not self.is_authenticated():
            raise CursorClientError(
                "Cursor CLI is not authenticated. Run 'agent login' first, "
                "or run without --ai for deterministic generation."
            )

    # ------------------------------------------------------------------
    # Invocation
    # ------------------------------------------------------------------
    def generate(
        self,
        prompt: str,
        model: str | None = None,
    ) -> str:
        """Invoke Cursor CLI headless and return raw JSON output.

        **This consumes Cursor tokens/credits.** Only call this when the user
        has explicitly opted in via ``--ai``.

        Parameters
        ----------
        prompt:
            The full prompt (system instructions + sliced spec) to send.
        model:
            Override the model for this call. Defaults to ``self.model``.

        Returns
        -------
        str
            Raw JSON output from Cursor CLI.

        Raises
        ------
        CursorClientError
            If Cursor CLI is unavailable, unauthenticated, or returns an error
            after all retries are exhausted.
        """
        self.preflight_check()

        model_name = model or self.model
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                return self._invoke_once(model_name, prompt)
            except CursorClientError as exc:
                last_exc = exc
                # Don't retry on auth errors or preflight failures
                if "not found on PATH" in str(exc) or "not authenticated" in str(exc):
                    raise
                # Don't retry on the last attempt
                if attempt < self.max_retries:
                    delay = self.retry_delay * (2 ** attempt)
                    time.sleep(delay)
                    continue
                raise

        # Should not reach here, but satisfy type checkers
        if last_exc is not None:
            raise last_exc
        raise CursorClientError("Cursor CLI failed without a recoverable exception")

    def _invoke_once(
        self,
        model_name: str,
        prompt: str,
    ) -> str:
        """Invoke Cursor CLI once and return raw JSON output.

        Parameters
        ----------
        model_name : str
            The resolved Cursor CLI model name.
        prompt : str
            The full prompt to send.

        Returns
        -------
        str
            Raw JSON output from Cursor CLI.

        Raises
        ------
        CursorClientError
            If Cursor CLI returns a non-zero exit code or times out.
        """
        cmd = [
            self._agent_binary,
            "-p",
            prompt,
            "--output-format",
            "json",
            "--model",
            model_name,
            "--force",
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CursorClientError(
                f"Cursor CLI timed out after {self.timeout}s"
            ) from exc
        except FileNotFoundError as exc:
            raise CursorClientError(
                "Cursor CLI ('agent') binary not found."
            ) from exc

        if result.returncode != 0:
            stderr = result.stderr.strip() or "unknown error"
            raise CursorClientError(
                f"Cursor CLI exited with code {result.returncode}: {stderr}"
            )

        return result.stdout

    # ------------------------------------------------------------------
    # Telemetry
    # ------------------------------------------------------------------
    def parse_telemetry(self, output: str) -> dict[str, Any]:
        """Extract token telemetry from Cursor CLI JSON output.

        Cursor CLI may or may not include exact token counts depending on the
        model/router. When absent, callers should fall back to local
        ``tiktoken`` estimation.
        """
        try:
            data = json.loads(output)
        except json.JSONDecodeError:
            return {
                "source": "cursor_cli_json",
                "estimated": True,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "note": "Could not parse Cursor CLI JSON output",
            }

        # Cursor CLI may return a bare JSON array (test cases) without a
        # telemetry wrapper. Handle both dict and non-dict responses.
        if not isinstance(data, dict):
            return {
                "source": "cursor_cli_json",
                "estimated": True,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "note": "Cursor CLI output is not a JSON object; no telemetry available",
            }

        telemetry = data.get("telemetry") or data.get("usage") or {}
        input_tokens = telemetry.get("input_tokens", 0)
        output_tokens = telemetry.get("output_tokens", 0)
        # When no telemetry block is present, we're estimating.
        estimated = telemetry.get("estimated", not bool(telemetry))

        return {
            "source": "cursor_cli_json",
            "estimated": estimated,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        }
