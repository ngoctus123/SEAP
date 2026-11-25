"""Deterministic Vietnamese + IT Code-Switching ASR evaluation metrics (QT-10.2)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any, Sequence
import unicodedata

from seap.eval.schemas import DurationTier, SnrTier

# Strip surrounding punctuation while preserving hyphenated/versioned IT tokens (e.g., sha-256, v1.0, ci/cd).
_PUNCT_STRIP_RE = re.compile(r"^[\W_]+|[\W_]+$", re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+", re.UNICODE)


@dataclass(frozen=True)
class EditCounts:
    substitutions: int
    deletions: int
    insertions: int
    hits: int
    ref_len: int
    hyp_len: int
    error_rate: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TermErrorSummary:
    term_total_in_ref: int
    term_hits: int
    term_misses: int
    term_recall: Optional_float
    term_error_rate: Optional_float
    missed_terms: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["missed_terms"] = list(self.missed_terms)
        return data


Optional_float = float | None


def normalize_vi_text(text: str, *, lowercase: bool = True) -> str:
    """Normalize Vietnamese + technical code-switching text into canonical NFC tokens."""
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    normalized = unicodedata.normalize("NFC", text).strip()
    if lowercase:
        normalized = normalized.casefold()
    tokens: list[str] = []
    for raw in _WHITESPACE_RE.split(normalized):
        if not raw:
            continue
        cleaned = _PUNCT_STRIP_RE.sub("", raw)
        if cleaned:
            tokens.append(cleaned)
    return " ".join(tokens)


def compute_edit_distance_counts(
    ref_tokens: Sequence[str],
    hyp_tokens: Sequence[str],
) -> EditCounts:
    """Compute exact Wagner-Fischer edit distance with deterministic S/D/I backtrace."""
    n = len(ref_tokens)
    m = len(hyp_tokens)
    if n == 0 and m == 0:
        return EditCounts(0, 0, 0, 0, 0, 0, 0.0)

    dp = [[0] * (m + 1) for _ in range(n + 1)]
    op = [[0] * (m + 1) for _ in range(n + 1)]  # 0=match/sub, 1=del, 2=ins
    for i in range(1, n + 1):
        dp[i][0] = i
        op[i][0] = 1
    for j in range(1, m + 1):
        dp[0][j] = j
        op[0][j] = 2

    for i in range(1, n + 1):
        r_tok = ref_tokens[i - 1]
        dp_i = dp[i]
        dp_prev = dp[i - 1]
        op_i = op[i]
        for j in range(1, m + 1):
            cost_sub = dp_prev[j - 1] + (0 if r_tok == hyp_tokens[j - 1] else 1)
            cost_del = dp_prev[j] + 1
            cost_ins = dp_i[j - 1] + 1
            if cost_sub <= cost_del and cost_sub <= cost_ins:
                dp_i[j] = cost_sub
                op_i[j] = 0
            elif cost_del <= cost_ins:
                dp_i[j] = cost_del
                op_i[j] = 1
            else:
                dp_i[j] = cost_ins
                op_i[j] = 2

    subs = dels = ins = hits = 0
    i, j = n, m
    while i > 0 or j > 0:
        move = op[i][j]
        if move == 0 and i > 0 and j > 0:
            if ref_tokens[i - 1] == hyp_tokens[j - 1]:
                hits += 1
            else:
                subs += 1
            i -= 1
            j -= 1
        elif move == 1 and i > 0:
            dels += 1
            i -= 1
        else:
            ins += 1
            j -= 1

    denom = max(n, 1)
    rate = (subs + dels + ins) / denom if n > 0 else (1.0 if m > 0 else 0.0)
    return EditCounts(
        substitutions=subs,
        deletions=dels,
        insertions=ins,
        hits=hits,
        ref_len=n,
        hyp_len=m,
        error_rate=round(rate, 6),
    )


def compute_wer(reference: str, hypothesis: str) -> EditCounts:
    """Word Error Rate on NFC-normalized Vietnamese + IT tokens."""
    ref_norm = normalize_vi_text(reference)
    hyp_norm = normalize_vi_text(hypothesis)
    ref_tokens = ref_norm.split() if ref_norm else []
    hyp_tokens = hyp_norm.split() if hyp_norm else []
    return compute_edit_distance_counts(ref_tokens, hyp_tokens)


def compute_cer(reference: str, hypothesis: str) -> EditCounts:
    """Character Error Rate on NFC-normalized characters (excluding spaces)."""
    ref_chars = list(normalize_vi_text(reference).replace(" ", ""))
    hyp_chars = list(normalize_vi_text(hypothesis).replace(" ", ""))
    return compute_edit_distance_counts(ref_chars, hyp_chars)


def _count_subsequence_occurrences(tokens: Sequence[str], phrase_tokens: Sequence[str]) -> int:
    if not phrase_tokens or len(tokens) < len(phrase_tokens):
        return 0
    plen = len(phrase_tokens)
    count = 0
    idx = 0
    while idx <= len(tokens) - plen:
        if tuple(tokens[idx:idx + plen]) == tuple(phrase_tokens):
            count += 1
            idx += plen
        else:
            idx += 1
    return count


def compute_it_term_metrics(
    reference: str,
    hypothesis: str,
    expected_terms: Sequence[str],
) -> TermErrorSummary:
    """Measure recall & error rate for expected IT terminology appearing in reference."""
    ref_tokens = normalize_vi_text(reference).split()
    hyp_tokens = normalize_vi_text(hypothesis).split()
    total_ref = 0
    hits = 0
    missed: list[str] = []

    for term in expected_terms:
        norm_term = normalize_vi_text(term)
        if not norm_term:
            continue
        term_tokens = norm_term.split()
        ref_count = _count_subsequence_occurrences(ref_tokens, term_tokens)
        if ref_count == 0:
            continue
        hyp_count = _count_subsequence_occurrences(hyp_tokens, term_tokens)
        matched = min(ref_count, hyp_count)
        total_ref += ref_count
        hits += matched
        if matched < ref_count:
            missed.append(term)

    if total_ref == 0:
        return TermErrorSummary(
            term_total_in_ref=0,
            term_hits=0,
            term_misses=0,
            term_recall=None,
            term_error_rate=None,
            missed_terms=(),
        )
    misses = total_ref - hits
    recall = round(hits / total_ref, 6)
    err = round(misses / total_ref, 6)
    return TermErrorSummary(
        term_total_in_ref=total_ref,
        term_hits=hits,
        term_misses=misses,
        term_recall=recall,
        term_error_rate=err,
        missed_terms=tuple(missed),
    )


def _aggregate_group(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    if not items:
        return {
            "count": 0,
            "micro_wer": None,
            "macro_wer": None,
            "micro_cer": None,
            "macro_cer": None,
            "term_error_rate": None,
        }
    wer_edits = sum(x["wer"].substitutions + x["wer"].deletions + x["wer"].insertions for x in items)
    wer_ref = sum(x["wer"].ref_len for x in items)
    cer_edits = sum(x["cer"].substitutions + x["cer"].deletions + x["cer"].insertions for x in items)
    cer_ref = sum(x["cer"].ref_len for x in items)
    term_total = sum(x["terms"].term_total_in_ref for x in items)
    term_misses = sum(x["terms"].term_misses for x in items)
    return {
        "count": len(items),
        "micro_wer": round(wer_edits / wer_ref, 6) if wer_ref > 0 else 0.0,
        "macro_wer": round(sum(x["wer"].error_rate for x in items) / len(items), 6),
        "micro_cer": round(cer_edits / cer_ref, 6) if cer_ref > 0 else 0.0,
        "macro_cer": round(sum(x["cer"].error_rate for x in items) / len(items), 6),
        "term_error_rate": round(term_misses / term_total, 6) if term_total > 0 else None,
    }


def aggregate_asr_by_tier(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate WER/CER/IT-term accuracy overall, by SNR tier, and by duration tier."""
    by_snr = {
        tier.value: _aggregate_group([r for r in records if r.get("snr_tier") == tier.value])
        for tier in SnrTier
    }
    by_duration = {
        tier.value: _aggregate_group([r for r in records if r.get("duration_tier") == tier.value])
        for tier in DurationTier
    }
    return {
        "overall": _aggregate_group(records),
        "by_snr_tier": by_snr,
        "by_duration_tier": by_duration,
    }
