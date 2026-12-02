"""Unit tests for budget helpers."""

import pytest

from src.agent.model_router import ModelRouter
from src.tracking.ai_budget import estimate_call_tokens
from src.tracking.exceptions import BudgetExceededError


def test_estimate_call_tokens_positive():
    est_in, est_out = estimate_call_tokens("hello world", output_reserve=100)
    assert est_in > 0
    assert est_out == 100


def test_ensure_ai_call_allowed_blocks_large_prompt():
    router = ModelRouter(
        config_path="config/config.yaml",
        strict_enforcement=True,
    )
    router.set_tracker(max_tokens=50, budget_usd=None, strict_enforcement=True)
    big_prompt = "word " * 500
    with pytest.raises(BudgetExceededError):
        router.ensure_ai_call_allowed("test_generation", "free", big_prompt, output_token_reserve=10)