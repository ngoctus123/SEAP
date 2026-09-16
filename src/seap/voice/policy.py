"""SEAP Contextual Voice Decision (CVD) - Decision Policy Engine.

Evaluates competing acoustic and contextual hypotheses to render
an auditable decision: KEEP_BASELINE, SELECT_ALTERNATIVE, or NEEDS_REVIEW.
Enforces strict protected-category guardrails (negations, numbers).
"""

import re
from typing import List, Optional, Set
from seap.voice.contracts import (
    UncertaintySpan,
    Candidate,
    CandidateSource,
    Decision,
    DecisionStatus,
    TimingStatus
)

CONFIDENCE_DELTA_THRESHOLD = 0.15

PROTECTED_NEGATIONS: Set[str] = {
    "not", "no", "never", "neither", "nor", "none", "cannot", "can't", "don't", "won't",
    "không", "chẳng", "chưa", "đừng", "chớ", "không phải", "chưa từng"
}

NUMERIC_PATTERNS = [
    r"^\d+$",
    r"^(zero|one|two|three|four|five|six|seven|eight|nine|ten)$",
    r"^(không|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)$"
]


def is_protected_token(text: str) -> bool:
    """Check if token belongs to protected classes (negation, numbers)."""
    norm = text.strip().lower()
    if norm in PROTECTED_NEGATIONS:
        return True
    for pat in NUMERIC_PATTERNS:
        if re.match(pat, norm, re.IGNORECASE):
            return True
    return False


def is_possible_named_entity(text: str) -> bool:
    """Check if token looks like a capitalized proper noun or named entity."""
    clean = re.sub(r"[^\w]", "", text)
    return bool(clean and clean[0].isupper())


def evaluate_decision(
    span: UncertaintySpan,
    candidates: List[Candidate],
    has_precise_timing: bool = False
) -> Decision:
    """Evaluate candidate hypotheses and render a deterministic decision."""
    baseline_norm = span.baseline_text.strip().lower()

    # Rule 1: Protected Token Guard on baseline
    if is_protected_token(baseline_norm):
        return Decision(
            span_id=span.span_id,
            token_index=span.token_index,
            status=DecisionStatus.NEEDS_REVIEW,
            selected_text=span.baseline_text,
            confidence_delta=0.0,
            rationale=f"Protected token guard: '{span.baseline_text}' is a negation or number; auto-replacement blocked.",
            timing_status=TimingStatus.UNALTERED,
            protected_guard_triggered=True,
            candidates=candidates
        )

    # Rule 1b: Protected entity guard (capitalized tokens/named entities like 'Mine')
    if is_possible_named_entity(span.baseline_text):
        return Decision(
            span_id=span.span_id,
            token_index=span.token_index,
            status=DecisionStatus.NEEDS_REVIEW,
            selected_text=span.baseline_text,
            confidence_delta=0.0,
            rationale=f"Protected entity guard: '{span.baseline_text}' is capitalized / possible named entity; auto-replacement blocked.",
            timing_status=TimingStatus.UNALTERED,
            protected_guard_triggered=True,
            candidates=candidates
        )

    # Filter out baseline itself from challenger candidates
    distinct_challengers = [
        c for c in candidates
        if c.candidate_text.strip().lower() != baseline_norm
    ]

    if not distinct_challengers:
        return Decision(
            span_id=span.span_id,
            token_index=span.token_index,
            status=DecisionStatus.KEEP_BASELINE,
            selected_text=span.baseline_text,
            confidence_delta=0.0,
            rationale="No distinct challenger candidates found; baseline retained.",
            timing_status=TimingStatus.UNALTERED,
            protected_guard_triggered=False,
            candidates=candidates
        )

    # Pick top challenger: must be in confusion set
    confusion_lower = [s.strip().lower() for s in span.confusion_set]
    valid_challengers = [
        c for c in distinct_challengers
        if c.candidate_text.strip().lower() in confusion_lower
    ]

    if not valid_challengers:
        return Decision(
            span_id=span.span_id,
            token_index=span.token_index,
            status=DecisionStatus.KEEP_BASELINE,
            selected_text=span.baseline_text,
            confidence_delta=0.0,
            rationale="No challenger candidates match registered confusion set; baseline retained.",
            timing_status=TimingStatus.UNALTERED,
            protected_guard_triggered=False,
            candidates=candidates
        )

    top_challenger = max(
        valid_challengers,
        key=lambda c: (c.confidence or 0.5) + (c.context_alignment_score or 0.0)
    )
    challenger_norm = top_challenger.candidate_text.strip().lower()

    # Rule 2: Protected guard on challenger
    if is_protected_token(challenger_norm):
        return Decision(
            span_id=span.span_id,
            token_index=span.token_index,
            status=DecisionStatus.NEEDS_REVIEW,
            selected_text=span.baseline_text,
            confidence_delta=0.0,
            rationale=f"Protected guard: Candidate '{top_challenger.candidate_text}' introduces protected negation/number; auto-replacement blocked.",
            timing_status=TimingStatus.UNALTERED,
            protected_guard_triggered=True,
            candidates=candidates
        )

    # Compute delta if both confidences are available
    if top_challenger.confidence is not None and span.confidence is not None:
        confidence_delta = top_challenger.confidence - span.confidence
    else:
        confidence_delta = None

    # Timing status
    timing_stat = TimingStatus.PRECISE_ALIGNED if has_precise_timing else TimingStatus.NEEDS_MANUAL_ALIGNMENT

    # Rule 3: Missing acoustic evidence - strictly abstain (P1-01)
    if confidence_delta is None:
        return Decision(
            span_id=span.span_id,
            token_index=span.token_index,
            status=DecisionStatus.NEEDS_REVIEW,
            selected_text=span.baseline_text,
            confidence_delta=None,
            rationale=f"Insufficient acoustic evidence: confidence delta is unavailable for candidate '{top_challenger.candidate_text}'.",
            timing_status=TimingStatus.UNALTERED,
            protected_guard_triggered=False,
            candidates=candidates
        )

    # If delta is negative and significant, keep baseline
    if confidence_delta < -0.10:
        return Decision(
            span_id=span.span_id,
            token_index=span.token_index,
            status=DecisionStatus.KEEP_BASELINE,
            selected_text=span.baseline_text,
            confidence_delta=round(confidence_delta, 3),
            rationale=f"Baseline '{span.baseline_text}' maintained; challenger confidence is inferior.",
            timing_status=TimingStatus.UNALTERED,
            protected_guard_triggered=False,
            candidates=candidates
        )

    # If confidence delta >= threshold (0.15)
    if confidence_delta >= CONFIDENCE_DELTA_THRESHOLD:
        delta_val = round(confidence_delta, 3)
        if not has_precise_timing:
            return Decision(
                span_id=span.span_id,
                token_index=span.token_index,
                status=DecisionStatus.NEEDS_REVIEW,
                selected_text=span.baseline_text,
                confidence_delta=delta_val,
                rationale=f"Challenger '{top_challenger.candidate_text}' has superior confidence delta ({delta_val}) but lacks word-level timing alignment; auto-edit blocked.",
                timing_status=TimingStatus.NEEDS_MANUAL_ALIGNMENT,
                protected_guard_triggered=False,
                candidates=candidates
            )
        return Decision(
            span_id=span.span_id,
            token_index=span.token_index,
            status=DecisionStatus.SELECT_ALTERNATIVE,
            selected_text=top_challenger.candidate_text,
            confidence_delta=delta_val,
            rationale=f"Challenger '{top_challenger.candidate_text}' superior (delta={delta_val}).",
            timing_status=timing_stat,
            protected_guard_triggered=False,
            candidates=candidates
        )

    # Rule 4: Borderline delta (0 < delta < 0.15) -> NEEDS_REVIEW
    if confidence_delta > 0:
        return Decision(
            span_id=span.span_id,
            token_index=span.token_index,
            status=DecisionStatus.NEEDS_REVIEW,
            selected_text=span.baseline_text,
            confidence_delta=round(confidence_delta, 3),
            rationale=f"Challenger '{top_challenger.candidate_text}' has positive delta ({confidence_delta:.3f}) but does not clear threshold {CONFIDENCE_DELTA_THRESHOLD}.",
            timing_status=TimingStatus.UNALTERED,
            protected_guard_triggered=False,
            candidates=candidates
        )

    # Default fallback: KEEP_BASELINE
    delta_val = round(confidence_delta, 3)
    return Decision(
        span_id=span.span_id,
        token_index=span.token_index,
        status=DecisionStatus.KEEP_BASELINE,
        selected_text=span.baseline_text,
        confidence_delta=delta_val,
        rationale=f"Baseline '{span.baseline_text}' maintained; challenger failed threshold.",
        timing_status=TimingStatus.UNALTERED,
        protected_guard_triggered=False,
        candidates=candidates
    )