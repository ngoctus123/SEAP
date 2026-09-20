"""Unit tests for SEAP-AUDIO-VERIFY00B Paired Audio Evidence Protocol & Store.

Verifies:
1. test_verify00_run_artifact_contains_git_and_audio_hashes
2. test_provider_raw_response_is_sanitized
3. test_missing_word_probability_is_recorded_not_synthesized
4. test_human_uncertain_span_is_preserved
5. test_before_after_phases_are_not_overwritten
6. test_same_case_can_store_before_and_after_runs
7. test_comparison_references_exact_run_ids
8. test_cvd_cannot_auto_replace_during_verify00
9. test_groq_request_uses_seap_user_agent
10. test_groq_request_does_not_claim_fake_windows_platform
"""

import os
import sys
import json
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

# Bootstrap sys.path
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from seap.voice.audio_verify_store import (
    AudioVerifyStore,
    sanitize_provider_response,
    audit_provider_probabilities,
    ScientificClassification
)
from seap.voice.groq_adapter import GroqAdapter, DEFAULT_SEAP_USER_AGENT
from seap.voice.contracts import (
    CVDResult,
    PipelineStatus,
    AudioQualityReport,
    AudioProvenance,
    LiveASRAuthorization
)


class TestAudioVerify00Evidence(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = AudioVerifyStore(root_dir=Path(self.temp_dir.name))
        self.sample_audio = b"RIFF....WAVEfmt ....data" + b"\x00\x01" * 100
        self.sample_audio_sha256 = hashlib.sha256(self.sample_audio).hexdigest()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_verify00_run_artifact_contains_git_and_audio_hashes(self):
        """1. Verify run.json captures git HEAD SHA, dirty flag, audio hash, and canonical hash."""
        case_id = "CASE-101"
        self.store.init_case(case_id=case_id, intended_script="I am a student")

        mock_resp = {
            "text": "I am student",
            "segments": [{"id": 0, "start": 0.0, "end": 2.0, "text": "I am student", "avg_logprob": -0.15, "no_speech_prob": 0.01}]
        }
        run_data = self.store.store_phase_run(
            case_id=case_id,
            phase="BEFORE",
            audio_bytes=self.sample_audio,
            raw_provider_resp=mock_resp
        )

        run_file = self.store.get_case_dir(case_id) / "before" / "run.json"
        self.assertTrue(run_file.exists())
        saved = json.loads(run_file.read_text(encoding="utf-8"))

        self.assertIn("git_head", saved)
        self.assertTrue(isinstance(saved["git_head"], str) and len(saved["git_head"]) > 0)
        self.assertIn("git_dirty", saved)
        self.assertIsInstance(saved["git_dirty"], bool)
        self.assertEqual(saved["audio_sha256"], self.sample_audio_sha256)
        self.assertEqual(saved["canonical_audio_sha256"], self.sample_audio_sha256)
        self.assertEqual(saved["phase"], "BEFORE")
        self.assertEqual(saved["case_id"], "CASE-101")
        self.assertTrue(saved["run_id"].startswith("RUN-CASE-101-BEFORE-"))

    def test_provider_raw_response_is_sanitized(self):
        """2. Verify secrets are stripped while verbatim structural keys are preserved without alteration."""
        raw_with_secrets = {
            "text": "Hello world",
            "authorization": "Bearer gsk_1234567890abcdef",
            "api_key": "gsk_secret_value",
            "segments": [
                {
                    "id": 0,
                    "text": "Hello world",
                    "avg_logprob": -0.22,
                    "no_speech_prob": 0.005,
                    "internal_token": "secret_abc"
                }
            ],
            "words": [
                {"word": "Hello", "start": 0.0, "end": 0.5},
                {"word": "world", "start": 0.5, "end": 1.0}
            ]
        }

        sanitized = sanitize_provider_response(raw_with_secrets)

        # Secrets redacted
        self.assertEqual(sanitized["authorization"], "[REDACTED_SECRET]")
        self.assertEqual(sanitized["api_key"], "[REDACTED_SECRET]")
        self.assertEqual(sanitized["segments"][0]["internal_token"], "[REDACTED_SECRET]")

        # Structural content intact
        self.assertEqual(sanitized["text"], "Hello world")
        self.assertEqual(sanitized["segments"][0]["avg_logprob"], -0.22)
        self.assertEqual(sanitized["segments"][0]["no_speech_prob"], 0.005)
        self.assertEqual(len(sanitized["words"]), 2)
        self.assertEqual(sanitized["words"][0]["word"], "Hello")

    def test_missing_word_probability_is_recorded_not_synthesized(self):
        """3. Verify missing word probability from provider is audited as False and NEVER synthesized."""
        # Case A: words provided without probability
        resp_no_prob = {
            "text": "I am student",
            "words": [
                {"word": "I", "start": 0.0, "end": 0.2},
                {"word": "am", "start": 0.2, "end": 0.4},
                {"word": "student", "start": 0.4, "end": 0.9}
            ],
            "segments": [{"id": 0, "start": 0.0, "end": 0.9, "text": "I am student"}]
        }
        audit_a = audit_provider_probabilities(resp_no_prob)
        self.assertFalse(audit_a["word_probability_present"])
        self.assertTrue(audit_a["raw_words_key_present"])

        case_id = "CASE-102"
        self.store.init_case(case_id=case_id, intended_script="I am a student")
        self.store.store_phase_run(
            case_id=case_id,
            phase="BEFORE",
            audio_bytes=self.sample_audio,
            raw_provider_resp=resp_no_prob
        )

        run_json = json.loads((self.store.get_case_dir(case_id) / "before" / "run.json").read_text(encoding="utf-8"))
        self.assertFalse(run_json["word_probability_present"])

        norm_json = json.loads((self.store.get_case_dir(case_id) / "before" / "normalized_asr.json").read_text(encoding="utf-8"))
        for w in norm_json["words"]:
            # Confidence must be None, NOT fake 1.0 or 0.5
            self.assertIsNone(w["confidence"], "Word confidence must not be synthesized when omitted by provider")

    def test_human_uncertain_span_is_preserved(self):
        """4. Verify human verbatim uncertain spans are recorded verbatim and not replaced with fabricated words."""
        case_id = "CASE-103"
        self.store.init_case(case_id=case_id, intended_script="technology ... I am exploring")

        uncertain_spans = [
            {
                "start_sec": 12.4,
                "end_sec": 13.8,
                "status": "UNCERTAIN",
                "human_note": "Acoustic signal between 'technology' and 'I am' contains an unclear vocal sound."
            }
        ]
        self.store.store_human_verbatim(
            case_id=case_id,
            phase="BEFORE",
            transcript="technology [unclear] I am exploring",
            reviewer_alias="Reviewer-Lead",
            uncertain_spans=uncertain_spans,
            notes="Acoustic review confirmed ambiguity"
        )

        saved = json.loads((self.store.get_case_dir(case_id) / "before" / "human_verbatim.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["uncertain_spans"]), 1)
        self.assertEqual(saved["uncertain_spans"][0]["status"], "UNCERTAIN")
        self.assertEqual(saved["uncertain_spans"][0]["start_sec"], 12.4)
        self.assertEqual(saved["uncertain_spans"][0]["end_sec"], 13.8)
        self.assertIn("unclear vocal sound", saved["uncertain_spans"][0]["human_note"])

    def test_before_after_phases_are_not_overwritten(self):
        """5. Verify writing an AFTER run does not overwrite BEFORE, and duplicate phase writes fail closed."""
        case_id = "CASE-104"
        self.store.init_case(case_id=case_id, intended_script="I am a student")

        resp_before = {"text": "I am student", "segments": []}
        resp_after = {"text": "I am a student", "segments": []}

        # Store BEFORE
        self.store.store_phase_run(case_id=case_id, phase="BEFORE", audio_bytes=self.sample_audio, raw_provider_resp=resp_before)

        # Attempting duplicate BEFORE without force must raise FileExistsError
        with self.assertRaises(FileExistsError):
            self.store.store_phase_run(case_id=case_id, phase="BEFORE", audio_bytes=self.sample_audio, raw_provider_resp=resp_before)

        # Store AFTER
        self.store.store_phase_run(case_id=case_id, phase="AFTER", audio_bytes=self.sample_audio, raw_provider_resp=resp_after)

        before_run = json.loads((self.store.get_case_dir(case_id) / "before" / "run.json").read_text(encoding="utf-8"))
        after_run = json.loads((self.store.get_case_dir(case_id) / "after" / "run.json").read_text(encoding="utf-8"))

        self.assertEqual(before_run["phase"], "BEFORE")
        self.assertEqual(after_run["phase"], "AFTER")
        self.assertNotEqual(before_run["run_id"], after_run["run_id"])

    def test_same_case_can_store_before_and_after_runs(self):
        """6. Verify a single case directory stores both BEFORE and AFTER artifacts concurrently."""
        case_id = "CASE-105"
        self.store.init_case(case_id=case_id, intended_script="Speech technology")

        self.store.store_phase_run(case_id=case_id, phase="BEFORE", audio_bytes=self.sample_audio, raw_provider_resp={"text": "Speech technology", "segments": []})
        self.store.store_phase_run(case_id=case_id, phase="AFTER", audio_bytes=self.sample_audio, raw_provider_resp={"text": "Speech technology", "segments": []})

        case_dir = self.store.get_case_dir(case_id)
        self.assertTrue((case_dir / "before" / "run.json").exists())
        self.assertTrue((case_dir / "before" / "normalized_asr.json").exists())
        self.assertTrue((case_dir / "after" / "run.json").exists())
        self.assertTrue((case_dir / "after" / "normalized_asr.json").exists())
        self.assertTrue((case_dir / "case_manifest.json").exists())

    def test_comparison_references_exact_run_ids(self):
        """7. Verify before_after_comparison.json references exact before_run_id and after_run_id."""
        case_id = "CASE-106"
        self.store.init_case(case_id=case_id, intended_script="I am a student", target_spans=["I am a student"])

        run_b = self.store.store_phase_run(case_id=case_id, phase="BEFORE", audio_bytes=self.sample_audio, raw_provider_resp={"text": "I am student", "segments": []})
        run_a = self.store.store_phase_run(case_id=case_id, phase="AFTER", audio_bytes=self.sample_audio, raw_provider_resp={"text": "I am a student", "segments": []})

        self.store.store_human_verbatim(case_id=case_id, phase="BEFORE", transcript="I am student", reviewer_alias="Lead")
        self.store.store_human_verbatim(case_id=case_id, phase="AFTER", transcript="I am a student", reviewer_alias="Lead")
        self.store.store_reviewer_feedback(case_id=case_id, reviewer_alias="Lead", classification="SPEAKER_ERROR", feedback_to_speaker="Pronounce 'a'")

        comp = self.store.build_comparison(case_id=case_id)

        self.assertEqual(comp["before_run_id"], run_b["run_id"])
        self.assertEqual(comp["after_run_id"], run_a["run_id"])
        self.assertEqual(comp["before_asr"], "I am student")
        self.assertEqual(comp["after_asr"], "I am a student")
        self.assertEqual(comp["target_span_outcomes"][0]["target_span"], "I am a student")
        self.assertTrue(comp["target_span_outcomes"][0]["improved_in_after"])

    def test_cvd_cannot_auto_replace_during_verify00(self):
        """8. Verify CVD safety invariant: during VERIFY00, resolved_transcript must equal baseline_transcript."""
        case_id = "CASE-107"
        self.store.init_case(case_id=case_id, intended_script="I am a student")

        # Create a mock CVD result claiming live replacement from "I am student" to "I am a student"
        fake_cvd_result = {
            "utterance_id": "RUN-TEST",
            "is_shadow": False,
            "baseline_transcript": "I am student",
            "resolved_transcript": "I am a student",  # FORBIDDEN LIVE REPLACEMENT
            "decisions": [
                {
                    "span_id": "SPAN-1",
                    "status": "SELECT_ALTERNATIVE",
                    "selected_text": "a student"
                }
            ]
        }

        self.store.store_phase_run(
            case_id=case_id,
            phase="BEFORE",
            audio_bytes=self.sample_audio,
            raw_provider_resp={"text": "I am student", "segments": []},
            cvd_result=fake_cvd_result
        )

        cvd_file = self.store.get_case_dir(case_id) / "before" / "cvd_result.json"
        saved_cvd = json.loads(cvd_file.read_text(encoding="utf-8"))

        # Invariant enforced by AudioVerifyStore:
        self.assertTrue(saved_cvd["is_shadow"])
        self.assertEqual(saved_cvd["resolved_transcript"], "I am student")
        self.assertEqual(saved_cvd["resolved_transcript"], saved_cvd["baseline_transcript"])
        self.assertTrue(saved_cvd["advisory_only"])
        self.assertTrue(saved_cvd["automatic_replacement_blocked"])

    @patch("urllib.request.urlopen")
    def test_groq_request_uses_seap_user_agent(self, mock_urlopen):
        """9. Verify GroqAdapter requests strictly send User-Agent: SEAP-Voice-Client/1.0."""
        # Mock urlopen response
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps({"text": "test transcript", "segments": []}).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp
        mock_urlopen.return_value = mock_resp

        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=10
        )
        adapter = GroqAdapter(api_key="gsk_test1234567890abcdef", authorization=auth)
        adapter.transcribe(b"fake audio bytes", filename="test.wav")

        self.assertTrue(mock_urlopen.called)
        req = mock_urlopen.call_args[0][0]

        # Check User-Agent header (urllib normalizes header keys)
        ua = req.get_header("User-agent")
        self.assertEqual(ua, "SEAP-Voice-Client/1.0")
        self.assertEqual(adapter.user_agent, DEFAULT_SEAP_USER_AGENT)

    @patch("urllib.request.urlopen")
    def test_groq_request_does_not_claim_fake_windows_platform(self, mock_urlopen):
        """10. Verify GroqAdapter requests do not claim fake Windows/Linux platforms."""
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps({"text": "test transcript", "segments": []}).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp
        mock_urlopen.return_value = mock_resp

        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=10
        )
        adapter = GroqAdapter(api_key="gsk_test1234567890abcdef", authorization=auth)
        adapter.transcribe(b"fake audio bytes", filename="test.wav")

        req = mock_urlopen.call_args[0][0]
        ua = req.get_header("User-agent")

        # Zero fake OS platform claims
        self.assertNotIn("Windows", ua)
        self.assertNotIn("Win64", ua)
        self.assertNotIn("NT 10.0", ua)
        self.assertNotIn("Linux", ua)
        self.assertNotIn("Darwin", ua)


if __name__ == "__main__":
    unittest.main()
