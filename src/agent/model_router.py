"""Budget-aware model router."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from src.tracking.cost_calculator import CostCalculator
from src.tracking.exceptions import BudgetExceededError
from src.tracking.token_tracker import TokenTracker
from src.tracking.ai_budget import DEFAULT_OUTPUT_TOKEN_RESERVE, estimate_call_tokens


@dataclass(frozen=True)
class ModelSelection:
    """Result of a model selection."""

    stage: str
    profile: str
    model: str
    reason: str | None = None
    downgraded: bool = False
    blocked: bool = False


class ModelRouter:
    """Routes model selection per pipeline stage based on budget profile."""

    STAGE_GENERATION = "test_generation"
    STAGE_TRIAGE = "failure_triage"

    def __init__(
        self,
        config_path: str | Path,
        active_profile: str = "free",
        auto_downgrade_to_free: bool = True,
        strict_enforcement: bool = True,
    ) -> None:
        self.config_path = Path(config_path)
        self.active_profile = active_profile
        self.auto_downgrade_to_free = auto_downgrade_to_free
        self.strict_enforcement = strict_enforcement

        self.cost_calculator = CostCalculator.from_config(config_path)
        self.token_tracker: TokenTracker | None = None

        with open(config_path, encoding="utf-8") as f:
            config = yaml.safe_load(f)
        ai_cfg = config.get("ai", {})
        self.stage_overrides: dict[str, str | None] = ai_cfg.get(
            "stage_overrides", {}
        )
        self.auto_downgrade = ai_cfg.get("auto_downgrade_to_free", True)
        cfg_strict = ai_cfg.get("strict_budget_enforcement")
        if cfg_strict is not None:
            self.strict_enforcement = bool(cfg_strict)

    def set_tracker(
        self,
        max_tokens: int | None = None,
        budget_usd: float | None = None,
        *,
        strict_enforcement: bool | None = None,
    ) -> None:
        """Initialize (or reset) the token tracker with budget caps."""
        if strict_enforcement is None:
            strict_enforcement = self.strict_enforcement
        self.token_tracker = TokenTracker(
            max_tokens=max_tokens,
            budget_usd=budget_usd,
            auto_downgrade_to_free=self.auto_downgrade_to_free,
            strict_enforcement=strict_enforcement,
        )

    def select_model(
        self,
        stage: str,
        profile: str | None = None,
        estimated_input_tokens: int = 0,
        estimated_output_tokens: int = 0,
    ) -> ModelSelection:
        """Select the model for a given stage after budget checks."""
        profile = profile or self.active_profile

        override = self.stage_overrides.get(stage)
        if override is not None:
            profile = override
            reason = f"Stage override '{stage}' → profile '{profile}'"
            return ModelSelection(
                stage=stage,
                profile=profile,
                model=self._model_for_profile(profile),
                reason=reason,
                downgraded=False,
                blocked=False,
            )

        if self.token_tracker is not None:
            estimated_cost = self.cost_calculator.compute_cost(
                profile, estimated_input_tokens, estimated_output_tokens
            ).total_cost_usd

            profile_max_tokens = self.profile_max_tokens(profile)
            token_check = self.token_tracker.check_tokens(
                profile_max_tokens,
                estimated_input_tokens=estimated_input_tokens,
                estimated_output_tokens=estimated_output_tokens,
            )
            if not token_check.allowed:
                return ModelSelection(
                    stage=stage,
                    profile=profile,
                    model=self._model_for_profile(profile),
                    reason=token_check.reason,
                    downgraded=False,
                    blocked=True,
                )
            if token_check.downgraded_to_free:
                profile = "free"
                return ModelSelection(
                    stage=stage,
                    profile=profile,
                    model=self._model_for_profile(profile),
                    reason=token_check.reason,
                    downgraded=True,
                    blocked=False,
                )

            budget_check = self.token_tracker.check_budget(estimated_cost)

            if not budget_check.allowed:
                return ModelSelection(
                    stage=stage,
                    profile=profile,
                    model=self._model_for_profile(profile),
                    reason=budget_check.reason,
                    downgraded=False,
                    blocked=True,
                )

            if budget_check.downgraded_to_free:
                profile = "free"
                return ModelSelection(
                    stage=stage,
                    profile=profile,
                    model=self._model_for_profile(profile),
                    reason=budget_check.reason,
                    downgraded=True,
                    blocked=False,
                )

        return ModelSelection(
            stage=stage,
            profile=profile,
            model=self._model_for_profile(profile),
            reason=None,
            downgraded=False,
            blocked=False,
        )

    def ensure_ai_call_allowed(
        self,
        stage: str,
        profile: str,
        prompt: str,
        *,
        output_token_reserve: int = DEFAULT_OUTPUT_TOKEN_RESERVE,
    ) -> ModelSelection:
        """Pre-flight check before invoking Cursor CLI; raises if blocked."""
        est_in, est_out = estimate_call_tokens(prompt, output_token_reserve)
        selection = self.select_model(
            stage,
            profile,
            estimated_input_tokens=est_in,
            estimated_output_tokens=est_out,
        )
        if selection.blocked:
            raise BudgetExceededError(selection.reason or "Budget cap exceeded")
        return selection

    def _model_for_profile(self, profile: str) -> str:
        prof = self.cost_calculator.profiles.get(profile, {})
        return prof.get("model", "auto")

    def profile_max_tokens(self, profile: str) -> int | None:
        return self.cost_calculator.profile_max_tokens(profile)

    def list_profiles(self) -> list[str]:
        return self.cost_calculator.list_profiles()

    def tracker_summary(self) -> dict[str, Any] | None:
        if self.token_tracker is None:
            return None
        return self.token_tracker.summary()