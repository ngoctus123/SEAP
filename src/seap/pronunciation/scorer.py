"""Acoustic Scoring and Candidate Decision Engine for SEAP-PRONUNCIATION-V0B.

Version: seap-pron-score-v0b
Threshold Profile: pron-threshold-v0b
Threshold Status: UNCALIBRATED_RESEARCH_THRESHOLD

Adheres strictly to ASTRA_SEAP_PRONUNCIATION_V0_AUDIT_AND_V0B_ASSIGNMENT_20260921.md:
- Section 5 (F03): One authoritative token mapping shared with aligner.
- Section 5 (F03): If any required phone in a word is unscorable -> word = UNCERTAIN (no silent aggregation).
- Section 6 (F04): Explicit threshold provenance status = UNCALIBRATED_RESEARCH_THRESHOLD (no accuracy claims).
- Section 12 (F10): NaN/Inf scores fail closed -> UNCERTAIN.
- Section 6: CTC-GOP likelihood-margin formula: margin(t) = log P(target) - max_v log P(v) <= 0.0.
- All decisions strictly carry verification_status = "UNVERIFIED".
"""

from __future__ import annotations

import math
from typing import List, Dict, Any, Optional, Callable

from seap.pronunciation.contracts import (
    AlignedWord,
    AlignedPhone,
    AcousticEmissionResult,
    PronunciationDecision,
    VerificationStatus,
    AlignmentStatus,
)
from seap.pronunciation.phoneme_inventory import CANONICAL_TO_MODEL_PHONES

SCORE_VERSION = "seap-pron-score-v0b"
DEFAULT_THRESHOLD_PROFILE = "pron-threshold-v0b"
THRESHOLD_PROFILE_STATUS = "UNCALIBRATED_RESEARCH_THRESHOLD"
DEFAULT_CANDIDATE_THRESHOLD = -0.75


class PronunciationScorer:
    """Computes acoustic likelihood-margin scores and emits conservative candidate decisions."""

    def __init__(
        self,
        candidate_threshold: float = DEFAULT_CANDIDATE_THRESHOLD,
        score_version: str = SCORE_VERSION,
        threshold_profile: str = DEFAULT_THRESHOLD_PROFILE,
        threshold_profile_status: str = THRESHOLD_PROFILE_STATUS,
    ):
        self.candidate_threshold = candidate_threshold
        self.score_version = score_version
        self.threshold_profile = threshold_profile
        self.threshold_profile_status = threshold_profile_status

    def score(
        self,
        aligned_words: List[AlignedWord],
        emission_result: AcousticEmissionResult,
        token_resolver: Optional[Callable[[str], Optional[int]]] = None
    ) -> List[AlignedWord]:
        """Calculates phone-level and word-level acoustic scores for all aligned words.
        
        Guarantees:
        - Uses authoritative token_resolver shared with aligner.
        - Unscorable phones fail closed: the entire word becomes UNCERTAIN.
        - NaN / Inf values fail closed -> word becomes UNCERTAIN.
        - Status is strictly UNVERIFIED.
        """
        emissions = emission_result.emissions
        frame_stride_sec = emission_result.frame_stride_ms / 1000.0
        vocab_map = {tok: idx for idx, tok in enumerate(emission_result.token_inventory)}
        num_frames = len(emissions)

        for word in aligned_words:
            # If word alignment is not completely ALIGNED, mark as UNCERTAIN
            if word.alignment_status != AlignmentStatus.ALIGNED.value or not word.phones:
                word.word_score_raw = None
                word.decision = PronunciationDecision.UNCERTAIN.value
                word.verification_status = VerificationStatus.UNVERIFIED.value
                continue

            phone_scores: List[float] = []
            phone_durations: List[int] = []
            has_unscorable_phone = False
            has_nan_or_inf = False

            for phone in word.phones:
                if phone.start_sec is None or phone.end_sec is None:
                    phone.phone_score_raw = None
                    has_unscorable_phone = True
                    continue

                t_start = max(0, min(num_frames - 1, int(round(phone.start_sec / frame_stride_sec))))
                t_end = max(0, min(num_frames - 1, int(round(phone.end_sec / frame_stride_sec)) - 1))
                if t_end < t_start:
                    t_end = t_start

                dur_frames = t_end - t_start + 1

                # Find token index using authoritative resolver or fallback
                if token_resolver is not None:
                    tok_idx = token_resolver(phone.phone)
                else:
                    tok_idx = self._resolve_token_idx(phone.phone, vocab_map)

                if tok_idx is None:
                    phone.phone_score_raw = None
                    has_unscorable_phone = True
                    continue

                # Compute average likelihood margin: log P(target) - max_v log P(v)
                frame_margins: List[float] = []
                for t in range(t_start, t_end + 1):
                    frame = emissions[t]
                    target_lp = frame[tok_idx] if tok_idx < len(frame) else -float("inf")
                    max_lp = max(frame)

                    margin = target_lp - max_lp

                    # Check for NaN / Inf
                    if math.isnan(margin) or math.isinf(margin):
                        has_nan_or_inf = True
                        break

                    frame_margins.append(margin)

                if has_nan_or_inf:
                    phone.phone_score_raw = None
                    break

                phone_score = sum(frame_margins) / float(len(frame_margins)) if frame_margins else -10.0
                phone.phone_score_raw = round(phone_score, 4)
                phone_scores.append(phone_score)
                phone_durations.append(dur_frames)

            # Check failure conditions
            if has_nan_or_inf or has_unscorable_phone or len(phone_scores) != len(word.phones):
                # P0 - F03 & P1 - F10: If any required phone is unscorable or NaN/Inf,
                # the word decision must NOT silently aggregate around it. Mark UNCERTAIN.
                word.word_score_raw = None
                word.decision = PronunciationDecision.UNCERTAIN.value
                word.verification_status = VerificationStatus.UNVERIFIED.value
                continue

            # Aggregate to word score via duration-weighted average
            if phone_scores and sum(phone_durations) > 0:
                weighted_sum = sum(s * d for s, d in zip(phone_scores, phone_durations))
                word_score = weighted_sum / float(sum(phone_durations))

                # Final safety check against NaN / Inf
                if math.isnan(word_score) or math.isinf(word_score):
                    word.word_score_raw = None
                    word.decision = PronunciationDecision.UNCERTAIN.value
                else:
                    word.word_score_raw = round(word_score, 4)
                    if word_score < self.candidate_threshold:
                        word.decision = PronunciationDecision.PRONUNCIATION_CANDIDATE.value
                    else:
                        word.decision = PronunciationDecision.NO_FLAG.value
            else:
                word.word_score_raw = None
                word.decision = PronunciationDecision.UNCERTAIN.value

            word.verification_status = VerificationStatus.UNVERIFIED.value

        return aligned_words

    def _resolve_token_idx(self, phone: str, vocab_map: Dict[str, int]) -> Optional[int]:
        """Resolves phone via explicit CANONICAL_TO_MODEL_PHONES mapping."""
        model_token = CANONICAL_TO_MODEL_PHONES.get(phone, phone)
        return vocab_map.get(model_token)
