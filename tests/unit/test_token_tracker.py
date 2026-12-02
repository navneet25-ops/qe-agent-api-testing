"""Unit tests for src.tracking.token_tracker.TokenTracker (mocked, zero tokens)."""

import pytest

from src.tracking.token_tracker import BudgetCheck, TokenTracker


# ---------------------------------------------------------------------------
# accumulate
# ---------------------------------------------------------------------------
def test_accumulate_adds_tokens_and_cost():
    tracker = TokenTracker()
    tracker.accumulate(1000, 500, 0.001)
    assert tracker.cumulative_input_tokens == 1000
    assert tracker.cumulative_output_tokens == 500
    assert tracker.cumulative_total_tokens == 1500
    assert tracker.cumulative_cost_usd == 0.001


def test_accumulate_multiple_batches():
    tracker = TokenTracker()
    tracker.accumulate(1000, 500, 0.001)
    tracker.accumulate(2000, 1000, 0.002)
    assert tracker.cumulative_input_tokens == 3000
    assert tracker.cumulative_output_tokens == 1500
    assert tracker.cumulative_total_tokens == 4500
    assert tracker.cumulative_cost_usd == 0.003


# ---------------------------------------------------------------------------
# check_tokens (no cap)
# ---------------------------------------------------------------------------
def test_check_tokens_no_cap_allowed():
    tracker = TokenTracker()
    result = tracker.check_tokens(profile_max_tokens=None)
    assert result.allowed is True
    assert result.reason is None
    assert result.downgraded_to_free is False


# ---------------------------------------------------------------------------
# check_tokens (with cap, under limit)
# ---------------------------------------------------------------------------
def test_check_tokens_under_cap():
    tracker = TokenTracker(max_tokens=10000)
    tracker.accumulate(3000, 2000, 0.001)
    result = tracker.check_tokens(profile_max_tokens=15000)
    assert result.allowed is True
    assert result.total_tokens == 5000


# ---------------------------------------------------------------------------
# check_tokens (with cap, at limit -> block)
# ---------------------------------------------------------------------------
def test_check_tokens_at_cap_blocks():
    tracker = TokenTracker(max_tokens=5000, auto_downgrade_to_free=False)
    tracker.accumulate(3000, 2000, 0.001)  # total 5000
    result = tracker.check_tokens(profile_max_tokens=15000)
    assert result.allowed is False
    assert "Token cap 5000" in (result.reason or "")


# ---------------------------------------------------------------------------
# check_tokens (with cap, at limit -> auto-downgrade)
# ---------------------------------------------------------------------------
def test_check_tokens_at_cap_downgrades():
    tracker = TokenTracker(
        max_tokens=5000,
        auto_downgrade_to_free=True,
        strict_enforcement=False,
    )
    tracker.accumulate(3000, 2000, 0.001)  # total 5000
    result = tracker.check_tokens(profile_max_tokens=15000)
    assert result.allowed is True
    assert result.downgraded_to_free is True
    assert "auto-downgraded" in result.reason


def test_check_tokens_projected_exceed_blocks():
    tracker = TokenTracker(max_tokens=5000, strict_enforcement=True)
    tracker.accumulate(1000, 1000, 0.0)
    result = tracker.check_tokens(
        profile_max_tokens=15000,
        estimated_input_tokens=2000,
        estimated_output_tokens=1500,
    )
    assert result.allowed is False
    assert "Projected token usage" in (result.reason or "")


# ---------------------------------------------------------------------------
# check_tokens (downgrade threshold)
# ---------------------------------------------------------------------------
def test_check_tokens_downgrade_threshold():
    tracker = TokenTracker(
        max_tokens=10000,
        auto_downgrade_to_free=True,
        strict_enforcement=False,
        downgrade_threshold=0.8,
    )
    tracker.accumulate(8000, 0, 0.001)  # total 8000 = 80% of 10000
    result = tracker.check_tokens(profile_max_tokens=15000)
    assert result.allowed is True
    assert result.downgraded_to_free is True
    assert "80%" in result.reason


# ---------------------------------------------------------------------------
# check_budget (no cap)
# ---------------------------------------------------------------------------
def test_check_budget_no_cap_allowed():
    tracker = TokenTracker()
    result = tracker.check_budget(estimated_cost_usd=0.5)
    assert result.allowed is True


# ---------------------------------------------------------------------------
# check_budget (with cap, under limit)
# ---------------------------------------------------------------------------
def test_check_budget_under_cap():
    tracker = TokenTracker(budget_usd=1.0)
    result = tracker.check_budget(estimated_cost_usd=0.3)
    assert result.allowed is True


# ---------------------------------------------------------------------------
# check_budget (with cap, at limit -> block)
# ---------------------------------------------------------------------------
def test_check_budget_at_cap_blocks():
    tracker = TokenTracker(budget_usd=0.001, auto_downgrade_to_free=False)
    tracker.accumulate(0, 0, 0.001)
    result = tracker.check_budget(estimated_cost_usd=0.0001)
    assert result.allowed is False
    assert "USD" in (result.reason or "")


# ---------------------------------------------------------------------------
# check_budget (with cap, at limit -> auto-downgrade)
# ---------------------------------------------------------------------------
def test_check_budget_at_cap_downgrades():
    tracker = TokenTracker(
        budget_usd=0.001,
        auto_downgrade_to_free=True,
        strict_enforcement=False,
    )
    tracker.accumulate(0, 0, 0.001)
    result = tracker.check_budget(estimated_cost_usd=0.0)
    assert result.allowed is True
    assert result.downgraded_to_free is True
    assert "auto-downgraded" in result.reason


# ---------------------------------------------------------------------------
# check_budget (downgrade threshold)
# ---------------------------------------------------------------------------
def test_check_budget_downgrade_threshold():
    tracker = TokenTracker(
        budget_usd=1.0,
        auto_downgrade_to_free=True,
        strict_enforcement=False,
        downgrade_threshold=0.8,
    )
    tracker.accumulate(0, 0, 0.8)
    result = tracker.check_budget(estimated_cost_usd=0.0001)
    assert result.allowed is True
    assert result.downgraded_to_free is True
    assert "80%" in result.reason


# ---------------------------------------------------------------------------
# summary
# ---------------------------------------------------------------------------
def test_summary():
    tracker = TokenTracker(max_tokens=10000, budget_usd=0.5)
    tracker.accumulate(1000, 500, 0.002)
    summary = tracker.summary()
    assert summary["input_tokens"] == 1000
    assert summary["output_tokens"] == 500
    assert summary["total_tokens"] == 1500
    assert summary["cost_usd"] == 0.002
    assert summary["max_tokens"] == 10000
    assert summary["budget_usd"] == 0.5
    assert summary["downgraded"] is False


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
