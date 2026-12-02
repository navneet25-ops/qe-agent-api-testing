"""Unit tests for the modular token counter (tiktoken + fallback)."""

import pytest

from src.tracking.token_counter import TokenCounter, count_tokens, TokenCount


class TestTokenCounterBasic:
    def test_normal_text_input(self):
        counter = TokenCounter()
        result = counter.count_input("Hello world")
        assert result.total_tokens > 0
        assert result.input_tokens == result.total_tokens
        assert result.output_tokens == 0
        assert result.estimated is True

    def test_normal_text_output(self):
        counter = TokenCounter()
        result = counter.count_output("Hello world")
        assert result.total_tokens > 0
        assert result.output_tokens == result.total_tokens
        assert result.input_tokens == 0

    def test_empty_input(self):
        counter = TokenCounter()
        result = counter.count_input("")
        assert result.total_tokens == 0
        assert result.input_tokens == 0
        assert result.output_tokens == 0
        assert result.estimated is True

    def test_none_input(self):
        counter = TokenCounter()
        result = counter.count_input(None)  # type: ignore[arg-type]
        assert result.total_tokens == 0

    def test_whitespace_only(self):
        counter = TokenCounter()
        result = counter.count_input("   \n\t   ")
        # tiktoken may count whitespace tokens; whitespace fallback counts 0 words
        assert result.total_tokens >= 0


class TestTokenCounterEdgeCases:
    def test_special_characters(self):
        counter = TokenCounter()
        result = counter.count_input("!@#$%^&*()_+-=[]{}|;:,.<>?")
        assert result.total_tokens >= 0

    def test_unicode_text(self):
        counter = TokenCounter()
        result = counter.count_input("Hello 世界 🚀 café naïve")
        assert result.total_tokens > 0

    def test_newlines_and_tabs(self):
        counter = TokenCounter()
        result = counter.count_input("line1\nline2\tline3\n")
        assert result.total_tokens > 0

    def test_very_long_single_word(self):
        counter = TokenCounter()
        word = "a" * 10000
        result = counter.count_input(word)
        assert result.total_tokens > 0

    def test_repeated_text(self):
        counter = TokenCounter()
        single = counter.count_input("hello world ")
        repeated = counter.count_input("hello world " * 100)
        assert repeated.total_tokens >= single.total_tokens


class TestTokenCounterBatch:
    def test_count_batch(self):
        counter = TokenCounter()
        texts = ["hello", "world", "foo bar baz"]
        result = counter.count_batch(texts)
        assert result.total_tokens > 0
        assert result.input_tokens == result.total_tokens

    def test_count_batch_empty_list(self):
        counter = TokenCounter()
        result = counter.count_batch([])
        assert result.total_tokens == 0


class TestTokenCounterModel:
    def test_default_model(self):
        counter = TokenCounter()
        assert counter.model is not None
        assert len(counter.model) > 0

    def test_custom_model_name(self):
        counter = TokenCounter(model="cl100k_base")
        assert counter.model == "cl100k_base"
        result = counter.count_input("test")
        assert result.model == "cl100k_base"

    def test_unknown_model_falls_back(self):
        counter = TokenCounter(model="nonexistent-model-xyz")
        # Should fall back to cl100k_base without crashing
        result = counter.count_input("test")
        assert result.total_tokens > 0


class TestConvenienceFunction:
    def test_count_tokens_input(self):
        result = count_tokens("hello world", is_output=False)
        assert isinstance(result, TokenCount)
        assert result.total_tokens > 0

    def test_count_tokens_output(self):
        result = count_tokens("hello world", is_output=True)
        assert isinstance(result, TokenCount)
        assert result.output_tokens == result.total_tokens
        assert result.input_tokens == 0

    def test_count_tokens_custom_model(self):
        result = count_tokens("hello world", model="cl100k_base", is_output=False)
        assert result.model == "cl100k_base"


class TestTokenCountDataclass:
    def test_fields(self):
        tc = TokenCount(input_tokens=5, output_tokens=3, total_tokens=8, source="local_tiktoken_estimate", model="cl100k_base", estimated=True)
        assert tc.input_tokens == 5
        assert tc.output_tokens == 3
        assert tc.total_tokens == 8
        assert tc.source == "local_tiktoken_estimate"
        assert tc.model == "cl100k_base"
        assert tc.estimated is True
