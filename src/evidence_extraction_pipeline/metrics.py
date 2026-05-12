from dataclasses import dataclass, field


# Model pricing per 1M tokens (input / output / cached-input).
# Kept separate so eval reports can recompute costs when prices change.
MODEL_PRICING: dict[str, dict[str, float]] = {
    "gpt-4.1-mini": {"input": 0.40, "output": 1.60, "cached_input": 0.10},
    "gpt-4.1": {"input": 2.00, "output": 8.00, "cached_input": 0.50},
    "gpt-4o": {"input": 2.50, "output": 10.00, "cached_input": 1.25},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60, "cached_input": 0.075},
    # stub extractor has zero cost
    "openai-compatible-stub-invoice-extractor": {"input": 0.0, "output": 0.0, "cached_input": 0.0},
}


def compute_cost_usd(
    model: str,
    *,
    tokens_input: int,
    tokens_output: int,
    tokens_cached_input: int = 0,
    retry_count: int = 0,
) -> float:
    pricing = MODEL_PRICING.get(model, {"input": 0.0, "output": 0.0, "cached_input": 0.0})
    billed_input = max(0, tokens_input - tokens_cached_input)
    base_cost = (
        billed_input * pricing["input"]
        + tokens_cached_input * pricing["cached_input"]
        + tokens_output * pricing["output"]
    ) / 1_000_000.0
    # Each retry doubles the input cost for that attempt
    retry_cost = base_cost * retry_count * 0.5
    return round(base_cost + retry_cost, 8)


@dataclass(frozen=True)
class ExtractionCostRecord:
    extraction_run_id: str
    model: str
    tokens_input: int
    tokens_output: int
    tokens_cached_input: int = 0
    retry_count: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    tenant_id: str | None = None

    @property
    def cache_hit_ratio(self) -> float:
        if self.tokens_input == 0:
            return 0.0
        return self.tokens_cached_input / self.tokens_input

    @property
    def retry_cost_usd(self) -> float:
        pricing = MODEL_PRICING.get(self.model, {"input": 0.0, "output": 0.0, "cached_input": 0.0})
        base_input_cost = self.tokens_input * pricing["input"] / 1_000_000.0
        return round(base_input_cost * self.retry_count * 0.5, 8)


@dataclass
class CostLedger:
    records: list[ExtractionCostRecord] = field(default_factory=list)

    def record(self, record: ExtractionCostRecord) -> None:
        self.records.append(record)

    def total_cost_usd(self) -> float:
        return sum(record.cost_usd for record in self.records)

    def total_tokens_input(self) -> int:
        return sum(r.tokens_input for r in self.records)

    def total_tokens_output(self) -> int:
        return sum(r.tokens_output for r in self.records)

    def total_cached_tokens(self) -> int:
        return sum(r.tokens_cached_input for r in self.records)

    def overall_cache_hit_ratio(self) -> float:
        total_in = self.total_tokens_input()
        if total_in == 0:
            return 0.0
        return self.total_cached_tokens() / total_in

    def cost_summary(self) -> dict:
        return self.summary_for(self.records)

    @staticmethod
    def summary_for(records: list[ExtractionCostRecord]) -> dict:
        return {
            "total_cost_usd": sum(record.cost_usd for record in records),
            "total_tokens_input": sum(record.tokens_input for record in records),
            "total_tokens_output": sum(record.tokens_output for record in records),
            "total_cached_tokens": sum(record.tokens_cached_input for record in records),
            "cache_hit_ratio": (
                sum(record.tokens_cached_input for record in records)
                / sum(record.tokens_input for record in records)
                if sum(record.tokens_input for record in records)
                else 0.0
            ),
            "total_retries": sum(record.retry_count for record in records),
            "record_count": len(records),
        }
