"""Token tracking with budget caps and optional auto-downgrade guardrails.

Tracks cumulative tokens across a run, checks against ``--max-tokens`` and
``--budget-usd`` caps. With ``strict_enforcement=True`` (default when caps are
set from the CLI), projected usage for the *next* Cursor call blocks the call
instead of silently continuing or downgrading while still invoking AI.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class BudgetCheck:
    """Result of a budget check."""

    allowed: bool
    reason: str | None = None
    downgraded_to_free: bool = False
    total_tokens: int = 0
    total_cost_usd: float = 0.0


@dataclass
class TokenTracker:
    """Hybrid token tracker with budget caps.

    Parameters
    ----------
    max_tokens : int | None
        Hard token cap for the run.
    budget_usd : float | None
        Hard USD budget cap for the run.
    auto_downgrade_to_free : bool
        When True and ``strict_enforcement`` is False, may downgrade profile
        near caps instead of blocking.
    strict_enforcement : bool
        When True, exceed/over-cap checks return ``allowed=False`` (no AI call).
    downgrade_threshold : float
        Fraction (0.0–1.0) of budget at which to trigger soft downgrade.
    """

    def __init__(
        self,
        max_tokens: int | None = None,
        budget_usd: float | None = None,
        auto_downgrade_to_free: bool = True,
        strict_enforcement: bool = True,
        downgrade_threshold: float = 0.8,
    ) -> None:
        self.max_tokens = max_tokens
        self.budget_usd = budget_usd
        self.auto_downgrade_to_free = auto_downgrade_to_free
        self.strict_enforcement = strict_enforcement
        self.downgrade_threshold = max(0.0, min(1.0, downgrade_threshold))

        self._cumulative_input_tokens: int = 0
        self._cumulative_output_tokens: int = 0
        self._cumulative_cost_usd: float = 0.0
        self._downgraded: bool = False

    def accumulate(
        self,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
    ) -> None:
        """Add a token batch to the cumulative totals."""
        self._cumulative_input_tokens += input_tokens
        self._cumulative_output_tokens += output_tokens
        self._cumulative_cost_usd += cost_usd

    def check_tokens(
        self,
        profile_max_tokens: int | None,
        *,
        estimated_input_tokens: int = 0,
        estimated_output_tokens: int = 0,
    ) -> BudgetCheck:
        """Check whether another Cursor call fits under the token cap."""
        effective_cap = self.max_tokens
        if profile_max_tokens is not None:
            effective_cap = (
                profile_max_tokens
                if effective_cap is None
                else min(effective_cap, profile_max_tokens)
            )

        total_tokens = self._cumulative_input_tokens + self._cumulative_output_tokens
        projected = total_tokens + estimated_input_tokens + estimated_output_tokens

        if effective_cap is not None and projected > effective_cap:
            return BudgetCheck(
                allowed=False,
                reason=(
                    f"Projected token usage {projected} would exceed cap {effective_cap} "
                    f"(current {total_tokens}, this call ~{estimated_input_tokens + estimated_output_tokens})"
                ),
                downgraded_to_free=False,
                total_tokens=total_tokens,
                total_cost_usd=round(self._cumulative_cost_usd, 6),
            )

        if effective_cap is not None and total_tokens >= effective_cap:
            if self.strict_enforcement:
                return BudgetCheck(
                    allowed=False,
                    reason=f"Token cap {effective_cap} already reached ({total_tokens} used)",
                    downgraded_to_free=False,
                    total_tokens=total_tokens,
                    total_cost_usd=round(self._cumulative_cost_usd, 6),
                )
            if self.auto_downgrade_to_free and not self._downgraded:
                self._downgraded = True
                return BudgetCheck(
                    allowed=True,
                    reason=f"Token cap {effective_cap} reached; auto-downgraded to free profile",
                    downgraded_to_free=True,
                    total_tokens=total_tokens,
                    total_cost_usd=round(self._cumulative_cost_usd, 6),
                )
            return BudgetCheck(
                allowed=False,
                reason=f"Token cap {effective_cap} reached ({total_tokens} used)",
                downgraded_to_free=False,
                total_tokens=total_tokens,
                total_cost_usd=round(self._cumulative_cost_usd, 6),
            )

        if (
            not self.strict_enforcement
            and self.auto_downgrade_to_free
            and effective_cap is not None
            and not self._downgraded
            and total_tokens >= effective_cap * self.downgrade_threshold
        ):
            self._downgraded = True
            return BudgetCheck(
                allowed=True,
                reason=(
                    f"Token usage {total_tokens}/{effective_cap} >= "
                    f"{int(self.downgrade_threshold * 100)}% threshold; auto-downgraded to free"
                ),
                downgraded_to_free=True,
                total_tokens=total_tokens,
                total_cost_usd=round(self._cumulative_cost_usd, 6),
            )

        return BudgetCheck(
            allowed=True,
            reason=None,
            downgraded_to_free=False,
            total_tokens=total_tokens,
            total_cost_usd=round(self._cumulative_cost_usd, 6),
        )

    def check_budget(self, estimated_cost_usd: float) -> BudgetCheck:
        """Check whether the USD budget allows another generation."""
        projected_cost = self._cumulative_cost_usd + estimated_cost_usd
        total_tokens = self._cumulative_input_tokens + self._cumulative_output_tokens

        if self.budget_usd is not None and projected_cost > self.budget_usd:
            return BudgetCheck(
                allowed=False,
                reason=(
                    f"Projected USD cost ${projected_cost:.6f} would exceed "
                    f"budget ${self.budget_usd} (current ${self._cumulative_cost_usd:.6f})"
                ),
                downgraded_to_free=False,
                total_tokens=total_tokens,
                total_cost_usd=round(projected_cost, 6),
            )

        if self.budget_usd is not None and projected_cost >= self.budget_usd:
            if self.strict_enforcement:
                return BudgetCheck(
                    allowed=False,
                    reason=f"USD budget ${self.budget_usd} reached (${projected_cost:.6f} projected)",
                    downgraded_to_free=False,
                    total_tokens=total_tokens,
                    total_cost_usd=round(projected_cost, 6),
                )
            if self.auto_downgrade_to_free and not self._downgraded:
                self._downgraded = True
                return BudgetCheck(
                    allowed=True,
                    reason=f"USD budget ${self.budget_usd} reached; auto-downgraded to free profile",
                    downgraded_to_free=True,
                    total_tokens=total_tokens,
                    total_cost_usd=round(projected_cost, 6),
                )
            return BudgetCheck(
                allowed=False,
                reason=f"USD budget ${self.budget_usd} reached (${projected_cost:.6f} projected)",
                downgraded_to_free=False,
                total_tokens=total_tokens,
                total_cost_usd=round(projected_cost, 6),
            )

        if (
            not self.strict_enforcement
            and self.auto_downgrade_to_free
            and self.budget_usd is not None
            and not self._downgraded
            and projected_cost >= self.budget_usd * self.downgrade_threshold
        ):
            self._downgraded = True
            return BudgetCheck(
                allowed=True,
                reason=(
                    f"USD cost ${projected_cost:.6f} >= "
                    f"{int(self.downgrade_threshold * 100)}% of ${self.budget_usd} budget; auto-downgraded to free"
                ),
                downgraded_to_free=True,
                total_tokens=total_tokens,
                total_cost_usd=round(projected_cost, 6),
            )

        return BudgetCheck(
            allowed=True,
            reason=None,
            downgraded_to_free=False,
            total_tokens=total_tokens,
            total_cost_usd=round(projected_cost, 6),
        )

    @property
    def cumulative_input_tokens(self) -> int:
        return self._cumulative_input_tokens

    @property
    def cumulative_output_tokens(self) -> int:
        return self._cumulative_output_tokens

    @property
    def cumulative_total_tokens(self) -> int:
        return self._cumulative_input_tokens + self._cumulative_output_tokens

    @property
    def cumulative_cost_usd(self) -> float:
        return round(self._cumulative_cost_usd, 6)

    @property
    def downgraded(self) -> bool:
        return self._downgraded

    def summary(self) -> dict[str, Any]:
        return {
            "input_tokens": self._cumulative_input_tokens,
            "output_tokens": self._cumulative_output_tokens,
            "total_tokens": self.cumulative_total_tokens,
            "cost_usd": self.cumulative_cost_usd,
            "downgraded": self._downgraded,
            "max_tokens": self.max_tokens,
            "budget_usd": self.budget_usd,
            "strict_enforcement": self.strict_enforcement,
        }