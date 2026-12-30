import pytest

from octoprint_ai.usage import GenerationUsage


def test_usage_adds_retries_with_cached_input_and_long_context():
    usage = GenerationUsage()
    usage.record("gpt-6.3-astra-2026-12-01", {
        "input_tokens": 1_000, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 200}
    })
    usage.record("gpt-6.3-astra", {"input_tokens": 300_000, "output_tokens": 200})
    result = usage.summary()
    assert result["responses"] == 2
    assert result["input_tokens"] == 301_000
    assert result["output_tokens"] == 300
    assert result["estimated_usd"] == pytest.approx(4.82248)


def test_unknown_model_and_missing_usage_never_understate_the_estimate():
    usage = GenerationUsage()
    usage.record("custom-model", {"input_tokens": 4, "output_tokens": 5})
    assert usage.summary() == {
        "input_tokens": 4, "output_tokens": 5, "responses": 1, "complete": True, "estimated_usd": None
    }
    usage.record("gpt-6.3-astra", None)
    assert not usage.summary()["complete"]
    assert usage.summary()["estimated_usd"] is None


def test_cache_writes_cost_more_than_plain_input():
    usage = GenerationUsage()
    usage.record("gpt-6.3-astra", {
        "input_tokens": 12_000, "output_tokens": 0,
        "input_tokens_details": {"cached_tokens": 4_000, "cache_write_tokens": 7_000},
    })
    assert usage.summary()["estimated_usd"] == pytest.approx(0.0796)
