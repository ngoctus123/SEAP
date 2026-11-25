"""Deterministic linguistic feature extraction for QT-07.2.

This module emits evidence candidates and descriptive metrics only. It never
assigns rubric scores and consumes word timestamps exactly as supplied.
"""
from __future__ import annotations

import math
import unicodedata
from typing import Iterable, Sequence

from seap.domain.evidence import EvidenceType
from seap.voice.contracts import CVDWordSpan
from seap.features.contracts import (
    DEFAULT_FEATURE_RULE_VERSION,
    LinguisticFeaturesResult,
    CandidateEvidence,
    make_candidate_evidence_id,
)

DEFAULT_FILLERS = ("ừm", "à", "ờ", "kiểu như", "thì là", "nói chung là")
DEFAULT_OPENING_MARKERS = ("xin chào", "hôm nay", "nhóm em", "em xin trình bày", "chủ đề")
DEFAULT_TRANSITION_MARKERS = (
    "thứ nhất", "thứ hai", "tiếp theo", "ngoài ra", "tuy nhiên",
    "chuyển sang", "phần tiếp theo",
)
DEFAULT_CONCLUSION_MARKERS = (
    "tóm lại", "kết luận", "để kết thúc", "qua phần trình bày",
    "cảm ơn thầy cô", "cảm ơn các bạn",
)
DEFAULT_PROTECTED_REDUPLICATIONS = (
    "từ từ", "nhanh nhanh", "chậm chậm", "rõ ràng", "à ơi", "nhè nhẹ", "vừa vừa",
)


def _validate_input(words: Iterable[CVDWordSpan], duration_ms: int) -> list[CVDWordSpan]:
    if isinstance(duration_ms, bool) or not isinstance(duration_ms, int) or duration_ms <= 0:
        raise ValueError("duration_ms must be a positive integer")
    result = list(words)
    for index, item in enumerate(result):
        if not isinstance(item, CVDWordSpan):
            raise ValueError(f"words[{index}] must be CVDWordSpan")
        if not math.isfinite(item.start_sec) or not math.isfinite(item.end_sec):
            raise ValueError(f"words[{index}] has non-finite bounds")
        if item.start_sec < 0 or item.end_sec < item.start_sec:
            raise ValueError(f"words[{index}] has negative or inverted bounds")
        if item.end_sec * 1000 > duration_ms + 1:
            raise ValueError(f"words[{index}] exceeds duration_ms")
    return result


def _normalize_token(token: str, case_insensitive: bool = True) -> str:
    value = unicodedata.normalize("NFC", token).strip()
    value = value.strip("".join(chr(i) for i in range(0x21, 0x30)))
    value = value.strip("".join(chr(i) for i in range(0x3A, 0x41)))
    value = value.strip("".join(chr(i) for i in range(0x5B, 0x61)))
    value = value.strip("".join(chr(i) for i in range(0x7B, 0x7F)))
    return value.casefold() if case_insensitive else value


def _token_stream(words: Sequence[CVDWordSpan], case_insensitive: bool = True):
    tokens = []
    for word_index, item in enumerate(words):
        # A CVD span normally represents one token; splitting also supports
        # upstream spans containing a whitespace-delimited phrase.
        for raw in item.word.split():
            normalized = _normalize_token(raw, case_insensitive)
            if normalized:
                tokens.append((normalized, word_index, raw))
    return tokens


def _phrase_tokens(phrases: Iterable[str], case_insensitive: bool = True):
    result = []
    for order, phrase in enumerate(phrases):
        if not isinstance(phrase, str) or not phrase.strip():
            raise ValueError("marker/filler/keyword phrases must be non-empty strings")
        normalized = tuple(
            _normalize_token(part, case_insensitive) for part in phrase.split()
        )
        normalized = tuple(part for part in normalized if part)
        if normalized:
            result.append((normalized, phrase, order))
    return sorted(result, key=lambda item: (-len(item[0]), item[2]))


def _matches(tokens, phrases, *, start=0, end=None):
    """Greedy longest-match, left-to-right, non-overlapping phrase matches."""
    limit = len(tokens) if end is None else min(end, len(tokens))
    found = []
    cursor = start
    while cursor < limit:
        selected = None
        for phrase_tokens, label, order in phrases:
            stop = cursor + len(phrase_tokens)
            if stop <= limit and tuple(t[0] for t in tokens[cursor:stop]) == phrase_tokens:
                selected = (stop, phrase_tokens, label, order)
                break
        if selected is None:
            cursor += 1
            continue
        stop, phrase_tokens, label, _ = selected
        found.append((cursor, stop, label))
        cursor = stop
    return found


def _make_candidate(
    *, run_key: str, source_revision: int, rule_code: str, criterion_key: str,
    feature_type: str, words: Sequence[CVDWordSpan], first: int | None,
    last: int | None, snippet: str, feature_value: dict, rule_version: str,
    coverage_scope: str | None = None,
) -> CandidateEvidence:
    if first is None or last is None:
        start_ms = end_ms = None
        word_ids = ()
        evidence_type = EvidenceType.ABSENCE_OBSERVED
    else:
        selected = words[first:last]
        word_ids = tuple(f"w_{index}" for index in range(first, last))
        # Preserve word identity even for zero-duration aligned tokens. The
        # original timestamps are not repaired or interpolated.
        start_ms = int(round(min(item.start_sec for item in selected) * 1000))
        end_ms = int(round(max(item.end_sec for item in selected) * 1000))
        if end_ms <= start_ms:
            start_ms = end_ms = None
        evidence_type = EvidenceType.SPAN_DIRECT
    identity = (
        f"{run_key}:{source_revision}:{rule_code}:{feature_type}:"
        f"{start_ms}:{end_ms}:{','.join(word_ids)}:{coverage_scope}:{rule_version}"
    )
    return CandidateEvidence(
        evidence_id=make_candidate_evidence_id(identity),
        rule_code=rule_code,
        criterion_key=criterion_key,
        feature_type=feature_type,
        evidence_type=evidence_type,
        start_ms=start_ms,
        end_ms=end_ms,
        snippet=snippet,
        word_ids=word_ids,
        coverage_scope=coverage_scope,
        feature_value=feature_value,
        rule_version=rule_version,
        source_revision=source_revision,
        provenance={"run_key": run_key, "extractor": "linguistic_features"},
    )


def detect_contextual_fillers(
    words: Iterable[CVDWordSpan],
    duration_ms: int,
    *,
    fillers=DEFAULT_FILLERS,
    preserve_reduplication: bool = True,
    run_key: str = "default",
    source_revision: int = 1,
    rule_version: str = DEFAULT_FEATURE_RULE_VERSION,
):
    word_list = _validate_input(words, duration_ms)
    tokens = _token_stream(word_list)
    phrases = _phrase_tokens(fillers)
    protected = {
        tuple(_normalize_token(part) for part in phrase.split())
        for phrase in DEFAULT_PROTECTED_REDUPLICATIONS
    } if preserve_reduplication else set()
    matches = []
    cursor = 0
    while cursor < len(tokens):
        protected_len = 0
        for prot in protected:
            if cursor + len(prot) <= len(tokens) and tuple(t[0] for t in tokens[cursor:cursor + len(prot)]) == prot:
                protected_len = max(protected_len, len(prot))
        if protected_len:
            cursor += protected_len
            continue

        selected = None
        for phrase_tokens, label, order in phrases:
            stop = cursor + len(phrase_tokens)
            if stop <= len(tokens) and tuple(t[0] for t in tokens[cursor:stop]) == phrase_tokens:
                selected = (stop, phrase_tokens, label)
                break
        if selected is None:
            cursor += 1
            continue
        stop, phrase_tokens, label = selected
        if phrase_tokens == ("là",):
            cursor += 1
            continue
        matches.append((cursor, stop, label))
        cursor = stop

    candidates = []
    for first_token, last_token, label in matches:
        first_word = tokens[first_token][1]
        last_word = tokens[last_token - 1][1] + 1
        candidates.append(_make_candidate(
            run_key=run_key, source_revision=source_revision,
            rule_code="OBS-RULE-04", criterion_key="CRIT-01",
            feature_type="contextual_filler", words=word_list,
            first=first_word, last=last_word,
            snippet=" ".join(token[2] for token in tokens[first_token:last_token]),
            feature_value={"filler": label, "token_count": last_token - first_token},
            rule_version=rule_version,
        ))
    count = len(matches)
    return tuple(candidates), {
        "filler_count": count,
        "fillers_per_min": count / (duration_ms / 60000.0),
        "detected_fillers": [label for _, _, label in matches],
    }


def detect_structure_markers(
    words: Iterable[CVDWordSpan],
    duration_ms: int,
    *,
    opening_markers=DEFAULT_OPENING_MARKERS,
    transition_markers=DEFAULT_TRANSITION_MARKERS,
    conclusion_markers=DEFAULT_CONCLUSION_MARKERS,
    max_opening_ratio: float = 0.25,
    min_conclusion_ratio: float = 0.70,
    run_key: str = "default",
    source_revision: int = 1,
    rule_version: str = DEFAULT_FEATURE_RULE_VERSION,
):
    word_list = _validate_input(words, duration_ms)
    if not (0 <= max_opening_ratio <= 1 and 0 <= min_conclusion_ratio <= 1):
        raise ValueError("structure ratios must be between 0 and 1")
    tokens = _token_stream(word_list)
    opening_phrases = _phrase_tokens(opening_markers)
    transition_phrases = _phrase_tokens(transition_markers)
    conclusion_phrases = _phrase_tokens(conclusion_markers)

    opening_limit = duration_ms * max_opening_ratio
    opening_end = 0
    while opening_end < len(tokens):
        if word_list[tokens[opening_end][1]].start_sec * 1000 > opening_limit:
            break
        opening_end += 1
    closing_limit = duration_ms * min_conclusion_ratio
    closing_start = len(tokens)
    for i, token in enumerate(tokens):
        if word_list[token[1]].end_sec * 1000 >= closing_limit:
            closing_start = i
            break

    opening_matches = _matches(tokens, opening_phrases, end=opening_end)
    transition_matches = _matches(tokens, transition_phrases)
    conclusion_matches = _matches(tokens, conclusion_phrases, start=closing_start)

    candidates = []
    for first, last, label in opening_matches:
        candidates.append(_make_candidate(
            run_key=run_key, source_revision=source_revision,
            rule_code="OBS-RULE-05", criterion_key="CRIT-02",
            feature_type="structure_opening", words=word_list,
            first=tokens[first][1], last=tokens[last - 1][1] + 1,
            snippet=" ".join(t[2] for t in tokens[first:last]),
            feature_value={"marker": label}, rule_version=rule_version,
        ))
    if not opening_matches:
        candidates.append(_make_candidate(
            run_key=run_key, source_revision=source_revision,
            rule_code="OBS-RULE-05", criterion_key="CRIT-02",
            feature_type="structure_opening", words=word_list,
            first=None, last=None, snippet="", feature_value={"found": False},
            rule_version=rule_version, coverage_scope="opening_0_to_25pct",
        ))

    for first, last, label in transition_matches:
        candidates.append(_make_candidate(
            run_key=run_key, source_revision=source_revision,
            rule_code="OBS-RULE-06", criterion_key="CRIT-02",
            feature_type="structure_transition", words=word_list,
            first=tokens[first][1], last=tokens[last - 1][1] + 1,
            snippet=" ".join(t[2] for t in tokens[first:last]),
            feature_value={"marker": label}, rule_version=rule_version,
        ))

    for first, last, label in conclusion_matches:
        candidates.append(_make_candidate(
            run_key=run_key, source_revision=source_revision,
            rule_code="OBS-RULE-07", criterion_key="CRIT-02",
            feature_type="structure_conclusion", words=word_list,
            first=tokens[first][1], last=tokens[last - 1][1] + 1,
            snippet=" ".join(t[2] for t in tokens[first:last]),
            feature_value={"marker": label}, rule_version=rule_version,
        ))
    if not conclusion_matches:
        candidates.append(_make_candidate(
            run_key=run_key, source_revision=source_revision,
            rule_code="OBS-RULE-07", criterion_key="CRIT-02",
            feature_type="structure_conclusion", words=word_list,
            first=None, last=None, snippet="", feature_value={"found": False},
            rule_version=rule_version, coverage_scope="closing_70_to_100pct",
        ))

    return tuple(candidates), {
        "opening_found": bool(opening_matches),
        "opening_count": len(opening_matches),
        "transition_count": len(transition_matches),
        "transitions": [label for _, _, label in transition_matches],
        "conclusion_found": bool(conclusion_matches),
        "conclusion_count": len(conclusion_matches),
    }


def detect_it_keyword_coverage(
    words: Iterable[CVDWordSpan],
    expected_keywords: Iterable[str],
    duration_ms: int,
    *,
    case_insensitive: bool = True,
    run_key: str = "default",
    source_revision: int = 1,
    rule_version: str = DEFAULT_FEATURE_RULE_VERSION,
):
    word_list = _validate_input(words, duration_ms)
    keywords = list(expected_keywords)
    if not keywords:
        return (), {
            "keyword_configured": False,
            "keyword_coverage_ratio": None,
            "matched_keywords": [],
            "missing_keywords": [],
        }
    tokens = _token_stream(word_list, case_insensitive=case_insensitive)
    phrases = _phrase_tokens(keywords, case_insensitive=case_insensitive)
    matches = _matches(tokens, phrases)
    candidates = []
    matched_labels = []
    for first, last, label in matches:
        matched_labels.append(label)
        candidates.append(_make_candidate(
            run_key=run_key, source_revision=source_revision,
            rule_code="OBS-RULE-08", criterion_key="CRIT-02",
            feature_type="it_keyword_coverage", words=word_list,
            first=tokens[first][1], last=tokens[last - 1][1] + 1,
            snippet=" ".join(t[2] for t in tokens[first:last]),
            feature_value={"keyword": label}, rule_version=rule_version,
        ))
    # Coverage is keyword-level: preserve caller keyword order for deterministic reporting.
    configured = []
    for raw_kw in keywords:
        if raw_kw not in configured:
            configured.append(raw_kw)
    found = []
    missing = []
    for label in configured:
        phrase = tuple(_normalize_token(part, case_insensitive) for part in label.split())
        if any(tuple(t[0] for t in tokens[i:i + len(phrase)]) == phrase
               for i in range(max(0, len(tokens) - len(phrase) + 1))):
            found.append(label)
        else:
            missing.append(label)
    ratio = len(found) / len(configured) if configured else None
    return tuple(candidates), {
        "keyword_configured": True,
        "matched_keywords": found,
        "missing_keywords": missing,
        "keyword_coverage_ratio": ratio,
        "keyword_occurrence_count": len(matches),
    }


def extract_linguistic_features(
    words: Iterable[CVDWordSpan],
    duration_ms: int,
    expected_keywords=(),
    *,
    run_key: str = "default",
    source_revision: int = 1,
    rule_version: str = DEFAULT_FEATURE_RULE_VERSION,
    fillers=DEFAULT_FILLERS,
    preserve_reduplication: bool = True,
    opening_markers=DEFAULT_OPENING_MARKERS,
    transition_markers=DEFAULT_TRANSITION_MARKERS,
    conclusion_markers=DEFAULT_CONCLUSION_MARKERS,
    max_opening_ratio: float = 0.25,
    min_conclusion_ratio: float = 0.70,
    case_insensitive: bool = True,
) -> LinguisticFeaturesResult:
    word_list = _validate_input(words, duration_ms)
    filler_candidates, filler_summary = detect_contextual_fillers(
        word_list, duration_ms, fillers=fillers,
        preserve_reduplication=preserve_reduplication, run_key=run_key,
        source_revision=source_revision, rule_version=rule_version,
    )
    structure_candidates, structure_summary = detect_structure_markers(
        word_list, duration_ms, opening_markers=opening_markers,
        transition_markers=transition_markers, conclusion_markers=conclusion_markers,
        max_opening_ratio=max_opening_ratio,
        min_conclusion_ratio=min_conclusion_ratio, run_key=run_key,
        source_revision=source_revision, rule_version=rule_version,
    )
    keyword_candidates, keyword_summary = detect_it_keyword_coverage(
        word_list, expected_keywords, duration_ms,
        case_insensitive=case_insensitive, run_key=run_key,
        source_revision=source_revision, rule_version=rule_version,
    )
    candidates = filler_candidates + structure_candidates + keyword_candidates
    return LinguisticFeaturesResult(
        insufficient_data=not bool(word_list),
        candidates=candidates,
        features={
            **filler_summary,
            **structure_summary,
            **keyword_summary,
            "duration_ms": duration_ms,
            "word_span_count": len(word_list),
        },
    )


__all__ = [
    "DEFAULT_FILLERS", "DEFAULT_OPENING_MARKERS", "DEFAULT_TRANSITION_MARKERS",
    "DEFAULT_CONCLUSION_MARKERS", "DEFAULT_PROTECTED_REDUPLICATIONS",
    "detect_contextual_fillers", "detect_structure_markers",
    "detect_it_keyword_coverage", "extract_linguistic_features",
]
