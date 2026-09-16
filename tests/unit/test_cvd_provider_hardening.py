"""Unit tests for SEAP CVD Provider Contract Hardening and Quality Gate V2.

Verifies:
1. Extraction of ASRSegmentEvidence without requiring word.probability.
2. Segment-level anomaly detection (avg_logprob < -1.0, compression_ratio > 2.4, no_speech_prob > 0.6).
3. Coordinate transformation between CROP_LOCAL and UTTERANCE_GLOBAL with zero drift.
4. Challenger consistency guards against empty or contradictory challenger responses.
5. Audio QA Gatekeeper integration with zero downstream adapter calls on rejection.
"""

import unittest
from unittest.mock import MagicMock, patch
import math
import wave
import struct
import io
import json
import tempfile
import os
import sys
import threading
import time
import urllib.error
from pathlib import Path
from typing import List, Dict, Any

# Bootstrap sys.path for direct test execution
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from seap.voice.contracts import (
    CVDInput,
    CVDWordSpan,
    ASRSegmentEvidence,
    TimestampCoordinate,
    convert_timestamp_coordinate,
    shift_word_coordinates,
    UncertaintyType,
    DecisionStatus,
    PipelineStatus
)
from seap.voice.groq_adapter import GroqAdapter, parse_words_from_groq, parse_segments_from_groq
from seap.voice.uncertainty import detect_uncertainty_spans
from seap.voice.runner import CVDRunner
from seap.audio.canonicalize import canonicalize_audio
from seap.voice.quality import analyze_audio_bytes, analyze_audio_file


class TestCVDProviderContracts(unittest.TestCase):
    def test_parse_segments_from_groq(self):
        sample_response = {
            "text": "Xin chào các bạn",
            "segments": [
                {
                    "id": 0,
                    "seek": 0,
                    "start": 0.0,
                    "end": 1.5,
                    "text": "Xin chào các bạn",
                    "avg_logprob": -0.25,
                    "no_speech_prob": 0.02,
                    "compression_ratio": 1.15,
                    "temperature": 0.0
                }
            ]
        }
        segments = parse_segments_from_groq(sample_response)
        self.assertEqual(len(segments), 1)
        seg = segments[0]
        self.assertEqual(seg.id, 0)
        self.assertAlmostEqual(seg.start_sec, 0.0)
        self.assertAlmostEqual(seg.end_sec, 1.5)
        self.assertEqual(seg.text, "Xin chào các bạn")
        self.assertAlmostEqual(seg.avg_logprob, -0.25)
        self.assertAlmostEqual(seg.no_speech_prob, 0.02)
        self.assertAlmostEqual(seg.compression_ratio, 1.15)
        self.assertAlmostEqual(seg.temperature, 0.0)

    def test_parse_segments_missing_optional_fields(self):
        sample_response = {
            "segments": [
                {
                    "id": 1,
                    "start": 1.5,
                    "end": 3.0,
                    "text": "Đoạn tiếp theo"
                }
            ]
        }
        segments = parse_segments_from_groq(sample_response)
        self.assertEqual(len(segments), 1)
        self.assertIsNone(segments[0].avg_logprob)
        self.assertIsNone(segments[0].no_speech_prob)
        self.assertIsNone(segments[0].compression_ratio)

    def test_parse_words_missing_probability(self):
        sample_response = {
            "words": [
                {"word": "xin", "start": 0.0, "end": 0.5},
                {"word": "chào", "start": 0.5, "end": 1.0, "probability": None}
            ]
        }
        words = parse_words_from_groq(sample_response)
        self.assertEqual(len(words), 2)
        self.assertIsNone(words[0].confidence)
        self.assertIsNone(words[1].confidence)


class TestSegmentAnomalyUncertainty(unittest.TestCase):
    def setUp(self):
        self.words = [
            CVDWordSpan(word="hệ", start_sec=0.0, end_sec=0.4, confidence=0.95),
            CVDWordSpan(word="thống", start_sec=0.4, end_sec=0.8, confidence=0.95),
            CVDWordSpan(word="phát", start_sec=0.8, end_sec=1.2, confidence=0.95),
            CVDWordSpan(word="triển", start_sec=1.2, end_sec=1.6, confidence=0.95)
        ]

    def test_segment_low_logprob_anomaly(self):
        segments = [
            ASRSegmentEvidence(
                id=0,
                start_sec=0.8,
                end_sec=1.6,
                text="phát triển",
                avg_logprob=-1.35,
                no_speech_prob=0.01,
                compression_ratio=1.2
            )
        ]
        spans = detect_uncertainty_spans(self.words, language="vi", segments=segments)
        self.assertTrue(any(s.uncertainty_type == UncertaintyType.SEGMENT_ANOMALY for s in spans))
        anom_spans = [s for s in spans if s.uncertainty_type == UncertaintyType.SEGMENT_ANOMALY]
        anom_words = [s.baseline_text for s in anom_spans]
        self.assertIn("phát", anom_words)
        self.assertIn("triển", anom_words)

    def test_segment_high_compression_ratio_anomaly(self):
        segments = [
            ASRSegmentEvidence(
                id=0,
                start_sec=0.0,
                end_sec=0.8,
                text="hệ thống",
                avg_logprob=-0.2,
                no_speech_prob=0.01,
                compression_ratio=2.85
            )
        ]
        spans = detect_uncertainty_spans(self.words, language="vi", segments=segments)
        anom_spans = [s for s in spans if s.uncertainty_type == UncertaintyType.SEGMENT_ANOMALY]
        self.assertTrue(len(anom_spans) >= 1)
        self.assertEqual(anom_spans[0].baseline_text, "hệ")

    def test_segment_high_no_speech_prob_anomaly(self):
        segments = [
            ASRSegmentEvidence(
                id=0,
                start_sec=0.0,
                end_sec=0.8,
                text="hệ thống",
                avg_logprob=-0.2,
                no_speech_prob=0.85,
                compression_ratio=1.1
            )
        ]
        spans = detect_uncertainty_spans(self.words, language="vi", segments=segments)
        anom_spans = [s for s in spans if s.uncertainty_type == UncertaintyType.SEGMENT_ANOMALY]
        self.assertTrue(len(anom_spans) >= 1)

    def test_normal_segment_no_anomaly(self):
        segments = [
            ASRSegmentEvidence(
                id=0,
                start_sec=0.0,
                end_sec=1.6,
                text="hệ thống phát triển",
                avg_logprob=-0.18,
                no_speech_prob=0.005,
                compression_ratio=1.1
            )
        ]
        spans = detect_uncertainty_spans(self.words, language="vi", segments=segments)
        anom_spans = [s for s in spans if s.uncertainty_type == UncertaintyType.SEGMENT_ANOMALY]
        self.assertEqual(len(anom_spans), 0)


class TestTimestampCoordinateConversion(unittest.TestCase):
    def test_local_to_global_conversion(self):
        global_ts = convert_timestamp_coordinate(
            timestamp_sec=0.65,
            crop_offset_sec=3.20,
            from_coord=TimestampCoordinate.CROP_LOCAL,
            to_coord=TimestampCoordinate.UTTERANCE_GLOBAL
        )
        self.assertAlmostEqual(global_ts, 3.85, places=4)

    def test_global_to_local_conversion(self):
        local_ts = convert_timestamp_coordinate(
            timestamp_sec=4.50,
            crop_offset_sec=2.10,
            from_coord=TimestampCoordinate.UTTERANCE_GLOBAL,
            to_coord=TimestampCoordinate.CROP_LOCAL
        )
        self.assertAlmostEqual(local_ts, 2.40, places=4)

    def test_out_of_bounds_coordinate_fails_closed(self):
        # Coordinates preceding the crop window by more than tolerance must raise ValueError, not silently clamp
        with self.assertRaises(ValueError):
            convert_timestamp_coordinate(
                timestamp_sec=1.0,
                crop_offset_sec=2.5,
                from_coord=TimestampCoordinate.UTTERANCE_GLOBAL,
                to_coord=TimestampCoordinate.CROP_LOCAL
            )

    def test_shift_word_coordinates(self):
        words = [
            CVDWordSpan(word="thử", start_sec=0.1, end_sec=0.4),
            CVDWordSpan(word="nghiệm", start_sec=0.4, end_sec=0.9)
        ]
        shifted = shift_word_coordinates(
            words=words,
            crop_offset_sec=5.0,
            from_coord=TimestampCoordinate.CROP_LOCAL,
            to_coord=TimestampCoordinate.UTTERANCE_GLOBAL
        )
        self.assertAlmostEqual(shifted[0].start_sec, 5.1, places=4)
        self.assertAlmostEqual(shifted[0].end_sec, 5.4, places=4)
        self.assertAlmostEqual(shifted[1].start_sec, 5.4, places=4)
        self.assertAlmostEqual(shifted[1].end_sec, 5.9, places=4)

    def test_round_trip_drift_free(self):
        val = 1.2345
        offset = 4.5678
        curr = val
        for _ in range(50):
            global_val = convert_timestamp_coordinate(curr, offset, TimestampCoordinate.CROP_LOCAL, TimestampCoordinate.UTTERANCE_GLOBAL)
            curr = convert_timestamp_coordinate(global_val, offset, TimestampCoordinate.UTTERANCE_GLOBAL, TimestampCoordinate.CROP_LOCAL)
        self.assertAlmostEqual(curr, val, places=4)


class TestChallengerConsistencyGuards(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create_wav(self, duration_sec: float = 2.0) -> str:
        filepath = os.path.join(self.temp_dir.name, "test.wav")
        sample_rate = 16000
        n_frames = int(duration_sec * sample_rate)
        with wave.open(filepath, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            frames = []
            for i in range(n_frames):
                val = int(0.5 * 32767.0 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate))
                frames.append(struct.pack("<h", val))
            wf.writeframes(b"".join(frames))
        return filepath

    def test_empty_challenger_text_abstains(self):
        wav_path = self._create_wav()
        mock_fixtures = {
            "baseline": {
                "text": "This is mine house",
                "words": [
                    {"word": "This", "start": 0.0, "end": 0.3},
                    {"word": "is", "start": 0.3, "end": 0.6},
                    {"word": "mine", "start": 0.6, "end": 1.0, "probability": 0.60},
                    {"word": "house", "start": 1.0, "end": 1.5}
                ]
            },
            "challenger": {
                "text": "",
                "words": []
            }
        }
        adapter = GroqAdapter(fixture_responses=mock_fixtures)
        runner = CVDRunner(adapter=adapter)
        cvd_input = CVDInput(utterance_id="utt-empty-chal", audio_path=wav_path, language="en", is_shadow=False)
        result = runner.process(cvd_input)
        self.assertEqual(result.pipeline_status, PipelineStatus.COMPLETED)
        self.assertEqual(len(result.decisions), 1)
        dec = result.decisions[0]
        self.assertEqual(dec.status, DecisionStatus.KEEP_BASELINE)
        self.assertIn("CHALLENGER_EMPTY", dec.rationale)

    def test_inconsistent_challenger_words_and_text_abstains(self):
        wav_path = self._create_wav()
        mock_fixtures = {
            "baseline": {
                "text": "This is mine house",
                "words": [
                    {"word": "This", "start": 0.0, "end": 0.3},
                    {"word": "is", "start": 0.3, "end": 0.6},
                    {"word": "mine", "start": 0.6, "end": 1.0, "probability": 0.60},
                    {"word": "house", "start": 1.0, "end": 1.5}
                ]
            },
            "challenger": {
                "text": "completely different vocabulary",
                "words": [
                    {"word": "unrelated", "start": 0.0, "end": 0.4},
                    {"word": "tokens", "start": 0.4, "end": 0.8}
                ]
            }
        }
        adapter = GroqAdapter(fixture_responses=mock_fixtures)
        runner = CVDRunner(adapter=adapter)
        cvd_input = CVDInput(utterance_id="utt-inconsistent", audio_path=wav_path, language="en", is_shadow=False)
        result = runner.process(cvd_input)
        self.assertEqual(result.pipeline_status, PipelineStatus.COMPLETED)
        dec = result.decisions[0]
        self.assertEqual(dec.status, DecisionStatus.NEEDS_REVIEW)
        self.assertIn("CHALLENGER_INCONSISTENCY", dec.rationale)

    def test_target_aware_challenger_inconsistency_abstains(self):
        wav_path = self._create_wav()
        # Disputed word is 'mine' (confusion set: 'mine', 'my')
        # Baseline text: "This is mine house"
        # Challenger text: "This is mine house"
        # Challenger word alignment has "my" at that position instead of "mine"
        # Shared non-target words ("this", "is", "house") intersect, but on confusion set {"mine", "my"}:
        # text has "mine" while words has "my". Since {"mine"} & {"my"} == empty,
        # target-aware consistency guard triggers CHALLENGER_INCONSISTENCY.
        mock_fixtures = {
            "baseline": {
                "text": "This is mine house",
                "words": [
                    {"word": "This", "start": 0.0, "end": 0.3},
                    {"word": "is", "start": 0.3, "end": 0.6},
                    {"word": "mine", "start": 0.6, "end": 1.0, "probability": 0.60},
                    {"word": "house", "start": 1.0, "end": 1.5}
                ]
            },
            "challenger": {
                "text": "This is mine house",
                "words": [
                    {"word": "This", "start": 0.0, "end": 0.3},
                    {"word": "is", "start": 0.3, "end": 0.6},
                    {"word": "my", "start": 0.6, "end": 1.0},
                    {"word": "house", "start": 1.0, "end": 1.5}
                ]
            }
        }
        adapter = GroqAdapter(fixture_responses=mock_fixtures)
        runner = CVDRunner(adapter=adapter)
        cvd_input = CVDInput(utterance_id="utt-target-inconsistent", audio_path=wav_path, language="en", is_shadow=False)
        result = runner.process(cvd_input)
        self.assertEqual(result.pipeline_status, PipelineStatus.COMPLETED)
        dec = result.decisions[0]
        self.assertEqual(dec.status, DecisionStatus.NEEDS_REVIEW)
        self.assertIn("CHALLENGER_INCONSISTENCY", dec.rationale)
        self.assertIn("Target candidate mismatch", dec.rationale)


class TestAppAudioQARejectionZeroCalls(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create_clipped_wav_bytes(self) -> bytes:
        sample_rate = 16000
        n_samples = sample_rate * 2
        clipped_samples = []
        for i in range(n_samples):
            if i % 3 == 0:
                clipped_samples.append(32767)
            else:
                clipped_samples.append(int(0.2 * 32767 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate)))

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(struct.pack(f"<{len(clipped_samples)}h", *clipped_samples))
        return buf.getvalue()

    def test_severely_clipped_audio_rejection(self):
        raw_bytes = self._create_clipped_wav_bytes()
        canon_res = canonicalize_audio(raw_bytes, filename="severe_clip.wav")
        self.assertTrue(canon_res.success)

        qa_rep = analyze_audio_bytes(canon_res.canonical_bytes, filename="severe_clip.wav")
        self.assertEqual(qa_rep.quality_status, "REJECT")
        self.assertFalse(qa_rep.is_valid)
        self.assertTrue(any("CLIPPING_DETECTED" in issue for issue in qa_rep.issues))

    def test_cvd_runner_reject_zero_adapter_calls(self):
        # Verify that CVDRunner does NOT call adapter.transcribe when audio is rejected by QA
        raw_bytes = self._create_clipped_wav_bytes()
        clip_path = os.path.join(self.temp_dir.name, "severe_clip.wav")
        with open(clip_path, "wb") as f:
            f.write(raw_bytes)

        mock_adapter = MagicMock()
        mock_adapter.transcribe = MagicMock()

        runner = CVDRunner(adapter=mock_adapter)
        cvd_input = CVDInput(utterance_id="utt-clip", audio_path=clip_path, language="en", is_shadow=False)
        result = runner.process(cvd_input)

        self.assertEqual(result.pipeline_status, PipelineStatus.REJECTED_AUDIO)
        self.assertEqual(mock_adapter.transcribe.call_count, 0)
        mock_adapter.transcribe.assert_not_called()

    def test_demo_app_handler_reject_zero_transport_calls(self):
        # Verify that SEAPHandler does NOT call make_groq_request when audio is rejected by QA
        from demo_app.app import SEAPHandler

        raw_bytes = self._create_clipped_wav_bytes()
        boundary = "----WebKitFormBoundary7MA4YWxkTrZu0gW"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="severe_clip.wav"\r\n'
            f"Content-Type: audio/wav\r\n\r\n"
        ).encode("utf-8") + raw_bytes + (
            f"\r\n--{boundary}--\r\n"
        ).encode("utf-8")

        handler = SEAPHandler.__new__(SEAPHandler)
        handler.headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body))
        }
        handler.rfile = io.BytesIO(body)
        handler.send_json = MagicMock()

        with patch("demo_app.app.make_groq_request") as mock_groq, \
             patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_for_unit_tests"}):
            handler.handle_transcribe()

            # Assert zero transport calls to Groq API
            self.assertEqual(mock_groq.call_count, 0)
            mock_groq.assert_not_called()

            # Assert structured rejection response
            handler.send_json.assert_called_once()
            resp_payload, status_code = handler.send_json.call_args[0]
            self.assertEqual(status_code, 422)
            self.assertFalse(resp_payload["success"])
            self.assertEqual(resp_payload["code"], "AUDIO_QA_REJECTED")
            self.assertEqual(resp_payload["quality_status"], "REJECT")
            self.assertEqual(resp_payload["adapter_calls"], 0)
            self.assertIn("evidence_store_ref", resp_payload["audio_capture_metadata"])

    def test_groq_adapter_unauthorized_zero_transport_calls(self):
        """P1-01: GroqAdapter with API key present but live_authorized=False raises 403 with 0 transport calls."""
        from seap.voice.groq_adapter import GroqAdapter, GroqASRError
        adapter = GroqAdapter(api_key="gsk_test_api_key_valid_format", live_authorized=False)
        with patch("urllib.request.urlopen") as mock_transport:
            with self.assertRaises(GroqASRError) as ctx:
                adapter.transcribe(b"dummy_wav_bytes", filename="audio.wav")
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("UNAUTHORIZED", str(ctx.exception))
            self.assertEqual(mock_transport.call_count, 0)

    def test_demo_app_handler_live_unauthorized_returns_403_and_zero_transport_calls(self):
        """P1-01: SEAPHandler with API key present but live_authorized=False rejects with 403 and 0 transport calls."""
        from demo_app.app import SEAPHandler

        # Create clean 16k mono wav bytes that would pass QA
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            samples = [int(math.sin(2 * math.pi * 440.0 * i / 16000) * 16000) for i in range(16000)]
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        clean_wav_bytes = buf.getvalue()

        boundary = "----WebKitFormBoundaryAuthTest"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="clean_mic.wav"\r\n'
            f"Content-Type: audio/wav\r\n\r\n"
        ).encode("utf-8") + clean_wav_bytes + (
            f"\r\n--{boundary}\r\n"
            f'Content-Disposition: form-data; name="live_authorized"\r\n\r\n'
            f"false\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")

        handler = SEAPHandler.__new__(SEAPHandler)
        handler.headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body))
        }
        handler.rfile = io.BytesIO(body)
        handler.send_json = MagicMock()

        with patch("urllib.request.urlopen") as mock_transport, \
             patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_for_unit_tests", "SEAP_ENABLE_LIVE_ASR": "true"}):
            handler.handle_transcribe()

            # Invariant: ZERO network transport calls
            self.assertEqual(mock_transport.call_count, 0)
            handler.send_json.assert_called_once()
            resp_payload, status_code = handler.send_json.call_args[0]
            self.assertEqual(status_code, 403)
            self.assertFalse(resp_payload["success"])
            self.assertEqual(resp_payload["code"], "LIVE_ASR_UNAUTHORIZED")
            self.assertEqual(resp_payload["adapter_calls"], 0)

    def test_handler_no_consent_zero_transport(self):
        """Run 04 test 3: handler_no_consent_zero_transport: clean audio + API key + no consent -> 403 and 0 transport calls."""
        from demo_app.app import SEAPHandler

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            samples = [int(math.sin(2 * math.pi * 440.0 * i / 16000) * 16000) for i in range(16000)]
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        clean_wav = buf.getvalue()

        boundary = "----WebKitFormBoundaryNoConsentTest"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="clean_mic.wav"\r\n'
            f"Content-Type: audio/wav\r\n\r\n"
        ).encode("utf-8") + clean_wav + (
            f"\r\n--{boundary}\r\n"
            f'Content-Disposition: form-data; name="cloud_asr_consent"\r\n\r\n'
            f"false\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")

        handler = SEAPHandler.__new__(SEAPHandler)
        handler.headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body))
        }
        handler.rfile = io.BytesIO(body)
        handler.send_json = MagicMock()

        with patch("urllib.request.urlopen") as mock_transport, \
             patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_valid_12345", "SEAP_ENABLE_LIVE_ASR": "true"}):
            handler.handle_transcribe()

            self.assertEqual(mock_transport.call_count, 0)
            handler.send_json.assert_called_once()
            resp_payload, status_code = handler.send_json.call_args[0]
            self.assertEqual(status_code, 403)
            self.assertEqual(resp_payload["code"], "LIVE_ASR_UNAUTHORIZED")
            self.assertEqual(resp_payload["adapter_calls"], 0)
            self.assertIn("quality_report", resp_payload)

    def test_handler_authorized_exactly_one_transport(self):
        """Run 04 test 4: handler_authorized_exactly_one_transport: clean audio + API key + consent -> exactly 1 transport call."""
        from demo_app.app import SEAPHandler, set_server_budget

        set_server_budget(10)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            samples = [int(math.sin(2 * math.pi * 440.0 * i / 16000) * 16000) for i in range(16000)]
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        clean_wav = buf.getvalue()

        boundary = "----WebKitFormBoundaryAuthPassTest"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="clean_mic.wav"\r\n'
            f"Content-Type: audio/wav\r\n\r\n"
        ).encode("utf-8") + clean_wav + (
            f"\r\n--{boundary}\r\n"
            f'Content-Disposition: form-data; name="cloud_asr_consent"\r\n\r\n'
            f"true\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")

        handler = SEAPHandler.__new__(SEAPHandler)
        handler.headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body))
        }
        handler.rfile = io.BytesIO(body)
        handler.send_json = MagicMock()

        mock_resp_obj = MagicMock()
        mock_resp_obj.read.return_value = json.dumps({
            "text": "Kiểm thử live cloud transport",
            "segments": [{"id": 0, "start": 0.0, "end": 1.0, "text": "Kiểm thử live cloud transport"}]
        }).encode("utf-8")
        mock_resp_obj.__enter__.return_value = mock_resp_obj
        mock_resp_obj.__exit__.return_value = None

        with patch("urllib.request.urlopen", return_value=mock_resp_obj) as mock_transport, \
             patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_valid_12345", "SEAP_ENABLE_LIVE_ASR": "true"}):
            handler.handle_transcribe()

            self.assertEqual(mock_transport.call_count, 1, "Exactly one network transport call must occur")
            handler.send_json.assert_called_once()
            resp_payload, status_code = handler.send_json.call_args[0]
            self.assertEqual(status_code, 200)
            self.assertTrue(resp_payload["success"])
            self.assertEqual(resp_payload["adapter_calls"], 1)
            self.assertFalse(resp_payload["is_simulation"])

    def test_handler_budget_zero_zero_transport(self):
        """Run 04 test 5: handler_budget_zero_zero_transport: clean audio + API key + consent + budget=0 -> 429 and 0 transport calls."""
        from demo_app.app import SEAPHandler, set_server_budget

        set_server_budget(0)
        try:
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                samples = [int(math.sin(2 * math.pi * 440.0 * i / 16000) * 16000) for i in range(16000)]
                wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
            clean_wav = buf.getvalue()

            boundary = "----WebKitFormBoundaryBudgetZeroTest"
            body = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="clean_mic.wav"\r\n'
                f"Content-Type: audio/wav\r\n\r\n"
            ).encode("utf-8") + clean_wav + (
                f"\r\n--{boundary}\r\n"
                f'Content-Disposition: form-data; name="cloud_asr_consent"\r\n\r\n'
                f"true\r\n"
                f"--{boundary}--\r\n"
            ).encode("utf-8")

            handler = SEAPHandler.__new__(SEAPHandler)
            handler.headers = {
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(body))
            }
            handler.rfile = io.BytesIO(body)
            handler.send_json = MagicMock()

            with patch("urllib.request.urlopen") as mock_transport, \
                 patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_valid_12345", "SEAP_ENABLE_LIVE_ASR": "true"}):
                handler.handle_transcribe()

                self.assertEqual(mock_transport.call_count, 0)
                handler.send_json.assert_called_once()
                resp_payload, status_code = handler.send_json.call_args[0]
                self.assertEqual(status_code, 429)
                self.assertEqual(resp_payload["code"], "BUDGET_EXHAUSTED")
                self.assertEqual(resp_payload["adapter_calls"], 0)
                self.assertIn("quality_report", resp_payload)
        finally:
            set_server_budget(10)

    def test_client_metadata_cannot_self_authorize(self):
        """Run 04 test 6: client_metadata_cannot_self_authorize: metadata {live_authorized: true} without form consent is rejected."""
        from demo_app.app import SEAPHandler

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            samples = [int(math.sin(2 * math.pi * 440.0 * i / 16000) * 16000) for i in range(16000)]
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        clean_wav = buf.getvalue()

        # Client craftily injects {"live_authorized": true} into arbitrary metadata JSON
        tampered_metadata = json.dumps({"live_authorized": True, "source": "client_exploit"})

        boundary = "----WebKitFormBoundaryTamperedMetaTest"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="clean_mic.wav"\r\n'
            f"Content-Type: audio/wav\r\n\r\n"
        ).encode("utf-8") + clean_wav + (
            f"\r\n--{boundary}\r\n"
            f'Content-Disposition: form-data; name="audio_capture_metadata"\r\n\r\n'
            f"{tampered_metadata}\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")

        handler = SEAPHandler.__new__(SEAPHandler)
        handler.headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body))
        }
        handler.rfile = io.BytesIO(body)
        handler.send_json = MagicMock()

        with patch("urllib.request.urlopen") as mock_transport, \
             patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_valid_12345", "SEAP_ENABLE_LIVE_ASR": "true"}):
            handler.handle_transcribe()

            self.assertEqual(mock_transport.call_count, 0, "Server must not authorize transport based on arbitrary client metadata")
            handler.send_json.assert_called_once()
            resp_payload, status_code = handler.send_json.call_args[0]
            self.assertEqual(status_code, 403)
            self.assertEqual(resp_payload["code"], "LIVE_ASR_UNAUTHORIZED")
            self.assertEqual(resp_payload["adapter_calls"], 0)

    def test_no_api_key_still_returns_QA_evidence(self):
        """Run 04 test 13: no_api_key_still_returns_QA_evidence: missing API key executes Audio QA before rejecting."""
        from demo_app.app import SEAPHandler

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            samples = [int(math.sin(2 * math.pi * 440.0 * i / 16000) * 16000) for i in range(16000)]
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        clean_wav = buf.getvalue()

        boundary = "----WebKitFormBoundaryNoApiKeyTest"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="clean_mic.wav"\r\n'
            f"Content-Type: audio/wav\r\n\r\n"
        ).encode("utf-8") + clean_wav + (
            f"\r\n--{boundary}\r\n"
            f'Content-Disposition: form-data; name="cloud_asr_consent"\r\n\r\n'
            f"true\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")

        handler = SEAPHandler.__new__(SEAPHandler)
        handler.headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body))
        }
        handler.rfile = io.BytesIO(body)
        handler.send_json = MagicMock()

        orig_key = os.environ.pop("GROQ_API_KEY", None)
        try:
            with patch("urllib.request.urlopen") as mock_transport, \
                 patch.dict(os.environ, {"SEAP_ENABLE_LIVE_ASR": "true"}):
                handler.handle_transcribe()

                self.assertEqual(mock_transport.call_count, 0)
                handler.send_json.assert_called_once()
                resp_payload, status_code = handler.send_json.call_args[0]
                self.assertEqual(status_code, 422)
                self.assertEqual(resp_payload["code"], "LIVE_ASR_KEY_MISSING")
                self.assertIn("quality_report", resp_payload, "Audio QA report must be present despite missing API key")
                self.assertTrue(resp_payload["quality_report"]["is_valid"])
                self.assertEqual(resp_payload["adapter_calls"], 0)
        finally:
            if orig_key:
                os.environ["GROQ_API_KEY"] = orig_key

    def _create_clean_wav_bytes(self, duration_sec: float = 1.0) -> bytes:
        sample_rate = 16000
        n_samples = int(sample_rate * duration_sec)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            samples = [int(math.sin(2 * math.pi * 440.0 * i / sample_rate) * 16000) for i in range(n_samples)]
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        return buf.getvalue()

    def _make_handler(self, audio_bytes: bytes = None, form_fields: dict = None, origin: str = None):
        from demo_app.app import SEAPHandler
        boundary = "----WebKitFormBoundaryTest" + str(time.time()).replace(".", "")
        body = bytearray()
        if audio_bytes is not None:
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(b'Content-Disposition: form-data; name="file"; filename="clean_mic.wav"\r\n')
            body.extend(b"Content-Type: audio/wav\r\n\r\n")
            body.extend(audio_bytes)
            body.extend(b"\r\n")
        if form_fields:
            for k, v in form_fields.items():
                body.extend(f"--{boundary}\r\n".encode("utf-8"))
                body.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
                body.extend(f"{v}\r\n".encode("utf-8"))
        body.extend(f"--{boundary}--\r\n".encode("utf-8"))

        handler = SEAPHandler.__new__(SEAPHandler)
        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body))
        }
        if origin is not None:
            headers["Origin"] = origin
        handler.headers = headers
        handler.rfile = io.BytesIO(bytes(body))
        handler.send_json = MagicMock()
        handler.path = "/api/transcribe"
        return handler

    def test_concurrent_budget_one_allows_exactly_one_transport(self):
        """Run 05 test 1: concurrent_budget_one_allows_exactly_one_transport:
        With budget=1, exactly one of two concurrent requests succeeds; the other gets 429 BUDGET_EXHAUSTED."""
        from demo_app.app import set_server_budget, get_server_budget, DEFAULT_SERVER_BUDGET_CALLS

        set_server_budget(1)
        try:
            clean_wav = self._create_clean_wav_bytes()
            barrier = threading.Barrier(2)
            results = []

            def mock_urlopen_delayed(req, timeout=None):
                time.sleep(0.05)
                mock_resp = MagicMock()
                mock_resp.read.return_value = json.dumps({
                    "text": "Kiểm thử concurrency",
                    "segments": [{"id": 0, "start": 0.0, "end": 1.0, "text": "Kiểm thử concurrency"}]
                }).encode("utf-8")
                mock_resp.__enter__.return_value = mock_resp
                mock_resp.__exit__.return_value = None
                return mock_resp

            def worker():
                handler = self._make_handler(clean_wav, {"cloud_asr_consent": "true"})
                barrier.wait()
                with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_concurrent_key", "SEAP_ENABLE_LIVE_ASR": "true"}):
                    handler.handle_transcribe()
                resp_payload, status_code = handler.send_json.call_args[0]
                results.append((status_code, resp_payload))

            with patch("urllib.request.urlopen", side_effect=mock_urlopen_delayed) as mock_transport:
                t1 = threading.Thread(target=worker)
                t2 = threading.Thread(target=worker)
                t1.start()
                t2.start()
                t1.join()
                t2.join()

                self.assertEqual(mock_transport.call_count, 1)

            status_codes = [r[0] for r in results]
            self.assertIn(200, status_codes)
            self.assertIn(429, status_codes)
            self.assertEqual(len(results), 2)

            success_payload = next(r[1] for r in results if r[0] == 200)
            self.assertTrue(success_payload["success"])
            self.assertEqual(success_payload["adapter_calls"], 1)

            exhausted_payload = next(r[1] for r in results if r[0] == 429)
            self.assertFalse(exhausted_payload["success"])
            self.assertEqual(exhausted_payload["code"], "BUDGET_EXHAUSTED")
            self.assertEqual(exhausted_payload["adapter_calls"], 0)

            self.assertEqual(get_server_budget(), 0)
        finally:
            set_server_budget(DEFAULT_SERVER_BUDGET_CALLS)

    def test_failed_provider_attempt_consumes_reserved_budget(self):
        """Run 05 test 2: failed_provider_attempt_consumes_reserved_budget:
        Transport error (HTTP 500) consumes the pre-reserved attempt budget and does NOT refund."""
        from demo_app.app import set_server_budget, get_server_budget, DEFAULT_SERVER_BUDGET_CALLS

        set_server_budget(2)
        try:
            clean_wav = self._create_clean_wav_bytes()
            handler = self._make_handler(clean_wav, {"cloud_asr_consent": "true"})

            mock_500_err = urllib.error.HTTPError(
                url="https://api.groq.com/openai/v1/audio/transcriptions",
                code=500,
                msg="Internal Server Error",
                hdrs={},
                fp=io.BytesIO(b'{"error": "Internal Server Error"}')
            )
            with patch("urllib.request.urlopen", side_effect=mock_500_err) as mock_transport, \
                 patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_valid_12345", "SEAP_ENABLE_LIVE_ASR": "true"}):
                handler.handle_transcribe()

                self.assertEqual(mock_transport.call_count, 1)
                handler.send_json.assert_called_once()
                resp_payload, status_code = handler.send_json.call_args[0]
                self.assertEqual(status_code, 500)
                self.assertEqual(resp_payload["code"], "GROQ_ASR_ERROR")
                self.assertEqual(get_server_budget(), 1)
        finally:
            set_server_budget(DEFAULT_SERVER_BUDGET_CALLS)

    def test_unauthorized_request_does_not_consume_budget(self):
        """Run 05 test 3: unauthorized_request_does_not_consume_budget:
        Request without consent fails before reservation and does not consume budget."""
        from demo_app.app import set_server_budget, get_server_budget, DEFAULT_SERVER_BUDGET_CALLS

        set_server_budget(5)
        try:
            clean_wav = self._create_clean_wav_bytes()
            handler = self._make_handler(clean_wav, {})
            with patch("urllib.request.urlopen") as mock_transport, \
                 patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_valid_12345", "SEAP_ENABLE_LIVE_ASR": "true"}):
                handler.handle_transcribe()

                self.assertEqual(mock_transport.call_count, 0)
                handler.send_json.assert_called_once()
                resp_payload, status_code = handler.send_json.call_args[0]
                self.assertEqual(status_code, 403)
                self.assertEqual(resp_payload["code"], "LIVE_ASR_UNAUTHORIZED")
                self.assertEqual(get_server_budget(), 5)
        finally:
            set_server_budget(DEFAULT_SERVER_BUDGET_CALLS)

    def test_QA_reject_does_not_consume_budget(self):
        """Run 05 test 4: QA_reject_does_not_consume_budget:
        Audio QA rejection occurs before budget reservation and consumes zero budget."""
        from demo_app.app import set_server_budget, get_server_budget, DEFAULT_SERVER_BUDGET_CALLS

        set_server_budget(5)
        try:
            clipped_bytes = self._create_clipped_wav_bytes()
            handler = self._make_handler(clipped_bytes, {"cloud_asr_consent": "true"})
            with patch("urllib.request.urlopen") as mock_transport, \
                 patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_valid_12345", "SEAP_ENABLE_LIVE_ASR": "true"}):
                handler.handle_transcribe()

                self.assertEqual(mock_transport.call_count, 0)
                handler.send_json.assert_called_once()
                resp_payload, status_code = handler.send_json.call_args[0]
                self.assertEqual(status_code, 422)
                self.assertEqual(resp_payload["code"], "AUDIO_QA_REJECTED")
                self.assertEqual(get_server_budget(), 5)
        finally:
            set_server_budget(DEFAULT_SERVER_BUDGET_CALLS)

    def test_consent_false_does_not_consume_budget(self):
        """Run 05 test 5: consent_false_does_not_consume_budget:
        Explicit cloud_asr_consent=false is rejected with 403 and consumes zero budget."""
        from demo_app.app import set_server_budget, get_server_budget, DEFAULT_SERVER_BUDGET_CALLS

        set_server_budget(5)
        try:
            clean_wav = self._create_clean_wav_bytes()
            handler = self._make_handler(clean_wav, {"cloud_asr_consent": "false"})
            with patch("urllib.request.urlopen") as mock_transport, \
                 patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_valid_12345", "SEAP_ENABLE_LIVE_ASR": "true"}):
                handler.handle_transcribe()

                self.assertEqual(mock_transport.call_count, 0)
                handler.send_json.assert_called_once()
                resp_payload, status_code = handler.send_json.call_args[0]
                self.assertEqual(status_code, 403)
                self.assertEqual(resp_payload["code"], "LIVE_ASR_UNAUTHORIZED")
                self.assertEqual(get_server_budget(), 5)
        finally:
            set_server_budget(DEFAULT_SERVER_BUDGET_CALLS)

    def test_forged_authorization_authorized_true_consent_false_rejected(self):
        """Run 05 test 6: forged_authorization_authorized_true_consent_false_rejected:
        A LiveASRAuthorization object with consent_granted=False cannot be authorized."""
        from seap.voice.contracts import LiveASRAuthorization
        from seap.voice.groq_adapter import GroqAdapter, GroqASRError

        auth = LiveASRAuthorization(
            consent_granted=False,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=5
        )
        self.assertFalse(auth.authorized, "Derived authorized property must evaluate to False when consent is missing")

        adapter = GroqAdapter(api_key="gsk_test_api_key_valid_format", authorization=auth)
        with patch("urllib.request.urlopen") as mock_transport:
            with self.assertRaises(GroqASRError) as ctx:
                adapter.transcribe(b"dummy_bytes", filename="dummy.wav")
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("UNAUTHORIZED", str(ctx.exception))
            self.assertEqual(mock_transport.call_count, 0)

    def test_forged_authorization_provider_false_rejected(self):
        """Run 05 test 7: forged_authorization_provider_false_rejected:
        A LiveASRAuthorization object with provider_allowed=False cannot be authorized."""
        from seap.voice.contracts import LiveASRAuthorization
        from seap.voice.groq_adapter import GroqAdapter, GroqASRError

        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=False,
            budget_reserved=True,
            budget_remaining=5
        )
        self.assertFalse(auth.authorized, "Derived authorized property must evaluate to False when provider is not allowed")

        adapter = GroqAdapter(api_key="gsk_test_api_key_valid_format", authorization=auth)
        with patch("urllib.request.urlopen") as mock_transport:
            with self.assertRaises(GroqASRError) as ctx:
                adapter.transcribe(b"dummy_bytes", filename="dummy.wav")
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("UNAUTHORIZED", str(ctx.exception))
            self.assertEqual(mock_transport.call_count, 0)

    def test_boolean_live_authorized_true_cannot_bypass_typed_contract(self):
        """Run 05 test 8: boolean_live_authorized_true_cannot_bypass_typed_contract:
        Passing boolean live_authorized=True without typed LiveASRAuthorization fails closed."""
        from seap.voice.groq_adapter import GroqAdapter, GroqASRError

        adapter = GroqAdapter(api_key="gsk_test_api_key_valid_format", live_authorized=True)
        with patch("urllib.request.urlopen") as mock_transport:
            with self.assertRaises(GroqASRError) as ctx:
                adapter.transcribe(b"dummy_bytes", filename="dummy.wav")
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("UNAUTHORIZED", str(ctx.exception))
            self.assertEqual(mock_transport.call_count, 0)

    def test_legacy_live_authorized_form_field_does_not_grant_consent(self):
        """Run 05 test 9: legacy_live_authorized_form_field_does_not_grant_consent:
        Client providing legacy form field 'live_authorized=true' without 'cloud_asr_consent' is rejected."""
        from demo_app.app import SEAPHandler

        clean_wav = self._create_clean_wav_bytes()
        handler = self._make_handler(clean_wav, {"live_authorized": "true"})
        with patch("urllib.request.urlopen") as mock_transport, \
             patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_valid_12345", "SEAP_ENABLE_LIVE_ASR": "true"}):
            handler.handle_transcribe()

            self.assertEqual(mock_transport.call_count, 0)
            handler.send_json.assert_called_once()
            resp_payload, status_code = handler.send_json.call_args[0]
            self.assertEqual(status_code, 403)
            self.assertEqual(resp_payload["code"], "LIVE_ASR_UNAUTHORIZED")

    def test_foreign_origin_rejected(self):
        """Run 05 test 10: foreign_origin_rejected:
        Requests presenting a foreign Origin header are rejected with HTTP 403 FOREIGN_ORIGIN_FORBIDDEN."""
        from demo_app.app import SEAPHandler

        clean_wav = self._create_clean_wav_bytes()
        handler = self._make_handler(clean_wav, {"cloud_asr_consent": "true"}, origin="http://malicious-attacker.com")
        handler.handle_transcribe = MagicMock()

        with patch("urllib.request.urlopen") as mock_transport:
            handler.do_POST()

            self.assertEqual(mock_transport.call_count, 0)
            handler.handle_transcribe.assert_not_called()
            handler.send_json.assert_called_once()
            resp_payload, status_code = handler.send_json.call_args[0]
            self.assertEqual(status_code, 403)
            self.assertEqual(resp_payload["code"], "FOREIGN_ORIGIN_FORBIDDEN")

    def test_server_live_asr_disabled_zero_transport(self):
        """Run 05 test 11: server_live_asr_disabled_zero_transport:
        When SEAP_ENABLE_LIVE_ASR is false, live transport is rejected with 403 and zero calls."""
        from demo_app.app import SEAPHandler

        clean_wav = self._create_clean_wav_bytes()
        handler = self._make_handler(clean_wav, {"cloud_asr_consent": "true"})
        with patch("urllib.request.urlopen") as mock_transport, \
             patch.dict(os.environ, {
                 "GROQ_API_KEY": "gsk_test_api_key_valid_12345",
                 "SEAP_ENABLE_LIVE_ASR": "false"
             }):
            handler.handle_transcribe()

            self.assertEqual(mock_transport.call_count, 0)
            handler.send_json.assert_called_once()
            resp_payload, status_code = handler.send_json.call_args[0]
            self.assertEqual(status_code, 403)
            self.assertEqual(resp_payload["code"], "LIVE_ASR_DISABLED_BY_POLICY")

    # =========================================================================
    # RUN 06 REGRESSION TESTS — CLOSURE INVARIANTS
    # =========================================================================

    def test_demo_bind_host_loopback_127_allowed(self):
        """Run 06 test 1: demo_bind_host_loopback_127_allowed: 127.0.0.1 is accepted."""
        from demo_app.app import validate_demo_bind_host
        self.assertEqual(validate_demo_bind_host("127.0.0.1"), "127.0.0.1")

    def test_demo_bind_host_localhost_allowed(self):
        """Run 06 test 2: demo_bind_host_localhost_allowed: localhost and ::1 are accepted."""
        from demo_app.app import validate_demo_bind_host
        self.assertEqual(validate_demo_bind_host("localhost"), "localhost")
        self.assertEqual(validate_demo_bind_host("::1"), "::1")

    def test_demo_bind_host_0_0_0_0_rejected(self):
        """Run 06 test 3: demo_bind_host_0_0_0_0_rejected: 0.0.0.0 and :: raise ValueError."""
        from demo_app.app import validate_demo_bind_host
        with self.assertRaises(ValueError) as ctx:
            validate_demo_bind_host("0.0.0.0")
        self.assertIn("SECURITY VIOLATION", str(ctx.exception))

        with self.assertRaises(ValueError) as ctx:
            validate_demo_bind_host("::")
        self.assertIn("SECURITY VIOLATION", str(ctx.exception))

    def test_demo_bind_host_lan_ip_rejected(self):
        """Run 06 test 4: demo_bind_host_lan_ip_rejected: LAN and public IPs raise ValueError."""
        from demo_app.app import validate_demo_bind_host
        for ip in ["192.168.1.5", "10.0.0.2", "172.16.0.1", "8.8.8.8"]:
            with self.assertRaises(ValueError) as ctx:
                validate_demo_bind_host(ip)
            self.assertIn("SECURITY VIOLATION", str(ctx.exception))

    def test_live_asr_policy_unset_zero_transport(self):
        """Run 06 test 5: live_asr_policy_unset_zero_transport:
        When SEAP_ENABLE_LIVE_ASR is absent from environ, live transport is rejected with 403."""
        from demo_app.app import SEAPHandler

        clean_wav = self._create_clean_wav_bytes()
        handler = self._make_handler(clean_wav, {"cloud_asr_consent": "true"})
        orig_policy = os.environ.pop("SEAP_ENABLE_LIVE_ASR", None)
        try:
            with patch("urllib.request.urlopen") as mock_transport, \
                 patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_api_key_valid_12345"}):
                handler.handle_transcribe()

                self.assertEqual(mock_transport.call_count, 0)
                handler.send_json.assert_called_once()
                resp_payload, status_code = handler.send_json.call_args[0]
                self.assertEqual(status_code, 403)
                self.assertEqual(resp_payload["code"], "LIVE_ASR_DISABLED_BY_POLICY")
        finally:
            if orig_policy is not None:
                os.environ["SEAP_ENABLE_LIVE_ASR"] = orig_policy

    def test_live_asr_policy_true_reaches_next_gate(self):
        """Run 06 test 7: live_asr_policy_true_reaches_next_gate:
        When SEAP_ENABLE_LIVE_ASR is true, server proceeds past policy check to key/consent gates."""
        from demo_app.app import SEAPHandler

        clean_wav = self._create_clean_wav_bytes()
        handler = self._make_handler(clean_wav, {})
        with patch("urllib.request.urlopen") as mock_transport, \
             patch.dict(os.environ, {
                 "GROQ_API_KEY": "gsk_test_api_key_valid_12345",
                 "SEAP_ENABLE_LIVE_ASR": "true"
             }):
            handler.handle_transcribe()

            self.assertEqual(mock_transport.call_count, 0)
            handler.send_json.assert_called_once()
            resp_payload, status_code = handler.send_json.call_args[0]
            self.assertEqual(status_code, 403)
            self.assertEqual(resp_payload["code"], "LIVE_ASR_UNAUTHORIZED")

    def test_cross_port_origin_rejected(self):
        """Run 06 test 9: cross_port_origin_rejected:
        Origin with cross-port localhost:3000 is rejected with HTTP 403 FOREIGN_ORIGIN_FORBIDDEN."""
        from demo_app.app import SEAPHandler

        clean_wav = self._create_clean_wav_bytes()
        handler = self._make_handler(clean_wav, {"cloud_asr_consent": "true"}, origin="http://localhost:3000")
        handler.handle_transcribe = MagicMock()

        with patch("urllib.request.urlopen") as mock_transport:
            handler.do_POST()

            self.assertEqual(mock_transport.call_count, 0)
            handler.handle_transcribe.assert_not_called()
            handler.send_json.assert_called_once()
            resp_payload, status_code = handler.send_json.call_args[0]
            self.assertEqual(status_code, 403)
            self.assertEqual(resp_payload["code"], "FOREIGN_ORIGIN_FORBIDDEN")

    def test_cli_empty_consent_manifest_rejected(self):
        """Run 06 test 10: cli_empty_consent_manifest_rejected: {} is rejected."""
        from tools.cvd.cli import validate_cli_consent_manifest
        self.assertFalse(validate_cli_consent_manifest({}))

    def test_cli_arbitrary_json_consent_rejected(self):
        """Run 06 test 11: cli_arbitrary_json_consent_rejected: arbitrary JSON is rejected."""
        from tools.cvd.cli import validate_cli_consent_manifest
        self.assertFalse(validate_cli_consent_manifest({"foo": "bar"}))
        self.assertFalse(validate_cli_consent_manifest({"student": "abc"}))
        self.assertFalse(validate_cli_consent_manifest({"consent": "banana"}))
        self.assertFalse(validate_cli_consent_manifest({"authorized": "yes"}))

    def test_cli_string_true_consent_rejected(self):
        """Run 06 test 12: cli_string_true_consent_rejected: string 'true' and int 1 are rejected."""
        from tools.cvd.cli import validate_cli_consent_manifest
        self.assertFalse(validate_cli_consent_manifest({"consent": "true", "scope": "live_asr"}))
        self.assertFalse(validate_cli_consent_manifest({"consent": 1, "scope": "live_asr"}))
        self.assertFalse(validate_cli_consent_manifest({"consent": False, "scope": "live_asr"}))

    def test_cli_wrong_scope_consent_rejected(self):
        """Run 06 test 13: cli_wrong_scope_consent_rejected: non-live_asr scope is rejected."""
        from tools.cvd.cli import validate_cli_consent_manifest
        self.assertFalse(validate_cli_consent_manifest({"consent": True, "scope": "other"}))
        self.assertFalse(validate_cli_consent_manifest({"consent": True}))
        self.assertFalse(validate_cli_consent_manifest({"consent": True, "scope": ""}))

    def test_cli_explicit_boolean_true_live_asr_consent_accepted(self):
        """Run 06 test 14: cli_explicit_boolean_true_live_asr_consent_accepted: strictly accepted."""
        from tools.cvd.cli import validate_cli_consent_manifest
        self.assertTrue(validate_cli_consent_manifest({"consent": True, "scope": "live_asr"}))
        self.assertTrue(validate_cli_consent_manifest({"consent": True, "scope": "live_asr", "operator": "tester"}))

    def test_cli_budget_N_caps_total_provider_attempts_at_N(self):
        """Run 06 test 15: cli_budget_N_caps_total_provider_attempts_at_N:
        With ProviderCallBudget(2), exactly 2 transport calls succeed; 3rd is rejected with 429."""
        from seap.voice.provider_budget import ProviderCallBudget
        from seap.voice.contracts import LiveASRAuthorization
        from seap.voice.groq_adapter import GroqAdapter, GroqASRError

        budget = ProviderCallBudget(initial_budget=2)
        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=2
        )
        adapter = GroqAdapter(api_key="gsk_test_api_key_valid_format", authorization=auth, budget=budget)

        mock_resp_obj = MagicMock()
        mock_resp_obj.read.return_value = json.dumps({
            "text": "Kiểm thử",
            "segments": [{"id": 0, "start": 0.0, "end": 1.0, "text": "Kiểm thử"}]
        }).encode("utf-8")
        mock_resp_obj.__enter__.return_value = mock_resp_obj
        mock_resp_obj.__exit__.return_value = None

        with patch("urllib.request.urlopen", return_value=mock_resp_obj) as mock_transport:
            # 1st call: succeeds
            res1 = adapter.transcribe(b"dummy_bytes_1", filename="audio1.wav")
            self.assertEqual(mock_transport.call_count, 1)
            self.assertEqual(budget.get_remaining(), 1)

            # 2nd call: succeeds
            res2 = adapter.transcribe(b"dummy_bytes_2", filename="audio2.wav")
            self.assertEqual(mock_transport.call_count, 2)
            self.assertEqual(budget.get_remaining(), 0)

            # 3rd call: budget exhausted, raises GroqASRError with 429
            with self.assertRaises(GroqASRError) as ctx:
                adapter.transcribe(b"dummy_bytes_3", filename="audio3.wav")
            self.assertEqual(ctx.exception.status_code, 429)
            self.assertIn("BUDGET_EXHAUSTED", str(ctx.exception))
            self.assertEqual(mock_transport.call_count, 2, "Transport must not be attempted after budget exhaustion")

    def test_cli_failed_provider_attempt_consumes_one_budget_unit(self):
        """Run 06 test 16: cli_failed_provider_attempt_consumes_one_budget_unit:
        Provider transport failure (HTTP 500) consumes 1 budget unit and is not refunded."""
        from seap.voice.provider_budget import ProviderCallBudget
        from seap.voice.contracts import LiveASRAuthorization
        from seap.voice.groq_adapter import GroqAdapter, GroqASRError

        budget = ProviderCallBudget(initial_budget=2)
        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=2
        )
        adapter = GroqAdapter(api_key="gsk_test_api_key_valid_format", authorization=auth, budget=budget)

        mock_500_err = urllib.error.HTTPError(
            url="https://api.groq.com/openai/v1/audio/transcriptions",
            code=500,
            msg="Internal Server Error",
            hdrs={},
            fp=io.BytesIO(b'{"error": "Internal Server Error"}')
        )
        with patch("urllib.request.urlopen", side_effect=mock_500_err) as mock_transport:
            with self.assertRaises(GroqASRError) as ctx:
                adapter.transcribe(b"dummy_bytes", filename="audio.wav")
            self.assertEqual(ctx.exception.status_code, 500)
            self.assertEqual(mock_transport.call_count, 1)
            self.assertEqual(budget.get_remaining(), 1, "Budget must remain decremented after transport failure")

    def test_evidence_parser_failure_counts_are_truthful(self):
        """Run 06 test 22: evidence_parser_failure_counts_are_truthful:
        Tests parse_unittest_output on clean success, parsed failures, and unparsed failures."""
        from tools.record_run06_evidence import parse_unittest_output

        # Scenario 1: Clean success
        clean_stderr = "Ran 254 tests in 12.345s\n\nOK (skipped=16)\n"
        res_clean = parse_unittest_output(clean_stderr, returncode=0)
        self.assertEqual(res_clean["total_tests"], 254)
        self.assertEqual(res_clean["passed"], 238)
        self.assertEqual(res_clean["skipped"], 16)
        self.assertEqual(res_clean["failed"], 0)
        self.assertEqual(res_clean["errors"], 0)
        self.assertEqual(res_clean["parse_status"], "success_clean")

        # Scenario 2: Parsed failures & errors
        failed_stderr = "Ran 100 tests in 4.567s\n\nFAILED (failures=3, errors=2, skipped=5)\n"
        res_failed = parse_unittest_output(failed_stderr, returncode=1)
        self.assertEqual(res_failed["total_tests"], 100)
        self.assertEqual(res_failed["failed"], 3)
        self.assertEqual(res_failed["errors"], 2)
        self.assertEqual(res_failed["skipped"], 5)
        self.assertEqual(res_failed["passed"], 90)
        self.assertEqual(res_failed["parse_status"], "failure_parsed")

        # Scenario 3: Unparsed failure (crash / traceback without summary)
        crash_stderr = "Traceback (most recent call last):\n  File 'test.py', line 1, in <module>\nSyntaxError: invalid syntax"
        res_crash = parse_unittest_output(crash_stderr, returncode=1)
        self.assertEqual(res_crash["failed"], "unknown")
        self.assertEqual(res_crash["errors"], "unknown")
        self.assertEqual(res_crash["passed"], "unknown")
        self.assertEqual(res_crash["parse_status"], "unparsed_failure")


if __name__ == "__main__":
    unittest.main()
