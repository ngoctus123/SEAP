"""Unit tests for SEAP Contextual Voice Decision (CVD) Audio Quality Gatekeeper."""

import unittest
import os
import tempfile
import wave
import struct
import math
import sys
from pathlib import Path

# Bootstrap sys.path for direct test execution
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from seap.voice.quality import (
    analyze_audio_file,
    analyze_audio_bytes,
    evaluate_audio_quality,
    LOCAL_CLIPPING_WARN_GATE,
    LOCAL_CLIPPING_SEVERE_GATE,
    SEVERE_CLIPPING_GATE,
    MODERATE_CLIPPING_GATE
)
from seap.audio.canonicalize import canonicalize_audio


class TestCVDQuality(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create_wav(
        self,
        filename: str,
        duration_sec: float,
        sample_rate: int = 16000,
        amplitude: float = 0.5,
        clip_fraction: float = 0.0,
        dc_shift: float = 0.0,
        channels: int = 1
    ) -> str:
        filepath = os.path.join(self.temp_dir.name, filename)
        n_frames = int(duration_sec * sample_rate)
        clip_count = int(n_frames * clip_fraction)
        with wave.open(filepath, "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            frames = []
            for i in range(n_frames):
                if i < clip_count:
                    val = 32767
                else:
                    sine_val = amplitude * 32767.0 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate)
                    dc_val = dc_shift * 32767.0
                    val = int(max(-32768, min(32767, sine_val + dc_val)))
                for _ in range(channels):
                    frames.append(struct.pack("<h", val))
            wf.writeframes(b"".join(frames))
        return filepath

    def test_file_not_found(self):
        report = analyze_audio_file("non_existent_file.wav")
        self.assertFalse(report.is_valid)
        self.assertTrue(any("FILE_NOT_FOUND" in issue for issue in report.issues))
        self.assertEqual(report.sample_rate_hz, 0)
        self.assertEqual(report.channels, 0)

    def test_corrupt_header(self):
        corrupt_path = os.path.join(self.temp_dir.name, "corrupt.wav")
        with open(corrupt_path, "wb") as f:
            f.write(b"RIFF1234")
        report = analyze_audio_file(corrupt_path)
        self.assertFalse(report.is_valid)
        self.assertTrue(any("CORRUPT_HEADER" in issue for issue in report.issues))

    def test_flac_unsupported(self):
        flac_path = os.path.join(self.temp_dir.name, "sample.flac")
        with open(flac_path, "wb") as f:
            f.write(b"fLaC" + b"\x00" * 50)
        report = analyze_audio_file(flac_path)
        self.assertFalse(report.is_valid)
        self.assertTrue(any("UNSUPPORTED_FORMAT" in issue for issue in report.issues))

    def test_valid_audio(self):
        valid_path = self._create_wav("valid.wav", duration_sec=1.5, amplitude=0.6)
        report = analyze_audio_file(valid_path)
        self.assertTrue(report.is_valid)
        self.assertAlmostEqual(report.duration_sec, 1.5, places=1)
        self.assertEqual(report.sample_rate_hz, 16000)
        self.assertEqual(report.channels, 1)
        self.assertLess(report.peak_ratio, 0.99)
        self.assertGreater(report.rms_dbfs, -50.0)
        self.assertEqual(report.issues, [])

    def test_too_short_audio(self):
        short_path = self._create_wav("short.wav", duration_sec=0.2)
        report = analyze_audio_file(short_path)
        self.assertFalse(report.is_valid)
        self.assertTrue(any("TOO_SHORT" in issue for issue in report.issues))

    def test_near_silence(self):
        silent_path = self._create_wav("silent.wav", duration_sec=1.0, amplitude=0.0)
        report = analyze_audio_file(silent_path)
        self.assertFalse(report.is_valid)
        self.assertTrue(any("NEAR_SILENCE" in issue for issue in report.issues))

    def test_clipping_detection(self):
        # 5% of samples clipped (global clipping >= 5% -> REJECT)
        clip_path = self._create_wav("clipped.wav", duration_sec=1.0, amplitude=0.5, clip_fraction=0.05)
        report = analyze_audio_file(clip_path)
        self.assertTrue(any("CLIPPING_DETECTED" in issue for issue in report.issues))
        self.assertEqual(report.quality_status, "REJECT")

    def test_dc_offset_warning(self):
        # Audio with a constant DC offset of 0.12 (> 0.05 gate threshold)
        dc_path = self._create_wav("dc_offset.wav", duration_sec=1.5, amplitude=0.4, dc_shift=0.12)
        report = analyze_audio_file(dc_path)
        self.assertGreater(report.dc_offset, 0.05)
        self.assertEqual(report.quality_status, "WARN")
        self.assertTrue(any("DC_OFFSET_WARNING" in issue for issue in report.issues))

    def test_max_local_clipping_ratio_severe_rejection(self):
        # Create a 3.0-second file where overall clipping is small (< 3%),
        # but in a single 200ms window (3200 samples), 30% of frames are clipped (>= 25% LOCAL_CLIPPING_SEVERE_GATE)
        filepath = os.path.join(self.temp_dir.name, "local_burst_reject.wav")
        sample_rate = 16000
        duration_sec = 3.0
        n_frames = int(duration_sec * sample_rate)
        # Window size is 200ms = 3200 frames; clip 960 frames at frame 8000 (30% local burst)
        burst_start = 8000
        burst_len = 960
        with wave.open(filepath, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            frames = []
            for i in range(n_frames):
                if burst_start <= i < burst_start + burst_len:
                    val = 32767
                else:
                    val = int(0.4 * 32767.0 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate))
                frames.append(struct.pack("<h", val))
            wf.writeframes(b"".join(frames))

        report = analyze_audio_file(filepath)
        # Global ratio is 960 / 48000 = 2.0% (below 5% global gate)
        self.assertLess(report.global_clipping_ratio, SEVERE_CLIPPING_GATE)
        # But max local clipping ratio >= 25%
        self.assertGreaterEqual(report.max_local_clipping_ratio, LOCAL_CLIPPING_SEVERE_GATE)
        self.assertEqual(report.quality_status, "REJECT")
        self.assertTrue(any("Severe local clipping burst" in issue for issue in report.issues))

    def test_max_local_clipping_ratio_moderate_warning(self):
        # Create a 3.0-second file with local clipping between 10% and 25%
        # Window size 3200 frames (200ms); clip 480 frames (15% in window)
        filepath = os.path.join(self.temp_dir.name, "local_burst_warn.wav")
        sample_rate = 16000
        duration_sec = 3.0
        n_frames = int(duration_sec * sample_rate)
        burst_start = 8000
        burst_len = 480
        with wave.open(filepath, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            frames = []
            for i in range(n_frames):
                if burst_start <= i < burst_start + burst_len:
                    val = 32767
                else:
                    val = int(0.4 * 32767.0 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate))
                frames.append(struct.pack("<h", val))
            wf.writeframes(b"".join(frames))

        report = analyze_audio_file(filepath)
        self.assertLess(report.global_clipping_ratio, MODERATE_CLIPPING_GATE)
        self.assertGreaterEqual(report.max_local_clipping_ratio, LOCAL_CLIPPING_WARN_GATE)
        self.assertLess(report.max_local_clipping_ratio, LOCAL_CLIPPING_SEVERE_GATE)
        self.assertEqual(report.quality_status, "WARN")
        self.assertTrue(any("Local clipping burst" in issue for issue in report.issues))

    def test_stereo_wav_canonicalization_and_qa(self):
        # 2-channel stereo WAV
        stereo_path = self._create_wav("stereo.wav", duration_sec=1.5, amplitude=0.5, channels=2)
        with open(stereo_path, "rb") as f:
            raw_bytes = f.read()

        canon_res = canonicalize_audio(raw_bytes, filename="stereo.wav")
        self.assertTrue(canon_res.success)
        self.assertEqual(canon_res.provenance.source_channels, 2)
        self.assertEqual(canon_res.provenance.canonical_channels, 1)

        # QA report on downmixed canonical audio
        report = analyze_audio_bytes(canon_res.canonical_bytes, filename="stereo_downmix.wav")
        self.assertEqual(report.channels, 1)
        self.assertEqual(report.sample_rate_hz, 16000)
        self.assertEqual(report.quality_status, "PASS")

    def test_sample_rate_canonicalization(self):
        # 48 kHz mono WAV
        high_sr_path = self._create_wav("48k.wav", duration_sec=1.0, sample_rate=48000, amplitude=0.5)
        with open(high_sr_path, "rb") as f:
            raw_bytes = f.read()

        canon_res = canonicalize_audio(raw_bytes, filename="48k.wav")
        self.assertTrue(canon_res.success)
        self.assertEqual(canon_res.provenance.source_sample_rate, 48000)
        self.assertEqual(canon_res.provenance.canonical_sample_rate, 16000)

        report = analyze_audio_bytes(canon_res.canonical_bytes, filename="resampled.wav")
        self.assertEqual(report.sample_rate_hz, 16000)
        self.assertEqual(report.quality_status, "PASS")


if __name__ == "__main__":
    unittest.main()