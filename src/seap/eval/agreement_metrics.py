"""Cohen's Kappa, Weighted Kappa, Abstention Rate & Override Rate metrics (QT-10.2)."""
from __future__ import annotations

from typing import Any, Optional, Sequence
import numpy as np

LEVEL_TO_ORDINAL: dict[str, int] = {
    "NEEDS_IMPROVEMENT": 0,
    "SATISFACTORY": 1,
    "GOOD": 2,
    "EXCELLENT": 3,
}


def level_to_rank(level_name: str) -> int:
    key = str(getattr(level_name, "value", level_name)).upper()
    if key not in LEVEL_TO_ORDINAL:
        raise ValueError(f"Unsupported rubric level: {level_name!r}")
    return LEVEL_TO_ORDINAL[key]


def cohens_kappa(
    y_a: Sequence[int],
    y_b: Sequence[int],
    *,
    num_classes: int = 4,
    weights: Optional[str] = None,
) -> float:
    """Compute exact unweighted, linear-weighted, or quadratic-weighted Cohen's Kappa."""
    if len(y_a) != len(y_b) or not y_a:
        raise ValueError("y_a and y_b must be non-empty sequences of equal length")
    if weights not in (None, "linear", "quadratic"):
        raise ValueError("weights must be None, 'linear', or 'quadratic'")

    n = len(y_a)
    confusion = np.zeros((num_classes, num_classes), dtype=np.float64)
    for a_val, b_val in zip(y_a, y_b):
        if not (0 <= a_val < num_classes and 0 <= b_val < num_classes):
            raise ValueError(f"Class label out of range [0, {num_classes - 1}]: ({a_val}, {b_val})")
        confusion[a_val, b_val] += 1.0

    row_marginals = confusion.sum(axis=1)
    col_marginals = confusion.sum(axis=0)
    expected = np.outer(row_marginals, col_marginals) / float(n)

    if weights is None:
        p_o = np.trace(confusion) / float(n)
        p_e = np.trace(expected) / float(n)
        if abs(1.0 - p_e) < 1e-12:
            return 1.0 if abs(1.0 - p_o) < 1e-12 else 0.0
        return round(float((p_o - p_e) / (1.0 - p_e)), 6)

    idx = np.arange(num_classes, dtype=np.float64)
    diff = np.abs(idx[:, None] - idx[None, :])
    denom = float(max(num_classes - 1, 1))
    if weights == "linear":
        w_mat = diff / denom
    else:
        w_mat = (diff / denom) ** 2

    obs_weighted = float(np.sum(w_mat * confusion)) / float(n)
    exp_weighted = float(np.sum(w_mat * expected)) / float(n)
    if exp_weighted < 1e-12:
        return 1.0 if obs_weighted < 1e-12 else 0.0
    return round(1.0 - (obs_weighted / exp_weighted), 6)


def compute_review_governance_metrics(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Compute Abstention Rate, Accept Rate, Override Rate, and Kappa vs Instructor."""
    by_criterion: dict[str, dict[str, Any]] = {}
    for crit in ("CRIT-01", "CRIT-02", "OVERALL"):
        subset = records if crit == "OVERALL" else [r for r in records if r.get("criterion_key") == crit]
        total = len(subset)
        abstained = sum(1 for r in subset if str(r.get("proposal_status", "")).upper() == "ABSTAINED")
        non_abstained = [r for r in subset if str(r.get("proposal_status", "")).upper() != "ABSTAINED"]

        reviewed = [r for r in subset if r.get("decision_action")]
        accepted = sum(1 for r in reviewed if str(r["decision_action"]).upper() == "ACCEPT")
        overridden = sum(1 for r in reviewed if str(r["decision_action"]).upper() == "OVERRIDE")
        rejected = sum(1 for r in reviewed if str(r["decision_action"]).upper() == "REJECT")

        paired = [
            (level_to_rank(r["proposed_level"]), level_to_rank(r["instructor_level"]))
            for r in non_abstained
            if r.get("proposed_level") and r.get("instructor_level")
        ]
        if paired:
            y_prop, y_inst = zip(*paired)
            kappa = cohens_kappa(y_prop, y_inst, weights=None)
            kappa_lin = cohens_kappa(y_prop, y_inst, weights="linear")
            kappa_quad = cohens_kappa(y_prop, y_inst, weights="quadratic")
            exact_acc = round(sum(1 for a, b in paired if a == b) / len(paired), 6)
        else:
            kappa = kappa_lin = kappa_quad = exact_acc = None

        rev_total = len(reviewed)
        by_criterion[crit] = {
            "total_proposals": total,
            "abstained_count": abstained,
            "abstention_rate": round(abstained / total, 6) if total > 0 else None,
            "reviewed_count": rev_total,
            "accept_rate": round(accepted / rev_total, 6) if rev_total > 0 else None,
            "override_rate": round((overridden + rejected) / rev_total, 6) if rev_total > 0 else None,
            "exact_level_agreement": exact_acc,
            "cohens_kappa": kappa,
            "linear_weighted_kappa": kappa_lin,
            "quadratic_weighted_kappa": kappa_quad,
        }
    return by_criterion
