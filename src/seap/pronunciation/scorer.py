"""Acoustic Scoring and Candidate Decision Engine for SEAP-PRONUNCIATION-V0.

Version: seap-pron-score-v0
Threshold Profile: pron-threshold-v0

Implements mathematically grounded Goodness of Pronunciation (GOP) likelihood-margin scoring:
- Acoustic quantity scored:
  Average frame log-likelihood margin between the target token and the maximum emission:
  margin(t) = log P(target | x_t) - max_{v in V} log P(v | x_t) <= 0.0
- Phone score:
  Average margin across the aligned frame interval [t_start, t_end].
- Word score:
  Duration-weighted average of aligned phone scores.
- Threshold Profile (pron-threshold-v0):
  Candidate threshold theta = -0.75 (research baseline).
- Decision logic:
  - Alignment UNRESOLVED -> UNCERTAIN
  - Alignment ALIGNED and word_score_raw < theta -> PRONUNCIATION_CANDIDATE
  - Alignment ALIGNED and word_score_raw >= theta -> NO_FLAG
  - All findings have verification_status = "UNVERIFIED".
  - Scores are explicitly NOT calibrated probabilities.
"""

from __future__ import annotations

import math
from typing import List, Dict, Any, Optional

from seap.pronunciation.contracts import (
    AlignedWord,
    AlignedPhone,
    AcousticEmissionResult,
    PronunciationDecision,
    VerificationStatus,
    AlignmentStatus,
)

SCORE_VERSION = "seap-pron-score-v0"
DEFAULT_THRESHOLD_PROFILE = "pron-threshold-v0"
DEFAULT_CANDIDATE_THRESHOLD = -0.75


class PronunciationScorer:
    """Computes acoustic likelihood-margin scores and emits conservative candidate decisions."""

    def __init__(
        self,
        candidate_threshold: float = DEFAULT_CANDIDATE_THRESHOLD,
        score_version: str = SCORE_VERSION,
        threshold_profile: str = DEFAULT_THRESHOLD_PROFILE
    ):
        self.candidate_threshold = candidate_threshold
        self.score_version = score_version
        self.threshold_profile = threshold_profile

    def score(
        self,
        aligned_words: List[AlignedWord],
        emission_result: AcousticEmissionResult
    ) -> List[AlignedWord]:
        """Calculates phone-level and word-level acoustic scores for all aligned words.
        
        Mutates and returns aligned_words with phone_score_raw, word_score_raw,
        decision, and verification_status populated.
        """
        emissions = emission_result.emissions
        frame_stride_sec = emission_result.frame_stride_ms / 1000.0
        vocab_map = {tok: idx for idx, tok in enumerate(emission_result.token_inventory)}
        num_frames = len(emissions)

        for word in aligned_words:
            # If word is unresolved, mark as UNCERTAIN
            if word.alignment_status != AlignmentStatus.ALIGNED.value:
                word.word_score_raw = None
                word.decision = PronunciationDecision.UNCERTAIN.value
                word.verification_status = VerificationStatus.UNVERIFIED.value
                continue

            phone_scores: List[float] = []
            phone_durations: List[int] = []

            for phone in word.phones:
                if phone.start_sec is None or phone.end_sec is None:
                    phone.phone_score_raw = None
                    continue

                t_start = max(0, min(num_frames - 1, int(round(phone.start_sec / frame_stride_sec))))
                t_end = max(0, min(num_frames - 1, int(round(phone.end_sec / frame_stride_sec)) - 1))
                if t_end < t_start:
                    t_end = t_start

                dur_frames = t_end - t_start + 1

                # Find token index
                tok_idx = self._resolve_token_idx(phone.phone, vocab_map)
                if tok_idx is None:
                    phone.phone_score_raw = None
                    continue

                # Compute average likelihood margin: log P(target) - max_v log P(v)
                frame_margins: List[float] = []
                for t in range(t_start, t_end + 1):
                    frame = emissions[t]
                    target_lp = frame[tok_idx]
                    max_lp = max(frame)

                    margin = target_lp - max_lp
                    # Check for NaN / Inf
                    if math.isnan(margin) or math.isinf(margin):
                        margin = -10.0  # Safe floor
                    frame_margins.append(margin)

                phone_score = sum(frame_margins) / float(len(frame_margins)) if frame_margins else -10.0
                phone.phone_score_raw = round(phone_score, 4)
                phone_scores.append(phone_score)
                phone_durations.append(dur_frames)

            # Aggregate to word score via duration-weighted average
            if phone_scores and sum(phone_durations) > 0:
                weighted_sum = sum(s * d for s, d in zip(phone_scores, phone_durations))
                word_score = weighted_sum / float(sum(phone_durations))

                # Safety check against NaN / Inf
                if math.isnan(word_score) or math.isinf(word_score):
                    word_score = -10.0

                word.word_score_raw = round(word_score, 4)

                # Decision rule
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
        if phone in vocab_map:
            return vocab_map[phone]
        if phone.lower() in vocab_map:
            return vocab_map[phone.lower()]
        # Tone tokens map to blank or silence
        if phone in ("T1", "T2", "T3", "T4", "T5", "T6"):
            return vocab_map.get(phone, vocab_map.get("<pad>", 0))
        return None
