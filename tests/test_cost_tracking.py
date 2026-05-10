"""Production cost tracking tests — token breakdown, cache hit ratio, retry cost."""
import pytest
from evidence_extraction_pipeline.metrics import (
    CostLedger,
    ExtractionCostRecord,
    MODEL_PRICING,
    compute_cost_usd,
)


def test_compute_cost_usd_no_cache():
    cost = compute_cost_usd(
        "gpt-4.1-mini",
        tokens_input=1000,
        tokens_output=200,
        tokens_cached_input=0,
    )
    pricing = MODEL_PRICING["gpt-4.1-mini"]
    expected = (1000 * pricing["input"] + 200 * pricing["output"]) / 1_000_000
    assert abs(cost - expected) < 1e-9


def test_compute_cost_usd_with_cache_discount():
    cost_with_cache = compute_cost_usd(
        "gpt-4.1-mini",
        tokens_input=1000,
        tokens_output=200,
        tokens_cached_input=500,
    )
    cost_no_cache = compute_cost_usd(
        "gpt-4.1-mini",
        tokens_input=1000,
        tokens_output=200,
        tokens_cached_input=0,
    )
    assert cost_with_cache < cost_no_cache


def test_compute_cost_usd_retry_increases_cost():
    cost_no_retry = compute_cost_usd("gpt-4.1-mini", tokens_input=1000, tokens_output=100, retry_count=0)
    cost_with_retry = compute_cost_usd("gpt-4.1-mini", tokens_input=1000, tokens_output=100, retry_count=1)
    assert cost_with_retry > cost_no_retry


def test_record_cache_hit_ratio():
    record = ExtractionCostRecord(
        extraction_run_id="run-1",
        model="gpt-4.1-mini",
        tokens_input=1000,
        tokens_output=100,
        tokens_cached_input=400,
        cost_usd=0.001,
    )
    assert record.cache_hit_ratio == pytest.approx(0.4)


def test_ledger_cost_summary_includes_cache_ratio():
    ledger = CostLedger()
    ledger.record(
        ExtractionCostRecord(
            extraction_run_id="run-1",
            model="gpt-4.1-mini",
            tokens_input=1000,
            tokens_output=100,
            tokens_cached_input=500,
            cost_usd=0.001,
        )
    )
    summary = ledger.cost_summary()
    assert "cache_hit_ratio" in summary
    assert summary["total_cached_tokens"] == 500
    assert summary["record_count"] == 1


