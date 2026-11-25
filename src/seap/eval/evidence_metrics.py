"""One-to-one non-overlapping evidence matching & Precision/Recall/F1 metrics (QT-10.2)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Sequence

from seap.eval.schemas import ALLOWED_RULE_CODES, GoldEvidenceSpan


@dataclass(frozen=True)
class PredictedEvidenceItem:
    evidence_type: str
    criterion_key: str
    rule_code: str
    start_ms: int | None = None
    end_ms: int | None = None
    coverage_scope: str | None = None
    evidence_id: str = ""


@dataclass(frozen=True)
class PrecisionRecallF1:
    tp: int
    fp: int
    fn: int
    precision: float
    recall: float
    f1: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _prf(tp: int, fp: int, fn: int) -> PrecisionRecallF1:
    precision = tp / (tp + fp) if (tp + fp) > 0 else (1.0 if fn == 0 else 0.0)
    recall = tp / (tp + fn) if (tp + fn) > 0 else (1.0 if fp == 0 else 0.0)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return PrecisionRecallF1(
        tp=tp,
        fp=fp,
        fn=fn,
        precision=round(precision, 6),
        recall=round(recall, 6),
        f1=round(f1, 6),
    )


def temporal_iou(a_start: int, a_end: int, b_start: int, b_end: int) -> float:
    inter = max(0, min(a_end, b_end) - max(a_start, b_start))
    if inter <= 0:
        return 0.0
    union = max(a_end, b_end) - min(a_start, b_start)
    return inter / union if union > 0 else 0.0


def normalize_candidate_evidences(candidates: Sequence[Any]) -> tuple[PredictedEvidenceItem, ...]:
    items: list[PredictedEvidenceItem] = []
    for item in candidates:
        if isinstance(item, PredictedEvidenceItem):
            items.append(item)
            continue
        etype = getattr(item.evidence_type, "value", item.evidence_type)
        items.append(
            PredictedEvidenceItem(
                evidence_type=str(etype),
                criterion_key=str(item.criterion_key),
                rule_code=str(item.rule_code),
                start_ms=item.start_ms,
                end_ms=item.end_ms,
                coverage_scope=item.coverage_scope,
                evidence_id=str(getattr(item, "evidence_id", "")),
            )
        )
    return tuple(items)


def _pair_score(
    pred: PredictedEvidenceItem,
    gold: GoldEvidenceSpan,
    *,
    iou_threshold: float,
    collar_ms: int,
) -> float | None:
    if (
        pred.criterion_key != gold.criterion_key
        or pred.rule_code != gold.rule_code
        or pred.evidence_type != gold.evidence_type
    ):
        return None

    if gold.evidence_type == "ABSENCE_OBSERVED":
        p_scope = (pred.coverage_scope or "").strip().casefold()
        g_scope = (gold.coverage_scope or "").strip().casefold()
        return 1.0 if p_scope and p_scope == g_scope else None

    if pred.start_ms is None or pred.end_ms is None or gold.start_ms is None or gold.end_ms is None:
        return None
    iou = temporal_iou(pred.start_ms, pred.end_ms, gold.start_ms, gold.end_ms)
    if iou >= iou_threshold:
        return 1.0 + iou
    d_start = abs(pred.start_ms - gold.start_ms)
    d_end = abs(pred.end_ms - gold.end_ms)
    if d_start <= collar_ms and d_end <= collar_ms:
        return 0.5 + max(0.0, 1.0 - (d_start + d_end) / max(1, 2 * collar_ms))
    return None


def match_evidences_one_to_one(
    predicted: Sequence[Any],
    gold: Sequence[GoldEvidenceSpan],
    *,
    iou_threshold: float = 0.5,
    collar_ms: int = 500,
) -> dict[str, Any]:
    """Perform strict 1-to-1 non-overlapping bipartite matching between predicted & gold evidences."""
    pred_items = normalize_candidate_evidences(predicted)
    candidate_edges: list[tuple[float, int, int]] = []
    for p_idx, pred in enumerate(pred_items):
        for g_idx, g_item in enumerate(gold):
            score = _pair_score(
                pred,
                g_item,
                iou_threshold=iou_threshold,
                collar_ms=collar_ms,
            )
            if score is not None:
                candidate_edges.append((score, p_idx, g_idx))

    candidate_edges.sort(key=lambda edge: (-edge[0], edge[1], edge[2]))
    used_pred: set[int] = set()
    used_gold: set[int] = set()
    matched_pairs: list[tuple[int, int, float]] = []

    for score, p_idx, g_idx in candidate_edges:
        if p_idx in used_pred or g_idx in used_gold:
            continue
        used_pred.add(p_idx)
        used_gold.add(g_idx)
        matched_pairs.append((p_idx, g_idx, round(score, 6)))

    tp = len(matched_pairs)
    fp = len(pred_items) - tp
    fn = len(gold) - tp
    overall = _prf(tp, fp, fn)

    by_rule: dict[str, dict[str, Any]] = {}
    for rule_code in sorted(ALLOWED_RULE_CODES):
        r_tp = sum(1 for p_i, _, _ in matched_pairs if pred_items[p_i].rule_code == rule_code)
        r_fp = sum(
            1 for idx, item in enumerate(pred_items)
            if idx not in used_pred and item.rule_code == rule_code
        )
        r_fn = sum(
            1 for idx, item in enumerate(gold)
            if idx not in used_gold and item.rule_code == rule_code
        )
        if r_tp or r_fp or r_fn:
            by_rule[rule_code] = _prf(r_tp, r_fp, r_fn).to_dict()

    by_criterion: dict[str, dict[str, Any]] = {}
    for crit in ("CRIT-01", "CRIT-02"):
        c_tp = sum(1 for p_i, _, _ in matched_pairs if pred_items[p_i].criterion_key == crit)
        c_fp = sum(
            1 for idx, item in enumerate(pred_items)
            if idx not in used_pred and item.criterion_key == crit
        )
        c_fn = sum(
            1 for idx, item in enumerate(gold)
            if idx not in used_gold and item.criterion_key == crit
        )
        by_criterion[crit] = _prf(c_tp, c_fp, c_fn).to_dict()

    return {
        "overall": overall.to_dict(),
        "by_rule": by_rule,
        "by_criterion": by_criterion,
        "matched_count": tp,
    }


def aggregate_evidence_matches(sample_results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate micro & macro Precision/Recall/F1 across a corpus."""
    tp = sum(r["overall"]["tp"] for r in sample_results)
    fp = sum(r["overall"]["fp"] for r in sample_results)
    fn = sum(r["overall"]["fn"] for r in sample_results)
    micro = _prf(tp, fp, fn).to_dict()
    macro_f1 = (
        round(sum(r["overall"]["f1"] for r in sample_results) / len(sample_results), 6)
        if sample_results
        else 0.0
    )

    by_rule: dict[str, dict[str, Any]] = {}
    for rule_code in sorted(ALLOWED_RULE_CODES):
        r_tp = sum(r["by_rule"].get(rule_code, {}).get("tp", 0) for r in sample_results)
        r_fp = sum(r["by_rule"].get(rule_code, {}).get("fp", 0) for r in sample_results)
        r_fn = sum(r["by_rule"].get(rule_code, {}).get("fn", 0) for r in sample_results)
        if r_tp or r_fp or r_fn:
            by_rule[rule_code] = _prf(r_tp, r_fp, r_fn).to_dict()

    by_criterion: dict[str, dict[str, Any]] = {}
    for crit in ("CRIT-01", "CRIT-02"):
        c_tp = sum(r["by_criterion"][crit]["tp"] for r in sample_results)
        c_fp = sum(r["by_criterion"][crit]["fp"] for r in sample_results)
        c_fn = sum(r["by_criterion"][crit]["fn"] for r in sample_results)
        by_criterion[crit] = _prf(c_tp, c_fp, c_fn).to_dict()

    return {
        "micro": micro,
        "macro_f1": macro_f1,
        "by_rule": by_rule,
        "by_criterion": by_criterion,
    }
