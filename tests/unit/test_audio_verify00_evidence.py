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
import io
import wave
import json
import hashlib
import tempfile
import argparse
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
import subprocess

# Bootstrap sys.path
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from seap.voice.audio_verify_store import (
    AudioVerifyStore,
    DEFAULT_VERIFY00_DIR,
    sanitize_provider_response,
    audit_provider_probabilities,
    validate_uncertain_span,
    ScientificClassification,
    FieldAttributionSource,
    VALID_ATTRIBUTION_SOURCES
)
from seap.voice.groq_adapter import GroqAdapter, GroqASRError, DEFAULT_SEAP_USER_AGENT
from seap.voice.provider_budget import ProviderCallBudget, PersistentProviderBudget
from seap.voice.contracts import (
    CVDResult,
    PipelineStatus,
    AudioQualityReport,
    AudioProvenance,
    LiveASRAuthorization
)
from tools.audio_verify00_runner import cmd_run_phase


class TestAudioVerify00Evidence(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = AudioVerifyStore(root_dir=Path(self.temp_dir.name))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x01" * 100)
        self.sample_audio = buf.getvalue()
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

    @patch("urllib.request.urlopen")
    def test_authorization_fail_closed_missing_consent(self, mock_urlopen):
        """11. Verify authorization fail-closed: missing user consent blocks provider transport (P0-01)."""
        auth = LiveASRAuthorization(
            consent_granted=False,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=5
        )
        self.assertFalse(auth.authorized)
        adapter = GroqAdapter(api_key="gsk_valid_test_key_12345", authorization=auth)
        with self.assertRaises(GroqASRError) as ctx:
            adapter.transcribe(b"dummy audio", filename="test.wav")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("UNAUTHORIZED", str(ctx.exception))
        self.assertEqual(mock_urlopen.call_count, 0)

    @patch("urllib.request.urlopen")
    def test_authorization_fail_closed_provider_policy_disabled(self, mock_urlopen):
        """12. Verify authorization fail-closed: provider_allowed=False blocks transport (P0-01)."""
        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=False,
            budget_reserved=True,
            budget_remaining=5
        )
        self.assertFalse(auth.authorized)
        adapter = GroqAdapter(api_key="gsk_valid_test_key_12345", authorization=auth)
        with self.assertRaises(GroqASRError) as ctx:
            adapter.transcribe(b"dummy audio", filename="test.wav")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("UNAUTHORIZED", str(ctx.exception))
        self.assertEqual(mock_urlopen.call_count, 0)

    @patch("urllib.request.urlopen")
    def test_authorization_fail_closed_budget_exhausted(self, mock_urlopen):
        """13. Verify authorization fail-closed: exhausted budget blocks provider call (P0-01)."""
        budget = ProviderCallBudget(initial_budget=0)
        self.assertFalse(budget.reserve_call())
        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=True,
            budget_reserved=False,
            budget_remaining=0
        )
        self.assertFalse(auth.authorized)
        adapter = GroqAdapter(api_key="gsk_valid_test_key_12345", authorization=auth, budget=budget)
        with self.assertRaises(GroqASRError) as ctx:
            adapter.transcribe(b"dummy audio", filename="test.wav")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(mock_urlopen.call_count, 0)

    @patch("urllib.request.urlopen")
    def test_authorization_order_valid_state_allows_call(self, mock_urlopen):
        """14. Verify authorization order: valid consent, policy, and reserved budget allows transport (P0-01)."""
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps({"text": "authorized success", "segments": []}).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp
        mock_urlopen.return_value = mock_resp

        budget = ProviderCallBudget(initial_budget=5)
        reserved = budget.reserve_call()
        self.assertTrue(reserved)
        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=budget.get_remaining()
        )
        self.assertTrue(auth.authorized)

        adapter = GroqAdapter(api_key="gsk_valid_test_key_12345", authorization=auth, budget=budget)
        resp = adapter.transcribe(b"valid bytes", filename="test.wav")
        self.assertEqual(resp["text"], "authorized success")
        self.assertEqual(mock_urlopen.call_count, 1)

    def test_source_and_canonical_provenance_separation(self):
        """15. Verify source audio and canonical audio have separate hashes, refs, and bytes (P1-01)."""
        case_id = "CASE-108"
        self.store.init_case(case_id=case_id, intended_script="Testing provenance")

        source_bytes = b"SOURCE_RAW_WEBM_OPUS_CONTAINER_12345"
        canon_buf = io.BytesIO()
        with wave.open(canon_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x02" * 160)
        canon_bytes = canon_buf.getvalue()

        source_sha = hashlib.sha256(source_bytes).hexdigest()
        canon_sha = hashlib.sha256(canon_bytes).hexdigest()
        self.assertNotEqual(source_sha, canon_sha)

        # Write dummy files to evidence store
        ev_dir = _REPO_ROOT / "demo_app" / "evidence_store"
        ev_dir.mkdir(parents=True, exist_ok=True)
        (ev_dir / f"{source_sha}.raw").write_bytes(source_bytes)
        (ev_dir / f"{canon_sha}.raw").write_bytes(canon_bytes)

        run_info = self.store.store_phase_run(
            case_id=case_id,
            phase="BEFORE",
            audio_bytes=source_bytes,
            canonical_audio_bytes=canon_bytes,
            raw_provider_resp={"text": "hello", "segments": []}
        )

        run_file = self.store.get_case_dir(case_id) / "before" / "run.json"
        saved = json.loads(run_file.read_text(encoding="utf-8"))

        self.assertEqual(saved["source_audio_sha256"], source_sha)
        self.assertEqual(saved["canonical_audio_sha256"], canon_sha)
        self.assertNotEqual(saved["source_audio_sha256"], saved["canonical_audio_sha256"])
        self.assertIn(source_sha, saved["source_audio_store_ref"])
        self.assertIn(canon_sha, saved["canonical_audio_store_ref"])

        # Check invariant: ref bytes resolve and match respective hashes
        resolved_source = (_REPO_ROOT / saved["source_audio_store_ref"]).read_bytes()
        resolved_canon = (_REPO_ROOT / saved["canonical_audio_store_ref"]).read_bytes()
        self.assertEqual(hashlib.sha256(resolved_source).hexdigest(), source_sha)
        self.assertEqual(hashlib.sha256(resolved_canon).hexdigest(), canon_sha)

    def test_uncertain_span_validation_rejections(self):
        """16. Verify strict UNCERTAIN span timestamp validation rejects invalid types and bounds (P1-02)."""
        # Non-dict
        with self.assertRaises(TypeError):
            validate_uncertain_span("not a dict")

        # Wrong status
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "OTHER", "start_sec": 1.0, "end_sec": 2.0, "human_note": "note"})

        # Missing timestamps
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": 1.0, "human_note": "note"})
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "end_sec": 2.0, "human_note": "note"})

        # Bool timestamps (subclass of int in Python)
        with self.assertRaises(TypeError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": True, "end_sec": 2.0, "human_note": "note"})
        with self.assertRaises(TypeError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": 1.0, "end_sec": False, "human_note": "note"})

        # String timestamps
        with self.assertRaises(TypeError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": "1.0", "end_sec": 2.0, "human_note": "note"})

        # NaN / Infinity
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": float("nan"), "end_sec": 2.0, "human_note": "note"})
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": 1.0, "end_sec": float("inf"), "human_note": "note"})

        # Negative start
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": -0.5, "end_sec": 2.0, "human_note": "note"})

        # Equal start and end
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": 2.0, "end_sec": 2.0, "human_note": "note"})

        # Inverted timing (end < start)
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": 5.0, "end_sec": 2.0, "human_note": "note"})

        # Exceeding authoritative duration (strict: even 0.001s exceeds duration)
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": 1.0, "end_sec": 15.0, "human_note": "note"}, audio_duration=10.0)
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": 1.0, "end_sec": 10.001, "human_note": "note"}, audio_duration=10.0)

        # Missing or empty note
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": 1.0, "end_sec": 2.0, "human_note": ""})
        with self.assertRaises(ValueError):
            validate_uncertain_span({"status": "UNCERTAIN", "start_sec": 1.0, "end_sec": 2.0, "human_note": "   "})

        # Valid span passes
        valid = validate_uncertain_span({"status": "UNCERTAIN", "start_sec": 1.5, "end_sec": 3.0, "human_note": "Unclear syllable"}, audio_duration=5.0)
        self.assertEqual(valid["start_sec"], 1.5)
        self.assertEqual(valid["end_sec"], 3.0)
        self.assertEqual(valid["human_note"], "Unclear syllable")

    def test_unresolved_notes_stored_separately_from_spans(self):
        """17. Verify unresolved notes without timestamps are stored separately from resolved spans (P1-02)."""
        case_id = "CASE-109"
        self.store.init_case(case_id=case_id, intended_script="Uncertain note test")

        self.store.store_human_verbatim(
            case_id=case_id,
            phase="BEFORE",
            transcript="Testing unresolved note storage",
            reviewer_alias="Lead Reviewer",
            uncertain_spans=[],
            unresolved_notes=["Ambiguous low-volume vocalization heard around mid-utterance."]
        )

        saved = json.loads((self.store.get_case_dir(case_id) / "before" / "human_verbatim.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["uncertain_spans"], [])
        self.assertEqual(len(saved["unresolved_notes"]), 1)
        self.assertEqual(saved["unresolved_notes"][0]["note"], "Ambiguous low-volume vocalization heard around mid-utterance.")
        self.assertEqual(saved["unresolved_notes"][0]["source"], "HUMAN_OBSERVATION")

    def test_immutable_evidence_retake_does_not_overwrite(self):
        """18. Verify duplicate phase run is rejected and retake creates new immutable identity (P1-03)."""
        case_id = "CASE-110"
        self.store.init_case(case_id=case_id, intended_script="Immutable evidence test")

        run_r1 = self.store.store_phase_run(
            case_id=case_id,
            phase="BEFORE",
            audio_bytes=self.sample_audio,
            raw_provider_resp={"text": "First attempt", "segments": []}
        )

        # Destructive overwrite attempt must fail even if force=True
        with self.assertRaises(FileExistsError):
            self.store.store_phase_run(
                case_id=case_id,
                phase="BEFORE",
                audio_bytes=self.sample_audio,
                raw_provider_resp={"text": "Overwrite attempt", "segments": []},
                force=True
            )

        # Retake identity BEFORE-R2 succeeds
        retake_audio = self.sample_audio + b"RETAKE_EXTRA_BYTES"
        run_r2 = self.store.store_phase_run(
            case_id=case_id,
            phase="BEFORE-R2",
            audio_bytes=retake_audio,
            raw_provider_resp={"text": "Second attempt", "segments": []}
        )

        # Original BEFORE remains unchanged
        case_dir = self.store.get_case_dir(case_id)
        original_run = json.loads((case_dir / "before" / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(original_run["run_id"], run_r1["run_id"])
        self.assertEqual(original_run["audio_sha256"], self.sample_audio_sha256)

        # Retake is addressable in its own directory
        retake_run = json.loads((case_dir / "before-r2" / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(retake_run["phase"], "BEFORE-R2")
        self.assertEqual(retake_run["run_id"], run_r2["run_id"])
        self.assertNotEqual(original_run["run_id"], retake_run["run_id"])

    def test_audio1_historical_field_level_attribution(self):
        """19. Verify Audio 1 (CASE-001) historical evidence contains required field-level attribution (P1-04)."""
        case1_run_path = DEFAULT_VERIFY00_DIR / "CASE-001" / "before" / "run.json"
        self.assertTrue(case1_run_path.exists(), "CASE-001/before/run.json must exist")

        data = json.loads(case1_run_path.read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "PARTIAL_HISTORICAL")
        self.assertIn("field_level_attribution", data)
        attrs = data["field_level_attribution"]

        required_fields = [
            "duration_sec",
            "segment_count",
            "word_count",
            "segment_avg_logprob_present",
            "no_speech_prob_present",
            "canonical_audio_sha256",
            "source_audio_sha256",
            "timestamp_granularities_requested"
        ]
        for field in required_fields:
            self.assertIn(field, attrs, f"Historical attribution missing required field: {field}")
            entry = attrs[field]
            self.assertIn("value", entry)
            self.assertIn("source", entry)
            self.assertIn(entry["source"], VALID_ATTRIBUTION_SOURCES)

        # Verify semantics: machine truth vs human observation vs unknown source
        self.assertEqual(attrs["canonical_audio_sha256"]["source"], FieldAttributionSource.MACHINE_EVIDENCE.value)
        self.assertEqual(attrs["source_audio_sha256"]["source"], FieldAttributionSource.UNKNOWN.value)
        self.assertIsNone(attrs["source_audio_sha256"]["value"])
        self.assertIsNone(data["source_audio_sha256"])
        self.assertIsNone(data["source_audio_store_ref"])
        self.assertEqual(data["audio_sha256"], data["canonical_audio_sha256"])
        self.assertEqual(attrs["duration_sec"]["source"], FieldAttributionSource.HUMAN_OBSERVATION.value)
        self.assertEqual(attrs["segment_count"]["source"], FieldAttributionSource.HUMAN_OBSERVATION.value)

    def test_cvd_no_confidence_behavior(self):
        """20. Verify CVD safety invariant: missing word confidence forces advisory/shadow mode without auto-replacement."""
        case_id = "CASE-111"
        self.store.init_case(case_id=case_id, intended_script="CVD invariant check")

        resp_no_conf = {
            "text": "spoken words without probability",
            "segments": [{"id": 0, "start": 0.0, "end": 2.0, "text": "spoken words without probability"}]
        }

        self.store.store_phase_run(
            case_id=case_id,
            phase="BEFORE",
            audio_bytes=self.sample_audio,
            raw_provider_resp=resp_no_conf
        )

        cvd_file = self.store.get_case_dir(case_id) / "before" / "cvd_result.json"
        saved = json.loads(cvd_file.read_text(encoding="utf-8"))

        self.assertTrue(saved["is_shadow"])
        self.assertTrue(saved["advisory_only"])
        self.assertTrue(saved["automatic_replacement_blocked"])
        self.assertEqual(saved["resolved_transcript"], "spoken words without probability")
        self.assertEqual(saved["resolved_transcript"], saved["baseline_transcript"])

    def test_persistent_provider_budget_lifecycle(self):
        """21. Verify PersistentProviderBudget atomically decrements quota and fails closed at 0 (D-01)."""
        budget_path = Path(self.temp_dir.name) / ".session_budget.json"
        budget = PersistentProviderBudget.create_budget_file(budget_path, total_calls=2)
        self.assertEqual(budget.get_remaining(), 2)

        # First reservation succeeds
        self.assertTrue(budget.reserve_call())
        self.assertEqual(budget.get_remaining(), 1)

        # Second reservation succeeds
        self.assertTrue(budget.reserve_call())
        self.assertEqual(budget.get_remaining(), 0)

        # Third reservation fails closed
        self.assertFalse(budget.reserve_call())
        self.assertEqual(budget.get_remaining(), 0)

        # On-disk state is synchronized
        disk_data = json.loads(budget_path.read_text(encoding="utf-8"))
        self.assertEqual(disk_data["remaining_calls"], 0)
        self.assertEqual(disk_data["consumed_calls"], 2)

    def test_persistent_provider_budget_missing_file_fails_closed(self):
        """22. Verify PersistentProviderBudget with missing or corrupt file fails closed with 0 budget (D-01)."""
        non_existent = Path(self.temp_dir.name) / "does_not_exist_budget.json"
        budget = PersistentProviderBudget(non_existent)
        self.assertEqual(budget.get_remaining(), 0)
        self.assertFalse(budget.reserve_call())

    def test_human_verbatim_immutability_and_revisions(self):
        """23. Verify human verbatim evidence is immutable; overwrites are rejected and revisions succeed (D-06)."""
        case_id = "CASE-120"
        self.store.init_case(case_id=case_id, intended_script="Test human immutability")

        # Initial write
        res1 = self.store.store_human_verbatim(
            case_id=case_id,
            phase="BEFORE",
            transcript="First heard version",
            reviewer_alias="Reviewer 1"
        )
        self.assertEqual(res1["revision"], 1)
        human_file = self.store.get_case_dir(case_id) / "before" / "human_verbatim.json"
        self.assertTrue(human_file.exists())
        initial_bytes = human_file.read_bytes()

        # Second write with same identity fails closed
        with self.assertRaises(FileExistsError):
            self.store.store_human_verbatim(
                case_id=case_id,
                phase="BEFORE",
                transcript="Attempted overwrite version",
                reviewer_alias="Reviewer 2"
            )

        # Verify initial file was NOT mutated
        self.assertEqual(human_file.read_bytes(), initial_bytes)

        # Revision write succeeds and has distinct identity
        res2 = self.store.store_human_verbatim(
            case_id=case_id,
            phase="BEFORE",
            transcript="Corrected second review version",
            reviewer_alias="Reviewer 2",
            revision=2
        )
        self.assertEqual(res2["revision"], 2)
        r2_file = self.store.get_case_dir(case_id) / "before" / "human_verbatim-r2.json"
        self.assertTrue(r2_file.exists())
        self.assertEqual(human_file.read_bytes(), initial_bytes)

    def test_reviewer_assessment_immutability_and_revisions(self):
        """24. Verify reviewer assessment evidence is immutable; overwrites are rejected and revisions succeed (D-06)."""
        case_id = "CASE-121"
        self.store.init_case(case_id=case_id, intended_script="Test reviewer immutability")

        res1 = self.store.store_reviewer_feedback(
            case_id=case_id,
            reviewer_alias="Reviewer 1",
            classification="SPEAKER_ERROR",
            feedback_to_speaker="Speak clearly"
        )
        self.assertEqual(res1["revision"], 1)
        assessment_file = self.store.get_case_dir(case_id) / "feedback" / "reviewer_assessment.json"
        self.assertTrue(assessment_file.exists())
        initial_bytes = assessment_file.read_bytes()

        # Second write with same identity fails closed
        with self.assertRaises(FileExistsError):
            self.store.store_reviewer_feedback(
                case_id=case_id,
                reviewer_alias="Reviewer 2",
                classification="ASR_ERROR",
                feedback_to_speaker="New feedback"
            )
        self.assertEqual(assessment_file.read_bytes(), initial_bytes)

        # Revision write succeeds
        res2 = self.store.store_reviewer_feedback(
            case_id=case_id,
            reviewer_alias="Reviewer 2",
            classification="ASR_ERROR",
            feedback_to_speaker="New feedback",
            revision=2
        )
        self.assertEqual(res2["revision"], 2)
        r2_file = self.store.get_case_dir(case_id) / "feedback" / "reviewer_assessment-r2.json"
        self.assertTrue(r2_file.exists())
        self.assertEqual(assessment_file.read_bytes(), initial_bytes)

    def _create_test_audio_file(self) -> Path:
        """Helper to create a valid 16kHz mono WAV file on disk."""
        import wave, struct
        audio_path = Path(self.temp_dir.name) / "test_valid.wav"
        with wave.open(str(audio_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(struct.pack("<h", 100) * 16000)
        return audio_path

    @patch("urllib.request.urlopen")
    def test_cmd_run_phase_no_consent_fails_closed(self, mock_urlopen):
        """25. Verify cmd_run_phase rejects live transport when consent is False (D-02)."""
        audio_file = self._create_test_audio_file()
        ns = argparse.Namespace(
            case_id="CASE-122",
            phase="BEFORE",
            audio_file=str(audio_file),
            simulate=False,
            mock_text="",
            consent_live_cloud=False,
            budget_file=None,
            force=False
        )
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_key", "SEAP_ENABLE_LIVE_ASR": "true"}):
            with self.assertRaises(SystemExit) as ctx:
                cmd_run_phase(ns, self.store)
            self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(mock_urlopen.call_count, 0)

    @patch("urllib.request.urlopen")
    def test_cmd_run_phase_policy_disabled_fails_closed(self, mock_urlopen):
        """26. Verify cmd_run_phase rejects live transport when SEAP_ENABLE_LIVE_ASR is false (D-02)."""
        audio_file = self._create_test_audio_file()
        ns = argparse.Namespace(
            case_id="CASE-123",
            phase="BEFORE",
            audio_file=str(audio_file),
            simulate=False,
            mock_text="",
            consent_live_cloud=True,
            budget_file=None,
            force=False
        )
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_key", "SEAP_ENABLE_LIVE_ASR": "false"}):
            with self.assertRaises(SystemExit) as ctx:
                cmd_run_phase(ns, self.store)
            self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(mock_urlopen.call_count, 0)

    @patch("urllib.request.urlopen")
    def test_cmd_run_phase_budget_unavailable_fails_closed(self, mock_urlopen):
        """27. Verify cmd_run_phase rejects live transport when no external budget is supplied (D-01, D-02)."""
        audio_file = self._create_test_audio_file()
        ns = argparse.Namespace(
            case_id="CASE-124",
            phase="BEFORE",
            audio_file=str(audio_file),
            simulate=False,
            mock_text="",
            consent_live_cloud=True,
            budget_file=None,
            force=False
        )
        env_vars = {"GROQ_API_KEY": "gsk_test_key", "SEAP_ENABLE_LIVE_ASR": "true"}
        with patch.dict(os.environ, env_vars, clear=False):
            if "SEAP_LIVE_ASR_BUDGET_FILE" in os.environ:
                del os.environ["SEAP_LIVE_ASR_BUDGET_FILE"]
            with self.assertRaises(SystemExit) as ctx:
                cmd_run_phase(ns, self.store, budget=None)
            self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(mock_urlopen.call_count, 0)

    @patch("urllib.request.urlopen")
    def test_cmd_run_phase_budget_exhausted_fails_closed(self, mock_urlopen):
        """28. Verify cmd_run_phase rejects live transport when budget has 0 remaining (D-01, D-02)."""
        audio_file = self._create_test_audio_file()
        ns = argparse.Namespace(
            case_id="CASE-125",
            phase="BEFORE",
            audio_file=str(audio_file),
            simulate=False,
            mock_text="",
            consent_live_cloud=True,
            budget_file=None,
            force=False
        )
        exhausted_budget = ProviderCallBudget(initial_budget=0)
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_key", "SEAP_ENABLE_LIVE_ASR": "true"}):
            with self.assertRaises(SystemExit) as ctx:
                cmd_run_phase(ns, self.store, budget=exhausted_budget)
            self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(mock_urlopen.call_count, 0)

    @patch("urllib.request.urlopen")
    def test_cmd_run_phase_valid_external_budget_invokes_provider_once(self, mock_urlopen):
        """29. Verify cmd_run_phase with valid consent, policy, and budget invokes provider exactly once (D-01, D-02)."""
        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps({
            "text": "Live verified transcript",
            "segments": [{"id": 0, "start": 0.0, "end": 1.0, "text": "Live verified transcript", "avg_logprob": -0.1, "no_speech_prob": 0.01}],
            "words": [{"word": "Live", "start": 0.0, "end": 0.3}, {"word": "verified", "start": 0.3, "end": 0.7}]
        }).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp
        mock_urlopen.return_value = mock_resp

        audio_file = self._create_test_audio_file()
        case_id = "CASE-126"
        self.store.init_case(case_id=case_id, intended_script="Live verified transcript")

        budget_path = Path(self.temp_dir.name) / "auth_budget.json"
        budget = PersistentProviderBudget.create_budget_file(budget_path, total_calls=1)

        ns = argparse.Namespace(
            case_id=case_id,
            phase="BEFORE",
            audio_file=str(audio_file),
            simulate=False,
            mock_text="",
            consent_live_cloud=True,
            budget_file=str(budget_path),
            force=False
        )
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_key", "SEAP_ENABLE_LIVE_ASR": "true"}):
            cmd_run_phase(ns, self.store, budget=budget)

        self.assertEqual(mock_urlopen.call_count, 1)
        self.assertEqual(budget.get_remaining(), 0)

        # Verify run.json was stored
        run_file = self.store.get_case_dir(case_id) / "before" / "run.json"
        self.assertTrue(run_file.exists())
        run_data = json.loads(run_file.read_text(encoding="utf-8"))
        self.assertEqual(run_data["audio_sha256"], run_data["canonical_audio_sha256"])

    def test_persistent_provider_budget_multiprocess_contention_single_unit(self):
        """30. Verify PersistentProviderBudget eliminates double-reservation across concurrent OS processes (E-01, E-02)."""
        worker_code = (
            "import sys\n"
            "from seap.voice.provider_budget import PersistentProviderBudget\n"
            "budget = PersistentProviderBudget(sys.argv[1])\n"
            "res = budget.reserve_call()\n"
            "print('SUCCESS' if res else 'REJECTED')\n"
        )
        repo_root = Path(__file__).resolve().parent.parent.parent
        env = dict(os.environ)
        env["PYTHONPATH"] = str(repo_root / "src")

        for iteration in range(5):
            budget_path = Path(self.temp_dir.name) / f"contention_single_{iteration}.json"
            PersistentProviderBudget.create_budget_file(budget_path, total_calls=1)

            proc1 = subprocess.Popen(
                [sys.executable, "-c", worker_code, str(budget_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env
            )
            proc2 = subprocess.Popen(
                [sys.executable, "-c", worker_code, str(budget_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env
            )

            out1, err1 = proc1.communicate()
            out2, err2 = proc2.communicate()

            self.assertEqual(proc1.returncode, 0, f"proc1 stderr: {err1}")
            self.assertEqual(proc2.returncode, 0, f"proc2 stderr: {err2}")

            results = [out1.strip(), out2.strip()]
            self.assertEqual(results.count("SUCCESS"), 1, f"Iteration {iteration}: {results}")
            self.assertEqual(results.count("REJECTED"), 1, f"Iteration {iteration}: {results}")

            data = json.loads(budget_path.read_text(encoding="utf-8"))
            self.assertEqual(data["remaining_calls"], 0)
            self.assertEqual(data["consumed_calls"], 1)

    def test_persistent_provider_budget_multiprocess_contention_n_units(self):
        """31. Verify PersistentProviderBudget enforces N-capacity across M concurrent OS processes (M > N) (E-01, E-02)."""
        worker_code = (
            "import sys\n"
            "from seap.voice.provider_budget import PersistentProviderBudget\n"
            "budget = PersistentProviderBudget(sys.argv[1])\n"
            "res = budget.reserve_call()\n"
            "print('SUCCESS' if res else 'REJECTED')\n"
        )
        repo_root = Path(__file__).resolve().parent.parent.parent
        env = dict(os.environ)
        env["PYTHONPATH"] = str(repo_root / "src")

        n_units = 3
        m_processes = 7

        budget_path = Path(self.temp_dir.name) / "contention_m_gt_n.json"
        PersistentProviderBudget.create_budget_file(budget_path, total_calls=n_units)

        procs = [
            subprocess.Popen(
                [sys.executable, "-c", worker_code, str(budget_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env
            )
            for _ in range(m_processes)
        ]

        outputs = []
        for i, p in enumerate(procs):
            out, err = p.communicate()
            self.assertEqual(p.returncode, 0, f"Process {i} stderr: {err}")
            outputs.append(out.strip())

        self.assertEqual(outputs.count("SUCCESS"), n_units)
        self.assertEqual(outputs.count("REJECTED"), m_processes - n_units)

        data = json.loads(budget_path.read_text(encoding="utf-8"))
        self.assertEqual(data["remaining_calls"], 0)
        self.assertEqual(data["consumed_calls"], n_units)


if __name__ == "__main__":
    unittest.main()

