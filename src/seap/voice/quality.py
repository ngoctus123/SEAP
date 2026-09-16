"""SEAP Contextual Voice Decision (CVD) - Audio Quality Gatekeeper V2.

Performs deterministic, fail-closed audio validation, acoustic measurement,
and multi-tier quality policy evaluation:
- Container header & format verification (16-bit PCM WAV)
- Explicit rejection of unsupported formats (FLAC, non-PCM, truncated)
- Duration bounds checking (0.5s to 180s)
- Global and local windowed clipping detection
- Speech / silence ratio and activity segmentation
- Noise floor estimation and honest SNR estimation (V1)
- DC offset detection
- Multi-tier quality policy: PASS / WARN / REJECT
"""

from __future__ import annotations
import os
import io
import wave
import struct
import math
from typing import Tuple, List, Optional
from seap.voice.contracts import AudioQualityReport

MIN_DURATION_SEC = 0.5
MAX_DURATION_SEC = 180.0
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB
CLIPPED_SAMPLE_THRESHOLD = 32700

# Clipping Policy Gates
MODERATE_CLIPPING_GATE = 0.02       # 2% global clipping -> WARN
SEVERE_CLIPPING_GATE = 0.05         # 5% global clipping -> REJECT
LOCAL_CLIPPING_WARN_GATE = 0.10     # 10% local clipping burst -> WARN
LOCAL_CLIPPING_SEVERE_GATE = 0.25   # 25% local clipping burst -> REJECT

# Silence & SNR Gates
SILENCE_RMS_DBFS_THRESHOLD = -50.0  # File RMS <= -50 dBFS -> REJECT
LOW_SNR_WARN_THRESHOLD_DB = 10.0    # Estimated SNR < 10 dB -> WARN

SNR_METHOD_NAME = "frame_energy_percentile_v1"
SNR_ESTIMATOR_REVISION = "1.0"
QUALITY_POLICY_REVISION = "2.0.0"


def evaluate_audio_quality(
    duration_sec: float,
    sample_rate_hz: int,
    channels: int,
    peak_ratio: float,
    rms_dbfs: float,
    global_clipping_ratio: float,
    max_local_clipping_ratio: float,
    speech_ratio: float,
    silence_ratio: float,
    noise_floor_dbfs: float,
    estimated_snr_db: Optional[float],
    dc_offset: float,
    initial_issues: List[str]
) -> Tuple[str, bool, List[str]]:
    """Evaluate quality status (PASS / WARN / REJECT) from raw acoustic measurements."""
    issues = list(initial_issues)
    fatal = False
    warning = False

    # Check fatal container / format / read issues
    for issue in issues:
        if any(issue.startswith(prefix) for prefix in (
            "TOO_SHORT", "TOO_LONG", "UNSUPPORTED", "CORRUPT", "TRUNCATED", "FILE_NOT_FOUND", "FILE_TOO_LARGE"
        )):
            fatal = True

    # Check silence
    if rms_dbfs <= SILENCE_RMS_DBFS_THRESHOLD:
        issues.append(f"NEAR_SILENCE: RMS {rms_dbfs:.1f} dBFS <= {SILENCE_RMS_DBFS_THRESHOLD} dBFS")
        fatal = True
    elif speech_ratio <= 0.01 and duration_sec >= 1.0 and rms_dbfs < -35.0:
        issues.append(f"NO_SPEECH_DETECTED: Speech ratio {speech_ratio:.2f} is below 1% for usable speech")
        fatal = True

    # Check clipping
    if global_clipping_ratio >= SEVERE_CLIPPING_GATE:
        issues.append(
            f"CLIPPING_DETECTED: Severe global clipping ratio {global_clipping_ratio:.4f} >= {SEVERE_CLIPPING_GATE * 100:.1f}%"
        )
        fatal = True
    elif max_local_clipping_ratio >= LOCAL_CLIPPING_SEVERE_GATE:
        issues.append(
            f"CLIPPING_DETECTED: Severe local clipping burst {max_local_clipping_ratio:.4f} >= {LOCAL_CLIPPING_SEVERE_GATE * 100:.1f}%"
        )
        fatal = True
    elif global_clipping_ratio >= MODERATE_CLIPPING_GATE:
        issues.append(
            f"CLIPPING_DETECTED: Moderate global clipping ratio {global_clipping_ratio:.4f} >= {MODERATE_CLIPPING_GATE * 100:.1f}%"
        )
        warning = True
    elif max_local_clipping_ratio >= LOCAL_CLIPPING_WARN_GATE:
        issues.append(
            f"CLIPPING_DETECTED: Local clipping burst {max_local_clipping_ratio:.4f} >= {LOCAL_CLIPPING_WARN_GATE * 100:.1f}%"
        )
        warning = True

    # Check SNR warning
    if estimated_snr_db is not None and estimated_snr_db < LOW_SNR_WARN_THRESHOLD_DB:
        issues.append(f"LOW_SNR: Estimated SNR {estimated_snr_db:.1f} dB < {LOW_SNR_WARN_THRESHOLD_DB} dB")
        warning = True

    # Check DC offset warning
    if dc_offset > 0.05:
        issues.append(f"DC_OFFSET_WARNING: Significant DC offset {dc_offset:.4f} detected")
        warning = True

    if fatal:
        status = "REJECT"
        is_valid = False
    elif warning:
        status = "WARN"
        is_valid = True
    else:
        status = "PASS"
        is_valid = True

    return status, is_valid, issues


def analyze_audio_bytes(audio_bytes: bytes, filename: str = "audio.wav") -> AudioQualityReport:
    """Analyze in-memory audio bytes directly."""
    if len(audio_bytes) < 44:
        return AudioQualityReport(
            is_valid=False,
            duration_sec=0.0,
            sample_rate_hz=0,
            channels=0,
            peak_ratio=0.0,
            rms_dbfs=-100.0,
            issues=["CORRUPT_HEADER: File smaller than minimum WAV header size (44 bytes)"],
            quality_status="REJECT"
        )

    if len(audio_bytes) > MAX_FILE_SIZE_BYTES:
        return AudioQualityReport(
            is_valid=False,
            duration_sec=0.0,
            sample_rate_hz=0,
            channels=0,
            peak_ratio=0.0,
            rms_dbfs=-100.0,
            issues=[f"FILE_TOO_LARGE: Size {len(audio_bytes)} bytes exceeds maximum {MAX_FILE_SIZE_BYTES} bytes"],
            quality_status="REJECT"
        )

    if audio_bytes[:4] == b"fLaC":
        return AudioQualityReport(
            is_valid=False,
            duration_sec=0.0,
            sample_rate_hz=0,
            channels=0,
            peak_ratio=0.0,
            rms_dbfs=-100.0,
            issues=["UNSUPPORTED_FORMAT: FLAC format not supported in 16-bit PCM WAV MVP pipeline"],
            quality_status="REJECT"
        )

    if audio_bytes[:4] != b"RIFF" or audio_bytes[8:12] != b"WAVE":
        return AudioQualityReport(
            is_valid=False,
            duration_sec=0.0,
            sample_rate_hz=0,
            channels=0,
            peak_ratio=0.0,
            rms_dbfs=-100.0,
            issues=["CORRUPT_HEADER: Missing RIFF WAVE container header"],
            quality_status="REJECT"
        )

    return _analyze_wav_stream(io.BytesIO(audio_bytes), len(audio_bytes))


def analyze_audio_file(audio_path: str) -> AudioQualityReport:
    """Analyze an audio file on disk for quality, clipping, silence, and duration."""
    if not os.path.isfile(audio_path):
        return AudioQualityReport(
            is_valid=False,
            duration_sec=0.0,
            sample_rate_hz=0,
            channels=0,
            peak_ratio=0.0,
            rms_dbfs=-100.0,
            issues=[f"FILE_NOT_FOUND: {audio_path}"],
            quality_status="REJECT"
        )

    file_size = os.path.getsize(audio_path)
    if file_size < 44:
        return AudioQualityReport(
            is_valid=False,
            duration_sec=0.0,
            sample_rate_hz=0,
            channels=0,
            peak_ratio=0.0,
            rms_dbfs=-100.0,
            issues=["CORRUPT_HEADER: File smaller than minimum WAV header size (44 bytes)"],
            quality_status="REJECT"
        )

    if file_size > MAX_FILE_SIZE_BYTES:
        return AudioQualityReport(
            is_valid=False,
            duration_sec=0.0,
            sample_rate_hz=0,
            channels=0,
            peak_ratio=0.0,
            rms_dbfs=-100.0,
            issues=[f"FILE_TOO_LARGE: Size {file_size} bytes exceeds maximum {MAX_FILE_SIZE_BYTES} bytes"],
            quality_status="REJECT"
        )

    with open(audio_path, "rb") as f:
        header_4 = f.read(4)
        if header_4 == b"fLaC":
            return AudioQualityReport(
                is_valid=False,
                duration_sec=0.0,
                sample_rate_hz=0,
                channels=0,
                peak_ratio=0.0,
                rms_dbfs=-100.0,
                issues=["UNSUPPORTED_FORMAT: FLAC format not supported in 16-bit PCM WAV MVP pipeline"],
                quality_status="REJECT"
            )
        if header_4 != b"RIFF":
            return AudioQualityReport(
                is_valid=False,
                duration_sec=0.0,
                sample_rate_hz=0,
                channels=0,
                peak_ratio=0.0,
                rms_dbfs=-100.0,
                issues=["CORRUPT_HEADER: Missing RIFF container header"],
                quality_status="REJECT"
            )

    with open(audio_path, "rb") as f:
        return _analyze_wav_stream(f, file_size)


def _analyze_wav_stream(stream: io.BufferedReader | io.BytesIO, total_byte_size: int) -> AudioQualityReport:
    """Core stream analyzer for WAV audio."""
    try:
        with wave.open(stream, "rb") as wf:
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            framerate = wf.getframerate()
            n_frames = wf.getnframes()

            if sample_width != 2:
                return AudioQualityReport(
                    is_valid=False,
                    duration_sec=0.0,
                    sample_rate_hz=framerate,
                    channels=channels,
                    peak_ratio=0.0,
                    rms_dbfs=-100.0,
                    issues=[f"UNSUPPORTED_FORMAT: Expected 16-bit PCM (sample width 2), got {sample_width * 8}-bit"],
                    quality_status="REJECT"
                )

            issues: List[str] = []
            if framerate < 8000 or framerate > 48000:
                issues.append(f"SAMPLE_RATE_WARNING: Sample rate {framerate}Hz outside recommended 8000-48000Hz")

            duration_sec = n_frames / float(framerate) if framerate > 0 else 0.0

            if duration_sec < MIN_DURATION_SEC:
                issues.append(f"TOO_SHORT: Duration {duration_sec:.2f}s is below minimum {MIN_DURATION_SEC}s")
            elif duration_sec > MAX_DURATION_SEC:
                issues.append(f"TOO_LONG: Duration {duration_sec:.2f}s exceeds maximum {MAX_DURATION_SEC}s")

            # Check truncation against RIFF header
            stream.seek(0)
            header_data = stream.read(12)
            if len(header_data) == 12 and header_data[:4] == b"RIFF":
                riff_len = struct.unpack("<I", header_data[4:8])[0]
                if total_byte_size < riff_len + 8:
                    issues.append("TRUNCATED_FILE: File size is smaller than RIFF header size")

            # Signal analysis
            (
                peak_ratio,
                rms_dbfs,
                global_clipping_ratio,
                max_local_clipping_ratio,
                speech_ratio,
                silence_ratio,
                noise_floor_dbfs,
                estimated_snr_db,
                dc_offset,
                is_truncated
            ) = _analyze_16bit_pcm(wf, n_frames, channels, framerate)

            if is_truncated:
                issues.append("TRUNCATED_FILE: Audio stream ended before all declared frames were read")

            # Multi-tier policy arbitration
            quality_status, is_valid, evaluated_issues = evaluate_audio_quality(
                duration_sec=duration_sec,
                sample_rate_hz=framerate,
                channels=channels,
                peak_ratio=peak_ratio,
                rms_dbfs=rms_dbfs,
                global_clipping_ratio=global_clipping_ratio,
                max_local_clipping_ratio=max_local_clipping_ratio,
                speech_ratio=speech_ratio,
                silence_ratio=silence_ratio,
                noise_floor_dbfs=noise_floor_dbfs,
                estimated_snr_db=estimated_snr_db,
                dc_offset=dc_offset,
                initial_issues=issues
            )

            return AudioQualityReport(
                is_valid=is_valid,
                duration_sec=round(duration_sec, 3),
                sample_rate_hz=framerate,
                channels=channels,
                peak_ratio=round(peak_ratio, 4),
                rms_dbfs=round(rms_dbfs, 2),
                issues=evaluated_issues,
                quality_status=quality_status,
                global_clipping_ratio=round(global_clipping_ratio, 4),
                max_local_clipping_ratio=round(max_local_clipping_ratio, 4),
                speech_ratio=round(speech_ratio, 3),
                silence_ratio=round(silence_ratio, 3),
                noise_floor_dbfs=round(noise_floor_dbfs, 2),
                estimated_snr_db=estimated_snr_db,
                snr_method=SNR_METHOD_NAME,
                snr_estimator_revision=SNR_ESTIMATOR_REVISION,
                dc_offset=round(dc_offset, 5)
            )

    except wave.Error as e:
        return AudioQualityReport(
            is_valid=False,
            duration_sec=0.0,
            sample_rate_hz=0,
            channels=0,
            peak_ratio=0.0,
            rms_dbfs=-100.0,
            issues=[f"CORRUPT_OR_UNSUPPORTED_AUDIO: {str(e)}"],
            quality_status="REJECT"
        )
    except Exception as e:
        return AudioQualityReport(
            is_valid=False,
            duration_sec=0.0,
            sample_rate_hz=0,
            channels=0,
            peak_ratio=0.0,
            rms_dbfs=-100.0,
            issues=[f"AUDIO_READ_ERROR: {str(e)}"],
            quality_status="REJECT"
        )


def _analyze_16bit_pcm(
    wf: wave.Wave_read,
    total_frames: int,
    channels: int,
    sample_rate: int
) -> Tuple[float, float, float, float, float, float, float, Optional[float], float, bool]:
    """Calculate peak ratio, RMS dBFS, global/local clipping, speech/silence ratios, noise floor, SNR, and DC offset."""
    if total_frames <= 0 or sample_rate <= 0:
        return 0.0, -100.0, 0.0, 0.0, 0.0, 1.0, -100.0, None, 0.0, False

    wf.setpos(0)
    raw_bytes = wf.readframes(total_frames)
    bytes_per_frame = channels * 2
    frames_read = len(raw_bytes) // bytes_per_frame
    is_truncated = (frames_read < total_frames)

    total_samples = len(raw_bytes) // 2
    if total_samples == 0:
        return 0.0, -100.0, 0.0, 0.0, 0.0, 1.0, -100.0, None, 0.0, is_truncated

    # Unpack samples
    fmt = f"<{total_samples}h"
    samples = struct.unpack(fmt, raw_bytes[:total_samples * 2])

    # Convert to mono stream if stereo for metric calculation
    if channels > 1:
        mono_samples = [
            (samples[i] + samples[i + 1]) // 2
            for i in range(0, total_samples, channels)
        ]
    else:
        mono_samples = list(samples)

    n_mono = len(mono_samples)

    # 1. Peak, RMS, Global Clipping, DC Offset
    peak_val = 0
    sum_squares = 0.0
    sum_raw = 0.0
    clipped_count = 0

    for s in mono_samples:
        abs_s = abs(s)
        if abs_s > peak_val:
            peak_val = abs_s
        if abs_s >= CLIPPED_SAMPLE_THRESHOLD:
            clipped_count += 1
        sum_squares += float(s) * float(s)
        sum_raw += float(s)

    peak_ratio = min(1.0, peak_val / 32768.0)
    mean_square = sum_squares / n_mono
    rms = math.sqrt(mean_square)
    rms_dbfs = 20.0 * math.log10(rms / 32768.0) if rms > 1e-6 else -100.0
    global_clipping_ratio = clipped_count / float(n_mono)
    dc_offset = abs(sum_raw / (float(n_mono) * 32768.0))

    # 2. Windowed Local Clipping (200ms window, 100ms hop)
    win_size = max(1, int(sample_rate * 0.200))
    win_hop = max(1, int(sample_rate * 0.100))
    max_local_clipping = 0.0

    for start_idx in range(0, n_mono, win_hop):
        chunk = mono_samples[start_idx:start_idx + win_size]
        if not chunk:
            continue
        c_clipped = sum(1 for s in chunk if abs(s) >= CLIPPED_SAMPLE_THRESHOLD)
        loc_ratio = c_clipped / float(len(chunk))
        if loc_ratio > max_local_clipping:
            max_local_clipping = loc_ratio

    # 3. Frame-based Speech/Silence & SNR Estimation
    frame_len = max(1, int(sample_rate * 0.025))  # 25ms
    frame_hop = max(1, int(sample_rate * 0.010))  # 10ms
    frame_dbfs_list: List[float] = []

    for f_start in range(0, n_mono - frame_len + 1, frame_hop):
        f_chunk = mono_samples[f_start:f_start + frame_len]
        f_sum_sq = sum(float(x) * float(x) for x in f_chunk)
        f_rms = math.sqrt(f_sum_sq / float(frame_len))
        f_dbfs = 20.0 * math.log10(f_rms / 32768.0) if f_rms > 1e-6 else -100.0
        frame_dbfs_list.append(f_dbfs)

    if len(frame_dbfs_list) < 5:
        speech_ratio = 1.0 if rms_dbfs > SILENCE_RMS_DBFS_THRESHOLD else 0.0
        silence_ratio = 1.0 - speech_ratio
        noise_floor_dbfs = max(-100.0, rms_dbfs - 20.0)
        estimated_snr_db = None
    else:
        sorted_dbfs = sorted(frame_dbfs_list)
        n_frames = len(sorted_dbfs)

        # 10th percentile for noise floor
        p10_idx = int(0.10 * n_frames)
        noise_floor_dbfs = sorted_dbfs[p10_idx]

        # 90th percentile for active speech level
        p90_idx = int(0.90 * n_frames)
        speech_peak_dbfs = sorted_dbfs[p90_idx]

        # Adaptive speech detection threshold:
        dynamic_range = speech_peak_dbfs - noise_floor_dbfs
        if dynamic_range >= 3.0:
            # Modulated signal (speech): SNR is the difference between active speech (p90) and noise floor (p10)
            speech_thresh = max(noise_floor_dbfs + 3.0, -50.0)
            speech_frames = sum(1 for f_db in frame_dbfs_list if f_db >= speech_thresh)
            speech_ratio = speech_frames / float(n_frames)
            silence_ratio = 1.0 - speech_ratio
            estimated_snr_db = max(0.0, round(dynamic_range, 2))
        else:
            # Flat energy signal across frames
            if rms_dbfs > -25.0:
                # Continuous loud signal (e.g. test tone)
                speech_ratio = 1.0
                silence_ratio = 0.0
                estimated_snr_db = max(0.0, round(speech_peak_dbfs - (-90.0), 2))
            else:
                # Flat ambient noise or silence
                speech_ratio = 0.0
                silence_ratio = 1.0
                estimated_snr_db = 0.0


    return (
        peak_ratio,
        max(-100.0, rms_dbfs),
        global_clipping_ratio,
        max_local_clipping,
        speech_ratio,
        silence_ratio,
        noise_floor_dbfs,
        estimated_snr_db,
        dc_offset,
        is_truncated
    )