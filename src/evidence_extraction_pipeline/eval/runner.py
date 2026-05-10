from dataclasses import dataclass
from typing import Literal

from evidence_extraction_pipeline.eval.matchers import (
    exact_match,
    invoice_id_match,
    money_match,
)


MatcherName = Literal["exact", "invoice_id", "money"]


@dataclass(frozen=True)
class GoldField:
    field_path: str
    value: str
    matcher: MatcherName = "exact"


@dataclass(frozen=True)
class PredictedField:
    field_path: str
    value: str


@dataclass(frozen=True)
class EvalCase:
    document_version_id: str
    gold_fields: list[GoldField]
    predicted_fields: list[PredictedField]


@dataclass(frozen=True)
class FieldEvalResult:
    field_path: str
    true_positive: int
    false_positive: int
    false_negative: int
    normalized_match: bool


@dataclass(frozen=True)
class EvalCaseResult:
    document_version_id: str
    field_results: list[FieldEvalResult]


def evaluate_case(case: EvalCase) -> EvalCaseResult:
    gold_by_path = {field.field_path: field for field in case.gold_fields}
    predicted_by_path = {field.field_path: field for field in case.predicted_fields}
    field_paths = sorted(set(gold_by_path) | set(predicted_by_path))

    return EvalCaseResult(
        document_version_id=case.document_version_id,
        field_results=[
            _evaluate_field(
                field_path=field_path,
                gold=gold_by_path.get(field_path),
                predicted=predicted_by_path.get(field_path),
            )
            for field_path in field_paths
        ],
    )


def _evaluate_field(
    *,
    field_path: str,
    gold: GoldField | None,
    predicted: PredictedField | None,
) -> FieldEvalResult:
    if gold is None and predicted is not None:
        return FieldEvalResult(
            field_path=field_path,
            true_positive=0,
            false_positive=1,
            false_negative=0,
            normalized_match=False,
        )
    if gold is not None and predicted is None:
        return FieldEvalResult(
            field_path=field_path,
            true_positive=0,
            false_positive=0,
            false_negative=1,
            normalized_match=False,
        )
    if gold is None or predicted is None:
        raise ValueError("unreachable eval state")

    matched = _match(gold.matcher, predicted.value, gold.value)
    return FieldEvalResult(
        field_path=field_path,
        true_positive=1 if matched else 0,
        false_positive=0 if matched else 1,
        false_negative=0 if matched else 1,
        normalized_match=matched,
    )


def _match(matcher: MatcherName, predicted: str, gold: str) -> bool:
    if matcher == "money":
        return money_match(predicted, gold)
    if matcher == "invoice_id":
        return invoice_id_match(predicted, gold)
    return exact_match(predicted, gold)
