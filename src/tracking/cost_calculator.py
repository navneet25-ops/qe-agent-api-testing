"""Cost calculation for budget-aware model profiles.

Computes USD cost from per-1K token rates defined in ``config/config.yaml``.

Pure Python — zero Cursor tokens consumed by this module itself. Cost is only
incurred when ``generate --ai`` or ``triage`` actually invokes Cursor CLI.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class ProfileCost:
    """Cost result for a token batch under a given profile."""

    profile: str
    model: str
    input_tokens: int
    output_tokens: int
    input_cost_usd: float
    output_cost_usd: float
    total_cost_usd: float


class CostCalculator:
    """Computes execution cost from per-1K token rates.

    Parameters
    ----------
    profiles : dict[str, dict]
        Mapping of profile name to profile config (model, input/output cost per 1K tokens).
    """

    def __init__(self, profiles: dict[str, dict[str, Any]]) -> None:
        self.profiles = profiles

    @classmethod
    def from_config(cls, config_path: str | Path) -> "CostCalculator":
        """Load profiles from ``config/config.yaml``."""
        with open(config_path, encoding="utf-8") as f:
            config = yaml.safe_load(f)
        ai_cfg = config.get("ai", {})
        profiles = ai_cfg.get("profiles", {})
        return cls(profiles=profiles)

    def _profile(self, profile: str) -> dict[str, Any]:
        """Return the profile config dict for the given name."""
        if profile not in self.profiles:
            raise ValueError(f"Unknown profile: {profile}. Available: {list(self.profiles.keys())}")
        return self.profiles[profile]

    def compute_cost(
        self,
        profile: str,
        input_tokens: int,
        output_tokens: int,
    ) -> ProfileCost:
        """Compute USD cost for a token batch under the given profile.

        Parameters
        ----------
        profile : str
            Profile name (``free``, ``balanced``, ``performance``).
        input_tokens : int
            Number of input tokens.
        output_tokens : int
            Number of output tokens.

        Returns
        -------
        ProfileCost
            Per-profile cost breakdown.
        """
        prof = self._profile(profile)
        model = prof.get("model", "auto")
        input_rate = prof.get("input_cost_per_1k", 0.0)
        output_rate = prof.get("output_cost_per_1k", 0.0)

        input_cost = input_tokens / 1000.0 * input_rate
        output_cost = output_tokens / 1000.0 * output_rate
        total_cost = input_cost + output_cost

        return ProfileCost(
            profile=profile,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            input_cost_usd=round(input_cost, 6),
            output_cost_usd=round(output_cost, 6),
            total_cost_usd=round(total_cost, 6),
        )

    def profile_max_tokens(self, profile: str) -> int | None:
        """Return the max_tokens_per_run for a profile, or None if unset."""
        prof = self._profile(profile)
        return prof.get("max_tokens_per_run")

    def list_profiles(self) -> list[str]:
        """Return all available profile names."""
        return list(self.profiles.keys())
