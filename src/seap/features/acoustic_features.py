"""Deterministic acoustic feature extraction for QT-07.2.

This module emits evidence candidates only. It does not assign rubric scores.
Word timestamps are consumed as supplied and are never interpolated.
"""

from __future__ import annotations

import io
import math
import re
import statistics
import struct
import wave
from typing import Iterable, Optional

from seap.voice.contracts import CVDWordSpan
from seap.domain.evidence import EvidenceType
from seap.features.contracts import (
    DEFAULT_FEATURE_RULE_VERSION,
    DEFAULT_TOKENIZER_REVISION,
    AcousticFeaturesResult,
    CandidateEvidence,
    SpeechRateWindow,
    make_candidate_evidence_id,
)


_PUNCTUATION_ONLY = re.compile(r"^[\W_]+$", re.UNICODE)


def _syllables(text: str) -> int:
    """Count whitespace-delimited Vietnamese syllable tokens, excluding punctuation."""
    return sum(
        1 for token in text.split()
        if token and not _PUNCTUATION_ONLY.fullmatch(token)
    )


def _validate_words(words: Iterable[CVDWordSpan], duration_ms: int) -> list[CVDWordSpan]:
    result = list(words)
    for index, word in enumerate(result):
        if not isinstance(word, CVDWordSpan):
            raise ValueError(f"words[{index}] must be CVDWordSpan")
        values = (word.start_sec, word.end_sec)
        if not all(math.isfinite(value) for value in values):
            raise ValueError(f"words[{index}] has non-finite bounds")
        if word.start_sec < 0 or word.end_sec < word.start_sec:
            raise ValueError(f"words[{index}] has negative or inverted bounds")
        if word.end_sec * 1000 > duration_ms + 1:
            raise ValueError(f"words[{index}] exceeds duration_ms")
    return result


def _candidate(
    *, run_key: str, source_revision: int, rule_code: str, feature_type: str,
    start_ms: int, end_ms: int, snippet: str, feature_value: dict,
    rule_version: str, confidence: Optional[float] = None,
) -> CandidateEvidence:
    identity = f"{run_key}:{source_revision}:{rule_code}:{start_ms}:{end_ms}:{rule_version}"
    return CandidateEvidence(
        evidence_id=make_candidate_evidence_id(identity),
        rule_code=rule_code,
        criterion_key="CRIT-01",
        feature_type=feature_type,
        evidence_type=EvidenceType.SPAN_DIRECT,
        start_ms=start_ms,
        end_ms=end_ms,
        snippet=snippet,
        feature_value=feature_value,
        rule_version=rule_version,
        confidence=confidence,
        source_revision=source_revision,
        provenance={"run_key": run_key, "extractor": "acoustic_features"},
    )


def extract_speech_rate_features(
    words: Iterable[CVDWordSpan],
    duration_ms: int,
    *,
    run_key: str = "default",
    source_revision: int = 1,
    optimal_min: float = 130.0,
    optimal_max: float = 175.0,
    window_sec: float = 30.0,
    step_sec: float = 15.0,
    slow_threshold: float = 100.0,
    fast_threshold: float = 210.0,
    rule_version: str = DEFAULT_FEATURE_RULE_VERSION,
) -> AcousticFeaturesResult:
    if isinstance(duration_ms, bool) or not isinstance(duration_ms, int) or duration_ms <= 0:
        raise ValueError("duration_ms must be a positive integer")
    if isinstance(source_revision, bool) or source_revision < 1 or not run_key.strip() or not rule_version.strip():
        raise ValueError("run_key, rule_version and source_revision must be valid")
    numeric = (optimal_min, optimal_max, window_sec, step_sec, slow_threshold, fast_threshold)
    if any(isinstance(value, bool) for value in numeric) or not all(math.isfinite(value) for value in numeric):
        raise ValueError("speech-rate parameters must be finite")
    if optimal_min < 0 or optimal_max < optimal_min or window_sec <= 0 or step_sec <= 0:
        raise ValueError("invalid optimal range or window/step duration")
    if slow_threshold < 0 or fast_threshold <= slow_threshold:
        raise ValueError("invalid slow/fast thresholds")

    word_list = _validate_words(words, duration_ms)
    if not word_list:
        return AcousticFeaturesResult(
            insufficient_data=True, duration_ms=duration_ms,
            metadata={"unit": "syllables_per_min", "tokenizer_revision": DEFAULT_TOKENIZER_REVISION},
        )

    timed = []
    for item in word_list:
        count = _syllables(item.word)
        if count:
            timed.append((item.start_sec * 1000.0, item.end_sec * 1000.0, count))
    total_syllables = sum(item[2] for item in timed)
    duration_min = duration_ms / 60000.0
    global_rate = total_syllables / duration_min if total_syllables else 0.0
    candidates: list[CandidateEvidence] = []

    if total_syllables:
        candidates.append(_candidate(
            run_key=run_key, source_revision=source_revision,
            rule_code="OBS-RULE-01", feature_type="speech_rate_global",
            start_ms=0, end_ms=duration_ms, snippet="",
            feature_value={
                "value": global_rate, "unit": "syllables_per_min",
                "syllable_count": total_syllables, "optimal_min": optimal_min,
                "optimal_max": optimal_max,
                "within_optimal": optimal_min <= global_rate <= optimal_max,
                "tokenizer_revision": DEFAULT_TOKENIZER_REVISION,
            },
            rule_version=rule_version,
        ))

    window_ms = window_sec * 1000.0
    step_ms = step_sec * 1000.0
    windows: list[SpeechRateWindow] = []
    rates_for_cv: list[float] = []
    if duration_ms < window_ms:
        bounds = [(0.0, float(duration_ms))]
    else:
        bounds = []
        start = 0.0
        while start + window_ms <= duration_ms:
            bounds.append((start, start + window_ms))
            start += step_ms
        if start < duration_ms and (not bounds or bounds[-1][1] < duration_ms):
            bounds.append((start, float(duration_ms)))

    for start, end in bounds:
        span = end - start
        count = sum(n for word_start, word_end, n in timed if word_start < end and word_end > start)
        rate = count / (span / 60000.0)
        window = SpeechRateWindow(
            start_ms=int(round(start)), end_ms=int(round(end)),
            syllable_count=count, duration_ms=int(round(span)), syllables_per_min=rate,
        )
        windows.append(window)
        if span >= 5000:
            rates_for_cv.append(rate)
        if count and (rate < slow_threshold or rate > fast_threshold):
            candidates.append(_candidate(
                run_key=run_key, source_revision=source_revision,
                rule_code="OBS-RULE-02", feature_type="speech_rate_window_30s",
                start_ms=max(0, int(start)), end_ms=min(duration_ms, int(end)),
                snippet="",
                feature_value={
                    "value": rate, "unit": "syllables_per_min",
                    "syllable_count": count, "window_sec": span / 1000.0,
                    "threshold_slow": slow_threshold, "threshold_fast": fast_threshold,
                    "tokenizer_revision": DEFAULT_TOKENIZER_REVISION,
                },
                rule_version=rule_version,
            ))

    cv = None
    positive_rates = [rate for rate in rates_for_cv if rate > 0]
    if len(positive_rates) >= 2:
        mean_rate = statistics.mean(positive_rates)
        if mean_rate:
            cv = statistics.pstdev(positive_rates) / mean_rate

    return AcousticFeaturesResult(
        insufficient_data=(total_syllables == 0),
        duration_ms=duration_ms,
        speech_rate_global=global_rate,
        speech_rate_windows=tuple(windows),
        speech_rate_cv=cv,
        candidates=tuple(candidates),
        metadata={
            "unit": "syllables_per_min",
            "tokenizer_revision": DEFAULT_TOKENIZER_REVISION,
            "window_sec": window_sec,
            "step_sec": step_sec,
            "cv_excludes_windows_shorter_than_sec": 5.0,
        },
    )


def detect_waveform_pauses(
    wav_bytes: bytes,
    *,
    run_key: str = "default",
    source_revision: int = 1,
    min_pause_ms: int = 2500,
    severe_pause_ms: int = 4000,
    energy_db_threshold: float = -40.0,
    frame_ms: int = 20,
    trim_edge_silence: bool = True,
    rule_version: str = DEFAULT_FEATURE_RULE_VERSION,
) -> tuple[CandidateEvidence, ...]:
    if not isinstance(wav_bytes, (bytes, bytearray)) or not wav_bytes:
        raise ValueError("wav_bytes must contain a WAV file")
    if min_pause_ms <= 0 or severe_pause_ms < min_pause_ms or frame_ms <= 0:
        raise ValueError("invalid pause/frame thresholds")
    if not math.isfinite(energy_db_threshold):
        raise ValueError("energy_db_threshold must be finite")
    if source_revision < 1 or not run_key.strip() or not rule_version.strip():
        raise ValueError("run_key, rule_version and source_revision must be valid")

    try:
        with wave.open(io.BytesIO(bytes(wav_bytes)), "rb") as wav:
            channels = wav.getnchannels()
            sample_width = wav.getsampwidth()
            sample_rate = wav.getframerate()
            frame_count = wav.getnframes()
            compression = wav.getcomptype()
            raw = wav.readframes(frame_count)
    except (wave.Error, EOFError, OSError, struct.error) as exc:
        raise ValueError("invalid or corrupt PCM WAV") from exc

    if channels <= 0 or sample_width != 2 or sample_rate <= 0 or frame_count <= 0:
        raise ValueError("WAV must be non-empty 16-bit PCM with valid channels/sample rate")
    if compression != "NONE":
        raise ValueError("compressed WAV is not supported")
    expected_bytes = frame_count * channels * 2
    if len(raw) != expected_bytes:
        raise ValueError("truncated/corrupt PCM WAV frame data")

    samples = struct.unpack("<" + "h" * (frame_count * channels), raw)
    frame_samples = max(1, int(round(sample_rate * frame_ms / 1000.0)))
    energies: list[float] = []
    for offset in range(0, frame_count, frame_samples):
        chunk = samples[offset * channels:min(frame_count, offset + frame_samples) * channels]
        if not chunk:
            continue
        mean_square = sum(sample * sample for sample in chunk) / len(chunk)
        rms = math.sqrt(mean_square) / 32768.0
        dbfs = 20.0 * math.log10(rms) if rms > 0 else float("-inf")
        energies.append(dbfs)

    silent = [value < energy_db_threshold for value in energies]
    first, last = 0, len(silent)
    if trim_edge_silence:
        while first < last and silent[first]:
            first += 1
        while last > first and silent[last - 1]:
            last -= 1

    candidates: list[CandidateEvidence] = []
    index = first
    while index < last:
        if not silent[index]:
            index += 1
            continue
        run_start = index
        while index < last and silent[index]:
            index += 1
        run_end = index
        start_ms = run_start * frame_ms
        end_ms = min(frame_count * 1000.0 / sample_rate, run_end * frame_ms)
        pause_ms = int(round(end_ms - start_ms))
        if pause_ms >= min_pause_ms:
            severity = "SEVERE" if pause_ms >= severe_pause_ms else "MODERATE"
            candidates.append(_candidate(
                run_key=run_key, source_revision=source_revision,
                rule_code="OBS-RULE-03", feature_type="waveform_pause",
                start_ms=int(start_ms), end_ms=int(round(end_ms)), snippet="",
                feature_value={
                    "duration_ms": pause_ms, "severity": severity,
                    "energy_db_threshold": energy_db_threshold,
                    "frame_ms": frame_ms, "unit": "milliseconds",
                },
                rule_version=rule_version,
            ))

    return tuple(candidates)


def extract_acoustic_features(
    wav_bytes: bytes,
    words: Iterable[CVDWordSpan],
    *,
    run_key: str = "default",
    source_revision: int = 1,
    optimal_min: float = 130.0,
    optimal_max: float = 175.0,
    window_sec: float = 30.0,
    step_sec: float = 15.0,
    slow_threshold: float = 100.0,
    fast_threshold: float = 210.0,
    min_pause_ms: int = 2500,
    severe_pause_ms: int = 4000,
    energy_db_threshold: float = -40.0,
    frame_ms: int = 20,
    trim_edge_silence: bool = True,
    rule_version: str = DEFAULT_FEATURE_RULE_VERSION,
) -> AcousticFeaturesResult:
    try:
        with wave.open(io.BytesIO(bytes(wav_bytes)), "rb") as wav:
            duration_ms = int(round(wav.getnframes() * 1000.0 / wav.getframerate()))
    except (wave.Error, EOFError, OSError, ZeroDivisionError, TypeError) as exc:
        raise ValueError("invalid or corrupt PCM WAV") from exc
    if duration_ms <= 0:
        raise ValueError("WAV duration must be positive")

    speech = extract_speech_rate_features(
        words, duration_ms, run_key=run_key, source_revision=source_revision,
        optimal_min=optimal_min, optimal_max=optimal_max, window_sec=window_sec,
        step_sec=step_sec, slow_threshold=slow_threshold, fast_threshold=fast_threshold,
        rule_version=rule_version,
    )
    pauses = detect_waveform_pauses(
        wav_bytes, run_key=run_key, source_revision=source_revision,
        min_pause_ms=min_pause_ms, severe_pause_ms=severe_pause_ms,
        energy_db_threshold=energy_db_threshold, frame_ms=frame_ms,
        trim_edge_silence=trim_edge_silence, rule_version=rule_version,
    )
    return AcousticFeaturesResult(
        insufficient_data=speech.insufficient_data,
        duration_ms=duration_ms,
        speech_rate_global=speech.speech_rate_global,
        speech_rate_windows=speech.speech_rate_windows,
        speech_rate_cv=speech.speech_rate_cv,
        pause_count=len(pauses),
        pause_total_ms=sum(int(item.feature_value["duration_ms"]) for item in pauses),
        candidates=speech.candidates + pauses,
        metadata={**speech.metadata, "pause_rule": "OBS-RULE-03"},
    )
