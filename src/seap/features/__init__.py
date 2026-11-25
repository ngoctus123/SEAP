"""Public feature-extraction API for SEAP QT-07.2."""

from __future__ import annotations

from seap.features.contracts import (
    DEFAULT_FEATURE_RULE_VERSION,
    DEFAULT_TOKENIZER_REVISION,
    CandidateEvidence,
    SpeechRateWindow,
    AcousticFeaturesResult,
    LinguisticFeaturesResult,
    FeatureExtractionBundle,
    make_candidate_evidence_id,
)
from seap.features.acoustic_features import (
    extract_speech_rate_features,
    detect_waveform_pauses,
    extract_acoustic_features,
)
from seap.features.linguistic_features import (
    DEFAULT_FILLERS,
    DEFAULT_OPENING_MARKERS,
    DEFAULT_TRANSITION_MARKERS,
    DEFAULT_CONCLUSION_MARKERS,
    DEFAULT_PROTECTED_REDUPLICATIONS,
    detect_contextual_fillers,
    detect_structure_markers,
    detect_it_keyword_coverage,
    extract_linguistic_features,
)


def extract_all_features(
    wav_bytes,
    words,
    expected_keywords=(),
    *,
    run_key="default",
    source_revision=1,
    rule_version=DEFAULT_FEATURE_RULE_VERSION,
    **kwargs,
) -> FeatureExtractionBundle:
    """Run acoustic and linguistic extraction; return candidates, never scores."""
    acoustic_keys = {
        "optimal_min", "optimal_max", "window_sec", "step_sec",
        "slow_threshold", "fast_threshold", "min_pause_ms",
        "severe_pause_ms", "energy_db_threshold", "frame_ms",
        "trim_edge_silence",
    }
    linguistic_keys = {
        "fillers", "preserve_reduplication", "opening_markers",
        "transition_markers", "conclusion_markers", "max_opening_ratio",
        "min_conclusion_ratio", "case_insensitive",
    }
    unknown = set(kwargs) - acoustic_keys - linguistic_keys
    if unknown:
        names = ", ".join(sorted(unknown))
        raise TypeError(f"unexpected feature extraction option(s): {names}")

    acoustic_options = {key: value for key, value in kwargs.items() if key in acoustic_keys}
    linguistic_options = {key: value for key, value in kwargs.items() if key in linguistic_keys}
    # Both extractors need the same aligned spans; materialize once so a
    # caller-provided generator is not consumed by the acoustic pass.
    word_spans = tuple(words)
    acoustic = extract_acoustic_features(
        wav_bytes, word_spans, run_key=run_key, source_revision=source_revision,
        rule_version=rule_version, **acoustic_options,
    )
    linguistic = extract_linguistic_features(
        word_spans, acoustic.duration_ms, expected_keywords,
        run_key=run_key, source_revision=source_revision,
        rule_version=rule_version, **linguistic_options,
    )
    return FeatureExtractionBundle(
        source_revision=source_revision,
        rule_version=rule_version,
        acoustic=acoustic,
        linguistic=linguistic,
    )


__all__ = [
    "DEFAULT_FEATURE_RULE_VERSION", "DEFAULT_TOKENIZER_REVISION",
    "CandidateEvidence", "SpeechRateWindow", "AcousticFeaturesResult",
    "LinguisticFeaturesResult", "FeatureExtractionBundle",
    "make_candidate_evidence_id", "extract_speech_rate_features",
    "detect_waveform_pauses", "extract_acoustic_features",
    "DEFAULT_FILLERS", "DEFAULT_OPENING_MARKERS", "DEFAULT_TRANSITION_MARKERS",
    "DEFAULT_CONCLUSION_MARKERS", "DEFAULT_PROTECTED_REDUPLICATIONS",
    "detect_contextual_fillers", "detect_structure_markers",
    "detect_it_keyword_coverage", "extract_linguistic_features",
    "extract_all_features",
]
