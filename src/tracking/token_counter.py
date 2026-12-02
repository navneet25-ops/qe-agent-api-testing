"""Token counting with tiktoken provider telemetry and a deterministic local fallback.

Designed to be independent of the MCP stdio server so it can be unit-tested in
isolation and later integrated into `src/mcp/server.py` (Phase 2C).

Telemetry hierarchy (per Phase 1C / Phase 3B):
  1. Provider-reported tokens (Cursor CLI JSON) — exact, preferred
  2. Local `tiktoken` estimate — deterministic, labeled as estimated
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

try:  # tiktoken is the local deterministic estimator
    import tiktoken

    _TIKTOKEN_AVAILABLE = True
except Exception:  # pragma: no cover - tiktoken may be absent in some envs
    tiktoken = None  # type: ignore[assignment]
    _TIKTOKEN_AVAILABLE = False


@dataclass
class TokenCount:
    """Result of a token count operation."""

    input_tokens: int
    output_tokens: int
    total_tokens: int
    source: str  # "cursor_cli_json" | "local_tiktoken_estimate" | "local_whitespace_estimate"
    model: Optional[str] = None
    estimated: bool = False


class TokenCounter:
    """Modular token counter with tiktoken and whitespace fallback.

    Parameters
    ----------
    model : str | None
        tiktoken model name (e.g. ``"gpt-4o-mini"``, ``"cl100k_base"``).
        When ``None``, defaults to ``"cl100k_base"`` which is a reasonable
        general-purpose fallback for Cursor/free-tier models.
    """

    def __init__(self, model: Optional[str] = None) -> None:
        self.model = model or "cl100k_base"
        self._encoder = None
        if _TIKTOKEN_AVAILABLE:
            try:
                self._encoder = tiktoken.get_encoding(self.model)
            except Exception:
                # Unknown model name: fall back to cl100k_base
                try:
                    self._encoder = tiktoken.get_encoding("cl100k_base")
                    self.model = "cl100k_base"
                except Exception:
                    self._encoder = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def count_input(self, text: str) -> TokenCount:
        """Count tokens in input text (prompt + tool payloads)."""
        return self._count(text, is_output=False)

    def count_output(self, text: str) -> TokenCount:
        """Count tokens in generated output text."""
        return self._count(text, is_output=True)

    def count_batch(self, texts: list[str]) -> TokenCount:
        """Count tokens across multiple texts combined."""
        combined = "\n".join(texts)
        return self._count(combined, is_output=False)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------
    def _count(self, text: str, is_output: bool) -> TokenCount:
        if not text:
            return TokenCount(
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
                source="local_whitespace_estimate",
                model=self.model,
                estimated=True,
            )

        if self._encoder is not None:
            n = len(self._encoder.encode(text))
            source = "local_tiktoken_estimate"
        else:
            n = len(text.split())
            source = "local_whitespace_estimate"

        return TokenCount(
            input_tokens=n if not is_output else 0,
            output_tokens=n if is_output else 0,
            total_tokens=n,
            source=source,
            model=self.model,
            estimated=True,
        )


def count_tokens(
    text: str,
    *,
    model: Optional[str] = None,
    is_output: bool = False,
) -> TokenCount:
    """Convenience function: count tokens in a single string."""
    counter = TokenCounter(model=model)
    return counter.count_output(text) if is_output else counter.count_input(text)
