"""Unit tests for src.tracking.cost_calculator.CostCalculator (mocked, zero tokens)."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from src.tracking.cost_calculator import CostCalculator, ProfileCost


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_profiles():
    """Minimal profiles dict for testing."""
    return {
        "free": {
            "model": "auto",
            "input_cost_per_1k": 0.0,
            "output_cost_per_1k": 0.0,
            "max_tokens_per_run": 15000,
        },
        "balanced": {
            "model": "gpt-4o-mini",
            "input_cost_per_1k": 0.00015,
            "output_cost_per_1k": 0.00060,
            "max_tokens_per_run": 25000,
        },
        "performance": {
            "model": "claude-3-7-sonnet",
            "input_cost_per_1k": 0.003,
            "output_cost_per_1k": 0.015,
            "max_tokens_per_run": 40000,
        },
    }


@pytest.fixture
def calc(sample_profiles):
    return CostCalculator(profiles=sample_profiles)


# ---------------------------------------------------------------------------
# compute_cost
# ---------------------------------------------------------------------------
def test_compute_cost_free_profile_zero(calc):
    """Free profile: zero cost regardless of tokens."""
    result = calc.compute_cost("free", 10000, 5000)
    assert isinstance(result, ProfileCost)
    assert result.profile == "free"
    assert result.model == "auto"
    assert result.input_cost_usd == 0.0
    assert result.output_cost_usd == 0.0
    assert result.total_cost_usd == 0.0


def test_compute_cost_balanced(calc):
    """Balanced profile: correct per-1K token pricing."""
    result = calc.compute_cost("balanced", 3000, 2000)
    assert result.profile == "balanced"
    assert result.model == "gpt-4o-mini"
    assert result.input_cost_usd == round(3000 / 1000.0 * 0.00015, 6)
    assert result.output_cost_usd == round(2000 / 1000.0 * 0.00060, 6)
    assert result.total_cost_usd == round(result.input_cost_usd + result.output_cost_usd, 6)


def test_compute_cost_performance(calc):
    """Performance profile: higher per-1K token pricing."""
    result = calc.compute_cost("performance", 4000, 1000)
    assert result.profile == "performance"
    assert result.model == "claude-3-7-sonnet"
    assert result.input_cost_usd == round(4000 / 1000.0 * 0.003, 6)
    assert result.output_cost_usd == round(1000 / 1000.0 * 0.015, 6)
    assert result.total_cost_usd == round(result.input_cost_usd + result.output_cost_usd, 6)


def test_compute_cost_zero_tokens(calc):
    """Zero tokens: zero cost."""
    result = calc.compute_cost("balanced", 0, 0)
    assert result.total_cost_usd == 0.0


def test_compute_cost_unknown_profile_raises(calc):
    """Unknown profile raises ValueError."""
    with pytest.raises(ValueError, match="Unknown profile"):
        calc.compute_cost("nonexistent", 100, 100)


# ---------------------------------------------------------------------------
# profile_max_tokens
# ---------------------------------------------------------------------------
def test_profile_max_tokens(calc):
    assert calc.profile_max_tokens("free") == 15000
    assert calc.profile_max_tokens("balanced") == 25000
    assert calc.profile_max_tokens("performance") == 40000


def test_profile_max_tokens_unknown_profile_raises(calc):
    with pytest.raises(ValueError):
        calc.profile_max_tokens("nonexistent")


# ---------------------------------------------------------------------------
# list_profiles
# ---------------------------------------------------------------------------
def test_list_profiles(calc):
    assert calc.list_profiles() == ["free", "balanced", "performance"]


# ---------------------------------------------------------------------------
# from_config (loads from real config.yaml)
# ---------------------------------------------------------------------------
def test_from_config_loads_real_config():
    """Loading from the real config.yaml works."""
    calc = CostCalculator.from_config("config/config.yaml")
    assert "free" in calc.list_profiles()
    assert "balanced" in calc.list_profiles()
    assert "performance" in calc.list_profiles()
    result = calc.compute_cost("free", 1000, 1000)
    assert result.total_cost_usd == 0.0


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
