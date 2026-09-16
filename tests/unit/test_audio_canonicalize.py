import os
import sys
import io
import wave
import struct
import hashlib
import unittest
from unittest.mock import patch, MagicMock

# Bootstrap sys.path for direct unittest discovery
TEST_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.abspath(os.path.join(TEST_DIR, "..", "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from seap.audio.canonicalize import (
    canonicalize_audio,
    resample_pcm_16bit,
    probe_audio_decoder_capabilities,
    get_ffmpeg_executable
)


def make_test_wav(channels: int, sample_rate: int, duration_sec: float, freq_hz: float = 440.0) -> bytes:
    """Create in-memory PCM 16-bit WAV with sine wave."""
    import math
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        n_frames = int(sample_rate * duration_sec)
        samples = []
        for i in range(n_frames):
            val = int(math.sin(2 * math.pi * freq_hz * i / sample_rate) * 16000)
            for _ in range(channels):
                samples.append(val)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buf.getvalue()


class TestAudioCanonicalize(unittest.TestCase):
    def test_canonicalize_clean_16k_mono(self):
        raw = make_test_wav(channels=1, sample_rate=16000, duration_sec=1.0)
        res = canonicalize_audio(raw, filename="test_16k_mono.wav")
        self.assertTrue(res.success)
        self.assertEqual(res.provenance.canonical_sample_rate, 16000)
        self.assertEqual(res.provenance.canonical_channels, 1)
        self.assertAlmostEqual(res.duration_sec, 1.0, places=2)
        self.assertEqual(res.provenance.source_sha256, hashlib.sha256(raw).hexdigest())
        self.assertEqual(res.provenance.canonical_sha256, hashlib.sha256(res.canonical_bytes).hexdigest())

    def test_canonicalize_stereo_downmix(self):
        raw = make_test_wav(channels=2, sample_rate=16000, duration_sec=1.5)
        res = canonicalize_audio(raw, filename="test_stereo.wav")
        self.assertTrue(res.success)
        self.assertEqual(res.provenance.source_channels, 2)
        self.assertEqual(res.provenance.canonical_channels, 1)
        self.assertAlmostEqual(res.duration_sec, 1.5, places=2)
        step_names = [s["name"] for s in res.provenance.processing_steps]
        self.assertIn("downmix", step_names)

    def test_canonicalize_resample_48k_to_16k(self):
        raw = make_test_wav(channels=1, sample_rate=48000, duration_sec=1.0)
        res = canonicalize_audio(raw, filename="test_48k.wav")
        self.assertTrue(res.success)
        self.assertEqual(res.provenance.source_sample_rate, 48000)
        self.assertEqual(res.provenance.canonical_sample_rate, 16000)
        self.assertAlmostEqual(res.duration_sec, 1.0, places=2)
        step_names = [s["name"] for s in res.provenance.processing_steps]
        self.assertIn("resample", step_names)

    def test_canonicalize_invalid_corrupt_bytes(self):
        corrupt = b"CORRUPT_NOT_AUDIO"
        res = canonicalize_audio(corrupt, filename="bad.wav")
        self.assertFalse(res.success)
        self.assertEqual(res.canonical_bytes, b"")
        self.assertIsNotNone(res.error_message)

    def test_probe_audio_decoder_capabilities(self):
        caps = probe_audio_decoder_capabilities()
        self.assertTrue(caps["native_wav_pcm16_supported"])
        self.assertIn("audio/wav", caps["supported_formats"])
        self.assertIn("ffmpeg_available", caps)
        self.assertIn("runtime_notice", caps)
        self.assertIn("codecs_verified", caps)
        if caps["ffmpeg_available"]:
            self.assertTrue(caps["codecs_verified"]["opus_decoder"])
            self.assertTrue(caps["codecs_verified"]["matroska_webm_demuxer"])
            self.assertIn("audio/webm", caps["supported_formats"])

    def test_canonicalize_webm_without_ffmpeg_fails_cleanly(self):
        # EBML WebM header simulation
        webm_bytes = b"\x1aE\xdf\xa3\x9fB\x86\x81\x01B\xf7\x81\x01\x42\xf2\x81\x04"
        with patch("seap.audio.canonicalize.get_ffmpeg_executable", return_value=None):
            res = canonicalize_audio(webm_bytes, filename="recording.webm")
            self.assertFalse(res.success)
            self.assertEqual(res.provenance.source_format, "audio/webm")
            self.assertIn("UNSUPPORTED_OR_UNDECODABLE_FORMAT", res.error_message)
            self.assertIn("audio/webm", res.error_message)

    def test_canonicalize_webm_with_mocked_ffmpeg_transcode(self):
        # Test external decoder path when ffmpeg is present
        webm_bytes = b"\x1aE\xdf\xa3\x9fB\x86\x81\x01B\xf7\x81\x01\x42\xf2\x81\x04"
        canonical_wav = make_test_wav(channels=1, sample_rate=16000, duration_sec=1.0)

        def mock_subprocess_run(cmd, capture_output, timeout):
            out_path = cmd[-1]
            with open(out_path, "wb") as f:
                f.write(canonical_wav)
            mock_res = MagicMock()
            mock_res.returncode = 0
            return mock_res

        with patch("seap.audio.canonicalize.get_ffmpeg_executable", return_value="/usr/bin/ffmpeg"), \
             patch("subprocess.run", side_effect=mock_subprocess_run):
            res = canonicalize_audio(webm_bytes, filename="recording.webm")
            self.assertTrue(res.success)
            self.assertEqual(res.provenance.canonical_sample_rate, 16000)
            self.assertEqual(res.provenance.canonical_channels, 1)
            self.assertEqual(res.provenance.source_format, "audio/webm")
            step_names = [s["name"] for s in res.provenance.processing_steps]
            self.assertIn("ffmpeg_decode_resample", step_names)

    def test_canonicalize_real_webm_opus_fixture_end_to_end(self):
        """P0-01: Verify real binary WebM/Opus fixture decodes with real FFmpeg process."""
        fixture_path = os.path.join(SRC_DIR, "..", "tests", "fixtures", "sample_webm_opus.webm")
        self.assertTrue(os.path.exists(fixture_path), f"Fixture missing: {fixture_path}")
        with open(fixture_path, "rb") as f:
            real_webm_bytes = f.read()

        self.assertGreater(len(real_webm_bytes), 500)
        self.assertEqual(real_webm_bytes[:4], b"\x1aE\xdf\xa3")

        res = canonicalize_audio(real_webm_bytes, filename="browser_capture.webm")
        self.assertTrue(res.success, f"Failed to canonicalize real WebM: {res.error_message}")
        self.assertEqual(res.provenance.source_format, "audio/webm")
        self.assertEqual(res.provenance.canonical_sample_rate, 16000)
        self.assertEqual(res.provenance.canonical_channels, 1)
        self.assertGreater(res.duration_sec, 0.5)
        self.assertLess(res.duration_sec, 1.5)
        self.assertGreater(len(res.canonical_bytes), 10000)

        # Validate resulting WAV header and content
        with wave.open(io.BytesIO(res.canonical_bytes), "rb") as wf:
            self.assertEqual(wf.getframerate(), 16000)
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            n_frames = wf.getnframes()
            self.assertGreater(n_frames, 8000)

    def test_canonicalize_source_format_truth_ignores_spoofed_filename_extension(self):
        """P1-04: Magic-byte truth takes precedence over client declared filename extension."""
        fixture_path = os.path.join(SRC_DIR, "..", "tests", "fixtures", "sample_webm_opus.webm")
        with open(fixture_path, "rb") as f:
            real_webm_bytes = f.read()

        # Spoof extension as .wav
        res = canonicalize_audio(real_webm_bytes, filename="spoofed_as_wav.wav")
        self.assertTrue(res.success)
        # Source format MUST be detected magic-byte format audio/webm, NOT wav
        self.assertEqual(res.provenance.source_format, "audio/webm")
        self.assertNotEqual(res.provenance.source_format, "wav")

    def test_real_webm_opus_supported_runtime(self):
        """Run 04 test 11: real_webm_opus_supported_runtime: verifies execution on supported Python 3.11 with FFmpeg WebM/Opus."""
        # 1. Assert runtime contract (Python >=3.11,<3.12)
        self.assertEqual(sys.version_info[:2], (3, 11), f"Must run on Python 3.11.x, currently {sys.version}")

        # 2. Probe capabilities
        caps = probe_audio_decoder_capabilities()
        self.assertTrue(caps["ffmpeg_available"], "FFmpeg must be available in supported acceptance runtime")
        self.assertTrue(caps["codecs_verified"]["opus_decoder"], "Opus decoder must be verified")
        self.assertTrue(caps["codecs_verified"]["matroska_webm_demuxer"], "Matroska/WebM demuxer must be verified")

        # 3. Decode real fixture
        fixture_path = os.path.join(SRC_DIR, "..", "tests", "fixtures", "sample_webm_opus.webm")
        with open(fixture_path, "rb") as f:
            real_webm_bytes = f.read()

        res = canonicalize_audio(real_webm_bytes, filename="browser_capture.webm")
        self.assertTrue(res.success)
        self.assertEqual(res.provenance.source_format, "audio/webm")
        self.assertEqual(res.provenance.canonical_sample_rate, 16000)
        self.assertEqual(res.provenance.canonical_channels, 1)
        self.assertGreater(res.duration_sec, 0.5)

    def test_native_48k_resampling_engine_semantics(self):
        """Run 04 test 12: native_48k_resampling_engine_semantics: prefers FFmpeg swresample with anti-aliasing and falls back to python linear interpolation."""
        wav_48k = make_test_wav(channels=1, sample_rate=48000, duration_sec=0.5)

        # 1. Preferred path: FFmpeg available
        ffmpeg_bin = get_ffmpeg_executable()
        if ffmpeg_bin:
            res_ffmpeg = canonicalize_audio(wav_48k, filename="test_48k.wav")
            self.assertTrue(res_ffmpeg.success)
            self.assertEqual(res_ffmpeg.provenance.canonical_sample_rate, 16000)
            resample_steps = [s for s in res_ffmpeg.provenance.processing_steps if s.get("name") == "resample"]
            self.assertEqual(len(resample_steps), 1)
            step = resample_steps[0]
            self.assertEqual(step["engine"], "ffmpeg_swresample")
            self.assertTrue(step["anti_aliasing"])
            self.assertEqual(step["from_sample_rate"], 48000)
            self.assertEqual(step["to_sample_rate"], 16000)

        # 2. Fallback path: FFmpeg unavailable
        with patch("seap.audio.canonicalize.get_ffmpeg_executable", return_value=None):
            res_fallback = canonicalize_audio(wav_48k, filename="test_48k.wav")
            self.assertTrue(res_fallback.success)
            self.assertEqual(res_fallback.provenance.canonical_sample_rate, 16000)
            resample_steps = [s for s in res_fallback.provenance.processing_steps if s.get("name") == "resample"]
            self.assertEqual(len(resample_steps), 1)
            step = resample_steps[0]
            self.assertEqual(step["engine"], "python_linear_interpolation")
            self.assertFalse(step["anti_aliasing"])
            self.assertEqual(step["from_sample_rate"], 48000)
            self.assertEqual(step["to_sample_rate"], 16000)


if __name__ == "__main__":
    unittest.main()
