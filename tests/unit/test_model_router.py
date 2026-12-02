"""Unit tests for src.agent.model_router.ModelRouter (mocked, zero tokens)."""

from pathlib import Path
from unittest.mock import patch

import pytest

from src.agent.model_router import ModelRouter, ModelSelection


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def router():
    return ModelRouter(config_path="config/config.yaml", active_profile="free")


# ---------------------------------------------------------------------------
# select_model - profile override
# ---------------------------------------------------------------------------
def test_select_model_default_profile(router):
    selection = router.select_model(stage="test_generation")
    assert selection.stage == "test_generation"
    assert selection.profile == "free"
    assert selection.model == "auto"
    assert selection.downgraded is False


def test_select_model_profile_override(router):
    selection = router.select_model(stage="test_generation", profile="balanced")
    assert selection.profile == "balanced"
    assert selection.model == "gpt-5.3-codex-low"


def test_select_model_performance_profile(router):
    selection = router.select_model(stage="test_generation", profile="performance")
    assert selection.profile == "performance"
    assert selection.model == "claude-opus-5-think"


# ---------------------------------------------------------------------------
# Stage overrides
# ---------------------------------------------------------------------------
def test_select_model_stage_override(router):
    # failure_triage has no override in config, so it uses active profile
    selection = router.select_model(stage="failure_triage", profile="free")
    assert selection.profile == "free"


# ---------------------------------------------------------------------------
# Budget check - no tracker
# ---------------------------------------------------------------------------
def test_select_model_no_tracker(router):
    """Without a tracker, selection just returns the profile/model."""
    selection = router.select_model(stage="test_generation", profile="balanced")
    assert selection.profile == "balanced"
    assert selection.model == "gpt-5.3-codex-low"
    assert selection.reason is None


# ---------------------------------------------------------------------------
# Budget check - with tracker, under cap
# ---------------------------------------------------------------------------
def test_select_model_with_tracker_under_cap(router):
    router.set_tracker(max_tokens=15000, budget_usd=None)
    selection = router.select_model(
        stage="test_generation", profile="balanced",
        estimated_input_tokens=1000, estimated_output_tokens=500,
    )
    assert selection.profile == "balanced"
    assert selection.model == "gpt-5.3-codex-low"
    assert selection.downgraded is False


# ---------------------------------------------------------------------------
# Budget check - with tracker, auto-downgrade
# ---------------------------------------------------------------------------
def test_select_model_auto_downgrade_to_free(router):
    router.set_tracker(max_tokens=1000, budget_usd=None, strict_enforcement=False)
    router.token_tracker.accumulate(500, 500, 0.0)  # total 1000 == cap
    selection = router.select_model(
        stage="test_generation", profile="balanced",
        estimated_input_tokens=0, estimated_output_tokens=0,
    )
    assert selection.profile == "free"
    assert selection.model == "auto"
    assert selection.downgraded is True
    assert selection.blocked is False
    assert "auto-downgraded" in (selection.reason or "")


# ---------------------------------------------------------------------------
# Budget check - with tracker, hard block (no auto-downgrade)
# ---------------------------------------------------------------------------
def test_select_model_hard_block_no_downgrade():
    router = ModelRouter(
        config_path="config/config.yaml",
        active_profile="balanced",
        auto_downgrade_to_free=False,
        strict_enforcement=True,
    )
    router.set_tracker(max_tokens=1000, budget_usd=None, strict_enforcement=True)
    router.token_tracker.accumulate(900, 200, 0.0)  # total 1100 > 1000
    selection = router.select_model(
        stage="test_generation", profile="balanced",
        estimated_input_tokens=0, estimated_output_tokens=0,
    )
    assert selection.profile == "balanced"
    assert selection.downgraded is False
    assert selection.blocked is True
    assert selection.reason is not None
    assert "Token cap" in selection.reason or "exceed" in selection.reason.lower()


# ---------------------------------------------------------------------------
# profile_max_tokens
# ---------------------------------------------------------------------------
def test_profile_max_tokens(router):
    assert router.profile_max_tokens("free") == 15000
    assert router.profile_max_tokens("balanced") == 25000
    assert router.profile_max_tokens("performance") == 40000


# ---------------------------------------------------------------------------
# list_profiles
# ---------------------------------------------------------------------------
def test_list_profiles(router):
    assert router.list_profiles() == ["free", "balanced", "performance"]


# ---------------------------------------------------------------------------
# tracker_summary
# ---------------------------------------------------------------------------
def test_tracker_summary_none_when_no_tracker(router):
    assert router.tracker_summary() is None


def test_tracker_summary_when_tracker(router):
    router.set_tracker(max_tokens=10000, budget_usd=0.5)
    router.token_tracker.accumulate(1000, 500, 0.002)
    summary = router.tracker_summary()
    assert summary["total_tokens"] == 1500
    assert summary["cost_usd"] == 0.002


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
