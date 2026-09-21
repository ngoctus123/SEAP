"""SEAP Audio Canonicalization & Provenance Engine.

Converts input audio into canonical ASR derivative (16 kHz, mono, 16-bit PCM WAV)
while strictly preserving original audio immutable and tracking complete cryptographic
and processing provenance.
"""

from __future__ import annotations
import io
import math
import wave
import struct
import hashlib
import subprocess
import shutil
import tempfile
import os
from typing import Optional, List, Dict, Any, Tuple
from dataclasses import dataclass, field
from seap.voice.contracts import AudioProvenance

PROCESSOR_REVISION = "1.0.0"
CANONICAL_SAMPLE_RATE = 16000
CANONICAL_CHANNELS = 1
CANONICAL_BIT_DEPTH = 16
CANONICAL_FORMAT = "audio/wav;rate=16000;channels=1;bits=16"


@dataclass(frozen=True)
class CanonicalAudioResult:
    """Outcome of canonicalization process."""
    success: bool
    canonical_bytes: bytes
    provenance: AudioProvenance
    duration_sec: float
    error_message: Optional[str] = None


def validate_canonical_wav(audio_bytes: bytes) -> None:
    """Validate that audio_bytes strictly adheres to SEAP Canonical WAV specifications:
    - Container: RIFF
    - Format: WAVE
    - Compression: PCM (uncompressed, comptype == 'NONE')
    - Channels: 1 (mono)
    - Sample Width: 2 bytes (16-bit PCM)
    - Sample Rate: 16000 Hz
    
    Raises:
        ValueError: If audio_bytes is not a valid SEAP canonical WAV.
    """
    if not isinstance(audio_bytes, (bytes, bytearray)):
        raise ValueError(f"Canonical audio must be bytes, got {type(audio_bytes).__name__}")
    if len(audio_bytes) < 44:
        raise ValueError(f"Canonical audio bytes too small for WAV header: {len(audio_bytes)} bytes (minimum 44)")
    if audio_bytes[:4] != b"RIFF" or audio_bytes[8:12] != b"WAVE":
        raise ValueError("Canonical audio must start with RIFF header and WAVE container format")

    try:
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            channels = wf.getnchannels()
            width = wf.getsampwidth()
            framerate = wf.getframerate()
            comptype = wf.getcomptype()
    except Exception as e:
        raise ValueError(f"Canonical audio could not be parsed as valid WAV: {e}") from e

    if comptype != "NONE":
        raise ValueError(f"Canonical audio must be uncompressed PCM (comptype 'NONE'), got '{comptype}'")
    if channels != 1:
        raise ValueError(f"Canonical audio must be mono (1 channel), got {channels} channels")
    if width != 2:
        raise ValueError(f"Canonical audio must be 16-bit PCM (sample width 2 bytes), got width {width} bytes ({width * 8}-bit)")
    if framerate != 16000:
        raise ValueError(f"Canonical audio must have sample rate 16000 Hz, got {framerate} Hz")


def is_canonical_seap_wav(audio_bytes: bytes) -> bool:
    """Check whether audio_bytes conforms strictly to SEAP Canonical WAV specification."""
    try:
        validate_canonical_wav(audio_bytes)
        return True
    except Exception:
        return False


def get_ffmpeg_executable() -> Optional[str]:
    """Find a usable ffmpeg executable from env var, imageio_ffmpeg, or PATH."""
    env_path = os.environ.get("FFMPEG_PATH")
    if env_path and os.path.isfile(env_path):
        return env_path

    # Try imageio_ffmpeg if available
    try:
        import imageio_ffmpeg
        img_ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        if img_ffmpeg and os.path.isfile(img_ffmpeg):
            return img_ffmpeg
    except Exception:
        pass

    bin_path = shutil.which("ffmpeg")
    if bin_path:
        return bin_path
    return None


def resample_pcm_16bit(
    samples: List[int],
    from_rate: int,
    to_rate: int
) -> List[int]:
    """Resample 16-bit signed integer mono samples using linear interpolation.
    
    NOTE: This is an unfiltered linear interpolation fallback without anti-aliasing
    low-pass filtering (non-band-limited). Prone to aliasing on high-frequency
    content when downsampling (e.g., 48kHz -> 16kHz).
    """
    if from_rate == to_rate or not samples:
        return samples

    num_input = len(samples)
    duration = num_input / float(from_rate)
    num_output = int(round(duration * to_rate))
    if num_output == 0:
        return []

    resampled: List[int] = []
    ratio = from_rate / float(to_rate)

    for i in range(num_output):
        src_pos = i * ratio
        idx = int(src_pos)
        frac = src_pos - idx

        if idx >= num_input - 1:
            val = samples[-1]
        else:
            s0 = samples[idx]
            s1 = samples[idx + 1]
            val = int(round((1.0 - frac) * s0 + frac * s1))

        # Clamp to int16 bounds
        val = max(-32768, min(32767, val))
        resampled.append(val)

    return resampled


def probe_audio_decoder_capabilities() -> Dict[str, Any]:
    """Probe runtime environment for native and external audio decoding capabilities.
    
    Actively probes the FFmpeg executable for supported codecs and demuxers
    rather than merely checking binary existence.
    """
    ffmpeg_bin = get_ffmpeg_executable()
    has_ffmpeg = bool(ffmpeg_bin)

    opus_supported = False
    webm_supported = False
    aac_supported = False
    mp3_supported = False
    flac_supported = False

    if has_ffmpeg:
        try:
            dec_proc = subprocess.run([ffmpeg_bin, "-decoders"], capture_output=True, text=True, timeout=5)
            dec_out = dec_proc.stdout.lower() if dec_proc.returncode == 0 else ""

            demux_proc = subprocess.run([ffmpeg_bin, "-demuxers"], capture_output=True, text=True, timeout=5)
            demux_out = demux_proc.stdout.lower() if demux_proc.returncode == 0 else ""

            opus_supported = "opus" in dec_out
            webm_supported = "matroska" in demux_out or "webm" in demux_out
            aac_supported = "aac" in dec_out
            mp3_supported = "mp3" in dec_out
            flac_supported = "flac" in dec_out
        except Exception:
            has_ffmpeg = False

    supported_formats = ["audio/wav", "audio/x-wav"]
    if has_ffmpeg:
        if opus_supported and webm_supported:
            supported_formats.extend(["audio/webm", "audio/webm;codecs=opus"])
        if opus_supported:
            supported_formats.extend(["audio/ogg", "audio/ogg;codecs=opus"])
        if aac_supported:
            supported_formats.extend(["audio/mp4", "audio/x-m4a"])
        if mp3_supported:
            supported_formats.append("audio/mpeg")
        if flac_supported:
            supported_formats.append("audio/flac")

    return {
        "native_wav_pcm16_supported": True,
        "ffmpeg_available": has_ffmpeg,
        "ffmpeg_path": ffmpeg_bin if has_ffmpeg else None,
        "supported_formats": supported_formats,
        "external_transcoding_engine": "ffmpeg" if has_ffmpeg else None,
        "codecs_verified": {
            "opus_decoder": opus_supported,
            "matroska_webm_demuxer": webm_supported,
            "aac_decoder": aac_supported,
            "mp3_decoder": mp3_supported,
            "flac_decoder": flac_supported
        },
        "runtime_notice": (
            "FFmpeg verified: active probe confirmed WebM/Opus and container decoding support"
            if (has_ffmpeg and opus_supported and webm_supported)
            else "FFmpeg not detected or codec support incomplete: pipeline accepts 16-bit PCM WAV natively."
        )
    }


def canonicalize_audio(
    raw_bytes: bytes,
    filename: str = "audio.wav",
    target_sr: int = CANONICAL_SAMPLE_RATE,
    target_channels: int = CANONICAL_CHANNELS
) -> CanonicalAudioResult:
    """Convert raw input audio bytes into canonical 16kHz mono 16-bit PCM WAV with full provenance."""
    source_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    steps: List[Dict[str, Any]] = []

    if len(raw_bytes) < 12:
        return CanonicalAudioResult(
            success=False,
            canonical_bytes=b"",
            provenance=AudioProvenance(
                source_sha256=source_sha256,
                canonical_sha256="",
                source_format="unknown",
                canonical_format=CANONICAL_FORMAT,
                source_sample_rate=0,
                canonical_sample_rate=target_sr,
                source_channels=0,
                canonical_channels=target_channels,
                processor_revision=PROCESSOR_REVISION,
                processing_steps=[]
            ),
            duration_sec=0.0,
            error_message="INPUT_TOO_SMALL: Input audio is fewer than 12 bytes"
        )

    # Detect container format by magic header
    if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WAVE":
        source_format = "audio/wav"
        is_riff_wav = True
    elif raw_bytes[:4] == b"\x1aE\xdf\xa3":
        source_format = "audio/webm"
        is_riff_wav = False
    elif raw_bytes[:4] == b"OggS":
        source_format = "audio/ogg"
        is_riff_wav = False
    elif len(raw_bytes) >= 8 and raw_bytes[4:8] == b"ftyp":
        source_format = "audio/mp4"
        is_riff_wav = False
    elif raw_bytes[:4] == b"fLaC":
        source_format = "audio/flac"
        is_riff_wav = False
    else:
        source_format = "audio/unknown"
        is_riff_wav = False

    # Attempt native WAV decoding first
    if is_riff_wav:
        try:
            with wave.open(io.BytesIO(raw_bytes), "rb") as wf:
                in_channels = wf.getnchannels()
                in_width = wf.getsampwidth()
                in_sr = wf.getframerate()
                n_frames = wf.getnframes()
                raw_pcm = wf.readframes(n_frames)

            steps.append({
                "name": "decode",
                "format": "audio/wav",
                "channels": in_channels,
                "sample_rate": in_sr,
                "bit_depth": in_width * 8
            })

            # Check 16-bit PCM (width == 2)
            if in_width == 2:
                num_samples = len(raw_pcm) // 2
                all_samples = struct.unpack(f"<{num_samples}h", raw_pcm[:num_samples * 2])
            elif in_width == 1:
                # 8-bit unsigned PCM: convert to 16-bit signed
                all_samples = [(int(b) - 128) * 256 for b in raw_pcm]
                steps.append({"name": "bit_depth_conversion", "from_bits": 8, "to_bits": 16})
            else:
                return CanonicalAudioResult(
                    success=False,
                    canonical_bytes=b"",
                    provenance=AudioProvenance(
                        source_sha256=source_sha256,
                        canonical_sha256="",
                        source_format="audio/wav",
                        canonical_format=CANONICAL_FORMAT,
                        source_sample_rate=in_sr,
                        canonical_sample_rate=target_sr,
                        source_channels=in_channels,
                        canonical_channels=target_channels,
                        processor_revision=PROCESSOR_REVISION,
                        processing_steps=steps
                    ),
                    duration_sec=0.0,
                    error_message=f"UNSUPPORTED_SAMPLE_WIDTH: Width {in_width} bytes ({in_width * 8}-bit) not supported directly"
                )

            # Downmix channels to mono if needed
            if in_channels > 1:
                mono_samples: List[int] = []
                for frame_idx in range(0, len(all_samples), in_channels):
                    frame_ch = all_samples[frame_idx:frame_idx + in_channels]
                    avg_sample = int(round(sum(frame_ch) / float(len(frame_ch))))
                    mono_samples.append(max(-32768, min(32767, avg_sample)))
                steps.append({
                    "name": "downmix",
                    "from_channels": in_channels,
                    "to_channels": 1
                })
            else:
                mono_samples = list(all_samples)

            # Resample to target sample rate (16,000 Hz) if needed
            if in_sr != target_sr:
                ffmpeg_bin = get_ffmpeg_executable()
                resampled_via_ffmpeg = False
                if ffmpeg_bin:
                    try:
                        # Preferred high-fidelity path: Use FFmpeg swresample (band-limited polyphase sinc with anti-aliasing)
                        tmp_wav_bytes = io.BytesIO()
                        with wave.open(tmp_wav_bytes, "wb") as twf:
                            twf.setnchannels(1)
                            twf.setsampwidth(2)
                            twf.setframerate(in_sr)
                            twf.writeframes(struct.pack(f"<{len(mono_samples)}h", *mono_samples))

                        with tempfile.TemporaryDirectory(prefix="seap_resample_") as r_dir:
                            in_r_path = os.path.join(r_dir, "input.wav")
                            out_r_path = os.path.join(r_dir, "resampled.wav")
                            with open(in_r_path, "wb") as rf:
                                rf.write(tmp_wav_bytes.getvalue())

                            cmd = [
                                ffmpeg_bin,
                                "-y",
                                "-v", "error",
                                "-i", in_r_path,
                                "-ar", str(target_sr),
                                "-ac", "1",
                                "-f", "wav",
                                "-c:a", "pcm_s16le",
                                out_r_path
                            ]
                            proc = subprocess.run(cmd, capture_output=True, timeout=10)
                            if proc.returncode == 0 and os.path.exists(out_r_path):
                                with wave.open(out_r_path, "rb") as r_wf:
                                    resampled_pcm = r_wf.readframes(r_wf.getnframes())
                                    num_s = len(resampled_pcm) // 2
                                    mono_samples = list(struct.unpack(f"<{num_s}h", resampled_pcm[:num_s * 2]))
                                steps.append({
                                    "name": "resample",
                                    "engine": "ffmpeg_swresample",
                                    "anti_aliasing": True,
                                    "from_sample_rate": in_sr,
                                    "to_sample_rate": target_sr
                                })
                                resampled_via_ffmpeg = True
                    except Exception:
                        resampled_via_ffmpeg = False

                if not resampled_via_ffmpeg:
                    # FFmpeg unavailable or failed: pure-Python linear interpolation fallback
                    mono_samples = resample_pcm_16bit(mono_samples, in_sr, target_sr)
                    steps.append({
                        "name": "resample",
                        "engine": "python_linear_interpolation",
                        "anti_aliasing": False,
                        "from_sample_rate": in_sr,
                        "to_sample_rate": target_sr
                    })

            # Pack canonical 16-bit PCM WAV
            out_buf = io.BytesIO()
            with wave.open(out_buf, "wb") as out_wf:
                out_wf.setnchannels(target_channels)
                out_wf.setsampwidth(2)
                out_wf.setframerate(target_sr)
                pcm_bytes = struct.pack(f"<{len(mono_samples)}h", *mono_samples)
                out_wf.writeframes(pcm_bytes)

            canonical_bytes = out_buf.getvalue()
            canonical_sha256 = hashlib.sha256(canonical_bytes).hexdigest()
            duration_sec = len(mono_samples) / float(target_sr)

            provenance = AudioProvenance(
                source_sha256=source_sha256,
                canonical_sha256=canonical_sha256,
                source_format="audio/wav",
                canonical_format=CANONICAL_FORMAT,
                source_sample_rate=in_sr,
                canonical_sample_rate=target_sr,
                source_channels=in_channels,
                canonical_channels=target_channels,
                processor_revision=PROCESSOR_REVISION,
                processing_steps=steps
            )

            return CanonicalAudioResult(
                success=True,
                canonical_bytes=canonical_bytes,
                provenance=provenance,
                duration_sec=duration_sec
            )

        except wave.Error as e:
            # Fallback to external decoder below
            pass

    # External decoder fallback (ffmpeg) for webm, ogg, mp4, corrupt WAV containers
    ffmpeg_bin = get_ffmpeg_executable()
    if ffmpeg_bin:
        try:
            with tempfile.TemporaryDirectory(prefix="seap_canonical_") as tmp_dir:
                ext = os.path.splitext(filename)[1] or ".bin"
                in_path = os.path.join(tmp_dir, f"input{ext}")
                out_path = os.path.join(tmp_dir, "canonical.wav")

                with open(in_path, "wb") as f:
                    f.write(raw_bytes)

                cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-v", "error",
                    "-i", in_path,
                    "-ar", str(target_sr),
                    "-ac", str(target_channels),
                    "-f", "wav",
                    "-c:a", "pcm_s16le",
                    out_path
                ]
                proc = subprocess.run(cmd, capture_output=True, timeout=10)
                if proc.returncode == 0 and os.path.exists(out_path):
                    with open(out_path, "rb") as out_f:
                        canonical_bytes = out_f.read()

                    canonical_sha256 = hashlib.sha256(canonical_bytes).hexdigest()
                    with wave.open(out_path, "rb") as wf:
                        duration_sec = wf.getnframes() / float(wf.getframerate())

                    steps.append({
                        "name": "ffmpeg_decode_resample",
                        "engine": "ffmpeg",
                        "declared_filename": filename,
                        "declared_extension": ext.lstrip("."),
                        "detected_source_format": source_format,
                        "target_sample_rate": target_sr,
                        "target_channels": target_channels
                    })

                    provenance = AudioProvenance(
                        source_sha256=source_sha256,
                        canonical_sha256=canonical_sha256,
                        source_format=source_format,
                        canonical_format=CANONICAL_FORMAT,
                        source_sample_rate=0,  # container-inferred
                        canonical_sample_rate=target_sr,
                        source_channels=0,
                        canonical_channels=target_channels,
                        processor_revision=PROCESSOR_REVISION,
                        processing_steps=steps
                    )
                    return CanonicalAudioResult(
                        success=True,
                        canonical_bytes=canonical_bytes,
                        provenance=provenance,
                        duration_sec=duration_sec
                    )
                else:
                    err_msg = proc.stderr.decode("utf-8", errors="replace").strip()
                    return CanonicalAudioResult(
                        success=False,
                        canonical_bytes=b"",
                        provenance=AudioProvenance(
                            source_sha256=source_sha256,
                            canonical_sha256="",
                            source_format=source_format,
                            canonical_format=CANONICAL_FORMAT,
                            source_sample_rate=0,
                            canonical_sample_rate=target_sr,
                            source_channels=0,
                            canonical_channels=target_channels,
                            processor_revision=PROCESSOR_REVISION,
                            processing_steps=steps
                        ),
                        duration_sec=0.0,
                        error_message=f"DECODE_ERROR: ffmpeg transcoding failed (returncode {proc.returncode}): {err_msg[:200]}"
                    )
        except Exception as e:
            return CanonicalAudioResult(
                success=False,
                canonical_bytes=b"",
                provenance=AudioProvenance(
                    source_sha256=source_sha256,
                    canonical_sha256="",
                    source_format=source_format,
                    canonical_format=CANONICAL_FORMAT,
                    source_sample_rate=0,
                    canonical_sample_rate=target_sr,
                    source_channels=0,
                    canonical_channels=target_channels,
                    processor_revision=PROCESSOR_REVISION,
                    processing_steps=steps
                ),
                duration_sec=0.0,
                error_message=f"DECODE_ERROR: ffmpeg transcoding failed: {e}"
            )

    return CanonicalAudioResult(
        success=False,
        canonical_bytes=b"",
        provenance=AudioProvenance(
            source_sha256=source_sha256,
            canonical_sha256="",
            source_format=source_format,
            canonical_format=CANONICAL_FORMAT,
            source_sample_rate=0,
            canonical_sample_rate=target_sr,
            source_channels=0,
            canonical_channels=target_channels,
            processor_revision=PROCESSOR_REVISION,
            processing_steps=steps
        ),
        duration_sec=0.0,
        error_message=f"UNSUPPORTED_OR_UNDECODABLE_FORMAT: Audio format '{source_format}' is not valid 16-bit PCM WAV and no ffmpeg decoder is available in runtime."
    )
