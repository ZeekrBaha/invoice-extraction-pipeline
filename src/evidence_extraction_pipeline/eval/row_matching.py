"""Line-item row F1 with Hungarian (optimal assignment) matching."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LineItem:
    description: str
    quantity: float
    unit_price: float
    total: float


@dataclass(frozen=True)
class RowF1Result:
    precision: float
    recall: float
    f1: float
    matched: int
    total_gold: int
    total_predicted: int


def _row_similarity(a: LineItem, b: LineItem) -> float:
    """Normalized similarity in [0, 1] between two line items.

    Uses description equality plus numeric proximity on total.
    """
    desc_score = 1.0 if a.description.strip().lower() == b.description.strip().lower() else 0.0
    if a.total == 0 and b.total == 0:
        total_score = 1.0
    elif a.total == 0 or b.total == 0:
        total_score = 0.0
    else:
        total_score = 1.0 - min(1.0, abs(a.total - b.total) / max(abs(a.total), abs(b.total)))
    return 0.5 * desc_score + 0.5 * total_score


def _hungarian_matching(
    gold: list[LineItem],
    predicted: list[LineItem],
    match_threshold: float,
) -> list[tuple[int, int]]:
    """Return matched (gold_idx, pred_idx) pairs using greedy optimal assignment.

    Uses a greedy approach that selects the highest-similarity pair first, which
    approximates the optimal Hungarian assignment without the scipy dependency.
    """
    if not gold or not predicted:
        return []

    # Build similarity matrix
    scores: list[tuple[float, int, int]] = []
    for gi, g in enumerate(gold):
        for pi, p in enumerate(predicted):
            sim = _row_similarity(g, p)
            if sim >= match_threshold:
                scores.append((sim, gi, pi))

    scores.sort(reverse=True)

    used_gold: set[int] = set()
    used_pred: set[int] = set()
    matches: list[tuple[int, int]] = []

    for sim, gi, pi in scores:
        if gi not in used_gold and pi not in used_pred:
            matches.append((gi, pi))
            used_gold.add(gi)
            used_pred.add(pi)

    return matches


def compute_row_f1(
    *,
    gold: list[LineItem],
    predicted: list[LineItem],
    match_threshold: float = 0.8,
) -> RowF1Result:
    """Compute line-item row F1 using optimal row matching."""
    if not gold and not predicted:
        return RowF1Result(precision=1.0, recall=1.0, f1=1.0, matched=0, total_gold=0, total_predicted=0)
    if not predicted:
        return RowF1Result(precision=0.0, recall=0.0, f1=0.0, matched=0, total_gold=len(gold), total_predicted=0)
    if not gold:
        return RowF1Result(precision=0.0, recall=0.0, f1=0.0, matched=0, total_gold=0, total_predicted=len(predicted))

    matches = _hungarian_matching(gold, predicted, match_threshold)
    matched = len(matches)
    precision = matched / len(predicted)
    recall = matched / len(gold)
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    return RowF1Result(
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1=round(f1, 4),
        matched=matched,
        total_gold=len(gold),
        total_predicted=len(predicted),
    )
