"""SEAP Contextual Voice Decision (CVD) - Uncertainty Span Detector.

Identifies words or phrases in the baseline ASR transcript that require
contextual re-evaluation due to:
1. Membership in known homophone confusion sets (EN/VI)
2. Low acoustic confidence (< 0.75)
3. Logprob segment anomalies
"""

import re
import uuid
from typing import List, Dict, Set, Optional, Tuple
from seap.voice.contracts import UncertaintySpan, UncertaintyType, CVDWordSpan, ASRSegmentEvidence

# Pre-registered homophone confusion sets (normalized lowercase)
HOMOPHONE_SETS_EN: Dict[str, List[str]] = {
    "mine": ["mine", "my"],
    "my": ["mine", "my"],
    "seat": ["seat", "sit"],
    "sit": ["seat", "sit"],
    "their": ["their", "there", "they're"],
    "there": ["their", "there", "they're"],
    "they're": ["their", "there", "they're"],
    "accept": ["accept", "except"],
    "except": ["accept", "except"],
    "affect": ["affect", "effect"],
    "effect": ["affect", "effect"],
    "right": ["right", "write"],
    "write": ["right", "write"],
    "principal": ["principal", "principle"],
    "principle": ["principal", "principle"],
    "weather": ["weather", "whether"],
    "whether": ["weather", "whether"],
}

HOMOPHONE_SETS_VI: Dict[str, List[str]] = {
    "sương": ["sương", "xương"],
    "xương": ["sương", "xương"],
    "dành": ["dành", "giành", "rành"],
    "giành": ["dành", "giành", "rành"],
    "rành": ["dành", "giành", "rành"],
    "sắp": ["sắp", "xắp"],
    "xắp": ["sắp", "xắp"],
    "sâu": ["sâu", "xâu"],
    "xâu": ["sâu", "xâu"],
    "sa": ["sa", "xa"],
    "xa": ["sa", "xa"],
    "sinh": ["sinh", "xinh"],
    "xinh": ["sinh", "xinh"],
}

CONFIDENCE_THRESHOLD = 0.75

VI_DIACRITICS_REGEX = re.compile(
    r"[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]",
    re.IGNORECASE
)


def detect_uncertainty_spans(
    words: List[CVDWordSpan],
    language: str = "auto",
    min_confidence: float = CONFIDENCE_THRESHOLD,
    custom_confusion_sets: Optional[Dict[str, List[str]]] = None,
    segments: Optional[List[ASRSegmentEvidence]] = None
) -> List[UncertaintySpan]:
    """Detect uncertain spans in word-aligned transcript.
    
    Identifies:
    1. Homophone confusion candidates (EN / VI)
    2. Low acoustic confidence tokens (< min_confidence)
    3. Segment-level anomalies (avg_logprob < -1.0, compression_ratio > 2.4, no_speech_prob > 0.6)
    """
    active_sets: Dict[str, List[str]] = {}
    lang_lower = language.lower()

    if lang_lower == "auto":
        # Check if text contains Vietnamese diacritics
        combined_text = " ".join(w.word for w in words)
        if VI_DIACRITICS_REGEX.search(combined_text):
            active_sets.update(HOMOPHONE_SETS_VI)
            active_sets.update(HOMOPHONE_SETS_EN)
        else:
            # When auto, inspect both dictionaries so unambiguous VI words (like sương) are never missed
            active_sets.update(HOMOPHONE_SETS_EN)
            active_sets.update(HOMOPHONE_SETS_VI)
    elif "vi" in lang_lower:
        active_sets.update(HOMOPHONE_SETS_VI)
    else:
        active_sets.update(HOMOPHONE_SETS_EN)

    if custom_confusion_sets:
        active_sets.update(custom_confusion_sets)

    clean_words = [re.sub(r"[^\w]", "", w.word).lower() for w in words]
    word_counts: Dict[str, int] = {}
    for cw in clean_words:
        if cw:
            word_counts[cw] = word_counts.get(cw, 0) + 1

    spans: List[UncertaintySpan] = []

    for idx, w in enumerate(words):
        clean_word = re.sub(r"[^\w]", "", w.word).lower()
        if not clean_word:
            continue

        is_repeated_token = word_counts.get(clean_word, 0) > 1

        # Check 1: Homophone confusion match
        if clean_word in active_sets:
            c_set = active_sets[clean_word]
            spans.append(
                UncertaintySpan(
                    span_id=f"span-homo-{idx}-{uuid.uuid4().hex[:6]}",
                    token_index=idx,
                    baseline_text=w.word,
                    start_sec=w.start_sec,
                    end_sec=w.end_sec,
                    uncertainty_type=UncertaintyType.HOMOPHONE_CONFUSION,
                    confidence=w.confidence,
                    confusion_set=c_set,
                    is_repeated=is_repeated_token
                )
            )
        # Check 2: Low acoustic confidence (only if confidence is provided)
        elif w.confidence is not None and w.confidence < min_confidence:
            spans.append(
                UncertaintySpan(
                    span_id=f"span-lowconf-{idx}-{uuid.uuid4().hex[:6]}",
                    token_index=idx,
                    baseline_text=w.word,
                    start_sec=w.start_sec,
                    end_sec=w.end_sec,
                    uncertainty_type=UncertaintyType.LOW_ACOUSTIC_CONFIDENCE,
                    confidence=w.confidence,
                    confusion_set=[clean_word],
                    is_repeated=is_repeated_token
                )
            )

    # Check 3: Segment-level anomalies (avg_logprob < -1.0, compression_ratio > 2.4, no_speech_prob > 0.6)
    if segments:
        flagged_token_indices = {s.token_index for s in spans}
        for seg in segments:
            is_anomaly = False
            if seg.avg_logprob is not None and seg.avg_logprob < -1.0:
                is_anomaly = True
            elif seg.compression_ratio is not None and seg.compression_ratio > 2.4:
                is_anomaly = True
            elif seg.no_speech_prob is not None and seg.no_speech_prob > 0.6:
                is_anomaly = True

            if is_anomaly:
                matched_any = False
                for idx, w in enumerate(words):
                    if idx in flagged_token_indices:
                        continue
                    w_has_timing = (w.start_sec != 0.0 or w.end_sec != 0.0)
                    if w_has_timing:
                        in_seg = (w.start_sec >= seg.start_sec - 0.05 and w.end_sec <= seg.end_sec + 0.05) or \
                                 (min(w.end_sec, seg.end_sec) - max(w.start_sec, seg.start_sec) > 0.0)
                    else:
                        in_seg = re.sub(r"[^\w]", "", w.word).lower() in re.sub(r"[^\w]", " ", seg.text).lower().split()

                    if in_seg:
                        clean_word = re.sub(r"[^\w]", "", w.word).lower()
                        is_repeated_token = word_counts.get(clean_word, 0) > 1
                        spans.append(
                            UncertaintySpan(
                                span_id=f"span-seganom-{idx}-{uuid.uuid4().hex[:6]}",
                                token_index=idx,
                                baseline_text=w.word,
                                start_sec=w.start_sec if w_has_timing else seg.start_sec,
                                end_sec=w.end_sec if w_has_timing else seg.end_sec,
                                uncertainty_type=UncertaintyType.SEGMENT_ANOMALY,
                                confidence=w.confidence,
                                confusion_set=[clean_word] if clean_word else [w.word],
                                is_repeated=is_repeated_token
                            )
                        )
                        flagged_token_indices.add(idx)
                        matched_any = True

                if not matched_any and not words:
                    spans.append(
                        UncertaintySpan(
                            span_id=f"span-seganom-seg{seg.id}-{uuid.uuid4().hex[:6]}",
                            token_index=seg.id,
                            baseline_text=seg.text,
                            start_sec=seg.start_sec,
                            end_sec=seg.end_sec,
                            uncertainty_type=UncertaintyType.SEGMENT_ANOMALY,
                            confidence=None,
                            confusion_set=[seg.text.lower()],
                            is_repeated=False
                        )
                    )

    spans.sort(key=lambda s: (s.token_index, s.start_sec))
    return spans