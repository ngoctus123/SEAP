"""Unit tests verifying SEAP Audit Remediation Batch 01 (F01 - F08).

Covers:
- F01: Static route traversal prevention in demo_app/app.py
- F02: Append-only exclusive file persistence and collision avoidance in PronunciationService
- F03: Run record schema & trusted store enforcement in PronunciationService
- F04: StudentCorrector raw transcript preservation & Vietnamese reduplication accuracy
- F08: HTTP Ingress Content-Length validation and body limits
"""

import os
import io
import json
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from demo_app.app import SEAPHandler, STATIC_ROOT, MAX_AUDIO_BODY_BYTES, MAX_JSON_BODY_BYTES
from seap.voice.student_corrector import StudentCorrector, VIETNAMESE_REDUPLICATIONS
from seap.pronunciation.service import PronunciationService
from seap.pronunciation.acoustic_adapter import FixtureAcousticAdapter
from seap.pronunciation.contracts import (
    CanonicalizationProvenance,
    InvalidProvenanceError,
    OperatingMode,
)


class TestAuditBatch01Remediation(unittest.TestCase):
    """Regression test suite for Batch 01 audit remediation."""

    def setUp(self):
        self.repo_root = Path(__file__).resolve().parents[2]
        self.temp_dir = tempfile.TemporaryDirectory(prefix="seap_batch01_test_")
        self.test_dir = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    # --- F01: Static Route Path Traversal Hardening ---
    def test_f01_static_traversal_parent_directory_rejected(self):
        """Verify requesting /static/../../README.md returns 404 and does not leak repo files."""
        handler = SEAPHandler.__new__(SEAPHandler)
        handler.headers = {}
        handler.path = "/static/../../README.md"
        handler.wfile = io.BytesIO()

        response_codes = []
        handler.send_response = lambda code: response_codes.append(code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        handler.send_error = lambda code, msg=None: response_codes.append(code)

        handler.do_GET()

        self.assertNotIn(200, response_codes)
        self.assertIn(404, response_codes)
        # Verify no file content was written to wfile
        self.assertEqual(len(handler.wfile.getvalue()), 0)

    def test_f01_static_traversal_url_encoded_rejected(self):
        """Verify URL-encoded traversal %2e%2e/%2e%2e/README.md is rejected."""
        handler = SEAPHandler.__new__(SEAPHandler)
        handler.headers = {}
        handler.path = "/static/%2e%2e/%2e%2e/README.md"
        handler.wfile = io.BytesIO()

        response_codes = []
        handler.send_response = lambda code: response_codes.append(code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        handler.send_error = lambda code, msg=None: response_codes.append(code)

        handler.do_GET()

        self.assertNotIn(200, response_codes)
        self.assertIn(404, response_codes)
        self.assertEqual(len(handler.wfile.getvalue()), 0)

    def test_f01_static_legitimate_file_served(self):
        """Verify valid files within static directory are served normally."""
        fixture_file = Path(STATIC_ROOT) / "fixtures" / "seap_intro_fixture.wav"
        if not fixture_file.is_file():
            self.skipTest("Fixture wav not present on disk")

        handler = SEAPHandler.__new__(SEAPHandler)
        handler.headers = {}
        handler.path = "/static/fixtures/seap_intro_fixture.wav"
        handler.wfile = io.BytesIO()

        response_codes = []
        handler.send_response = lambda code: response_codes.append(code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        handler.send_error = lambda code, msg=None: response_codes.append(code)

        handler.do_GET()

        self.assertIn(200, response_codes)
        self.assertGreater(len(handler.wfile.getvalue()), 0)

    # --- F02: Append-Only Evidence Persistence Collision Prevention ---
    def test_f02_append_only_collisions_create_distinct_revisions(self):
        """Verify multiple persists with identical analysis ID and timestamp do not overwrite."""
        service = PronunciationService(
            acoustic_adapter=FixtureAcousticAdapter(),
            evidence_base_dir=self.test_dir
        )

        result = SimpleNamespace(
            pronunciation_analysis_id="AUDIT_RUN_COLLISION",
            to_dict=lambda: {"revision": 1}
        )
        first_path = service._persist_evidence(result)

        class FixedDateTime:
            @staticmethod
            def now(tz=None):
                return SimpleNamespace(timestamp=lambda: 1700000000)

        with patch("seap.pronunciation.service.datetime.datetime", FixedDateTime):
            result.to_dict = lambda: {"revision": 2}
            second_path = service._persist_evidence(result)

            result.to_dict = lambda: {"revision": 3}
            third_path = service._persist_evidence(result)

        # Invariant 1: Paths must be distinct
        self.assertNotEqual(second_path, third_path)
        self.assertNotEqual(first_path, second_path)

        # Invariant 2: Total 3 files on disk
        persisted_files = list((self.test_dir / "AUDIT_RUN_COLLISION").glob("*.json"))
        self.assertEqual(len(persisted_files), 3)

        # Invariant 3: Revision 2 content must not be overwritten by revision 3
        second_data = json.loads(second_path.read_text(encoding="utf-8"))
        third_data = json.loads(third_path.read_text(encoding="utf-8"))
        self.assertEqual(second_data["revision"], 2)
        self.assertEqual(third_data["revision"], 3)

    # --- F03: Provenance Run Record Schema & Trusted Namespace Enforcement ---
    def test_f03_empty_identity_run_record_rejected(self):
        """Verify an empty JSON '{}' canonicalization run record is rejected."""
        service = PronunciationService(
            acoustic_adapter=FixtureAcousticAdapter(),
            evidence_base_dir=self.test_dir
        )
        fixture = self.repo_root / "demo_app/static/fixtures/seap_intro_fixture.wav"
        if not fixture.is_file():
            self.skipTest("Fixture wav not present")

        audio = fixture.read_bytes()
        sha = hashlib.sha256(audio).hexdigest()

        empty_rec = self.test_dir / "empty_canon_record.json"
        empty_rec.write_text("{}", encoding="utf-8")

        prov = CanonicalizationProvenance(
            source_sha256=sha,
            canonical_sha256=sha,
            source_store_ref=str(fixture),
            canonical_store_ref=str(fixture),
            conversion_applied=False,
            canonicalization_run_id=str(empty_rec)
        )

        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(audio, "xin chào", provenance=prov, persist_evidence=False)
        self.assertEqual(ctx.exception.code, "RUN_RECORD_BINDING_MISMATCH")

    def test_f03_arbitrary_untrusted_absolute_path_rejected(self):
        """Verify run ID pointing to an untrusted external path returns CANONICALIZATION_RUN_NOT_FOUND."""
        service = PronunciationService(
            acoustic_adapter=FixtureAcousticAdapter(),
            evidence_base_dir=self.test_dir
        )
        fixture = self.repo_root / "demo_app/static/fixtures/seap_intro_fixture.wav"
        if not fixture.is_file():
            self.skipTest("Fixture wav not present")

        audio = fixture.read_bytes()
        sha = hashlib.sha256(audio).hexdigest()

        # Place file in a completely separate directory outside trusted roots
        with tempfile.TemporaryDirectory(prefix="untrusted_dir_") as untrusted_td:
            untrusted_rec = Path(untrusted_td) / "external_run.json"
            untrusted_rec.write_text(json.dumps({
                "source_sha256": sha,
                "canonical_sha256": sha,
                "conversion_applied": False,
                "source_store_ref": str(fixture),
                "canonical_store_ref": str(fixture),
            }), encoding="utf-8")

            prov = CanonicalizationProvenance(
                source_sha256=sha,
                canonical_sha256=sha,
                source_store_ref=str(fixture),
                canonical_store_ref=str(fixture),
                conversion_applied=False,
                canonicalization_run_id=str(untrusted_rec)
            )

            with self.assertRaises(InvalidProvenanceError) as ctx:
                service.analyze(audio, "xin chào", provenance=prov, persist_evidence=False)
            self.assertEqual(ctx.exception.code, "CANONICALIZATION_RUN_NOT_FOUND")

    def test_f03_valid_trusted_identity_run_record_verified(self):
        """Verify complete, valid run record in trusted directory elevates to VERIFIED."""
        service = PronunciationService(
            acoustic_adapter=FixtureAcousticAdapter(),
            evidence_base_dir=self.test_dir
        )
        fixture = self.repo_root / "demo_app/static/fixtures/seap_intro_fixture.wav"
        if not fixture.is_file():
            self.skipTest("Fixture wav not present")

        audio = fixture.read_bytes()
        sha = hashlib.sha256(audio).hexdigest()

        run_id = "VALID-TRUSTED-IDENTITY-001"
        valid_rec = self.test_dir / f"{run_id}.json"
        valid_rec.write_text(json.dumps({
            "run_id": run_id,
            "source_sha256": sha,
            "canonical_sha256": sha,
            "source_store_ref": str(fixture),
            "canonical_store_ref": str(fixture),
            "conversion_applied": False,
        }), encoding="utf-8")

        prov = CanonicalizationProvenance(
            source_sha256=sha,
            canonical_sha256=sha,
            source_store_ref=str(fixture),
            canonical_store_ref=str(fixture),
            conversion_applied=False,
            canonicalization_run_id=run_id
        )

        analysis = service.analyze(audio, "xin chào", provenance=prov, persist_evidence=False)
        self.assertEqual(analysis.provenance_status, "VERIFIED")

    # --- F04: StudentCorrector Raw Transcript & Vietnamese Reduplication ---
    def test_f04_raw_transcript_contract_preserved_completely(self):
        """Verify raw_transcript is returned completely unmodified, including spaces and newlines."""
        corrector = StudentCorrector()
        test_inputs = [
            "  Xin chào.  ",
            "Em  xin\nchào",
            "\n\tLời mở đầu.   \n",
        ]
        for inp in test_inputs:
            raw_t, corr_t, cands = corrector.analyze(inp)
            self.assertEqual(raw_t, inp, f"Raw transcript modified for input {repr(inp)}")

    def test_f04_vietnamese_reduplication_not_flagged_as_stutter(self):
        """Verify natural Vietnamese reduplications ('vui vui', 'nho nhỏ') are not falsely marked as REPETITION."""
        corrector = StudentCorrector()
        redup_sentences = [
            "Em thấy vui vui.",
            "Ngôi nhà trông nho nhỏ.",
            "Ngày ngày em đều luyện tập.",
        ]
        for s in redup_sentences:
            raw_t, corr_t, candidates = corrector.analyze(s)
            stutters = [c for c in candidates if c.category == "REPETITION"]
            self.assertEqual(len(stutters), 0, f"False positive stutter detected in {repr(s)}")
            self.assertEqual(corr_t, s.strip())

    def test_f04_genuine_stutter_with_punctuation_properly_repaired(self):
        """Verify genuine stutter with punctuation has consistent candidate and synthesis."""
        corrector = StudentCorrector()
        raw_input = "Hôm nay em em xin nói về bài dự án."
        raw_t, corr_t, candidates = corrector.analyze(raw_input)

        stutters = [c for c in candidates if c.category == "REPETITION"]
        self.assertEqual(len(stutters), 1)
        self.assertEqual(stutters[0].suggested, "")
        self.assertEqual(corr_t, "Hôm nay em xin nói về bài dự án.")

        # Test stutter with trailing sentence punctuation
        raw_input_punct = "Tôi thấy tôi tôi."
        raw_t, corr_t, candidates = corrector.analyze(raw_input_punct)
        stutters = [c for c in candidates if c.category == "REPETITION"]
        self.assertEqual(len(stutters), 1)
        self.assertEqual(corr_t, "Tôi thấy tôi.")

    # --- F08: HTTP Ingress Content-Length Validation and Bounds ---
    def test_f08_invalid_content_length_rejected(self):
        """Verify malformed and negative Content-Length headers return 400 Bad Request."""
        handler = SEAPHandler.__new__(SEAPHandler)
        handler.wfile = io.BytesIO()
        responses = []
        handler.send_response = lambda code: responses.append(code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None

        # Negative
        handler.headers = {"Content-Length": "-100"}
        cl = handler._get_safe_content_length(MAX_AUDIO_BODY_BYTES)
        self.assertIsNone(cl)
        self.assertIn(400, responses)

        # Non-numeric
        responses.clear()
        handler.headers = {"Content-Length": "not-a-number"}
        cl = handler._get_safe_content_length(MAX_AUDIO_BODY_BYTES)
        self.assertIsNone(cl)
        self.assertIn(400, responses)

    def test_f08_oversized_payload_rejected_with_413(self):
        """Verify request exceeding maximum byte cap returns 413 Payload Too Large."""
        handler = SEAPHandler.__new__(SEAPHandler)
        handler.wfile = io.BytesIO()
        responses = []
        handler.send_response = lambda code: responses.append(code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None

        oversized_bytes = MAX_AUDIO_BODY_BYTES + 1024
        handler.headers = {"Content-Length": str(oversized_bytes)}
        cl = handler._get_safe_content_length(MAX_AUDIO_BODY_BYTES)
        self.assertIsNone(cl)
        self.assertIn(413, responses)

    # --- R2-F01 & Audio Playback Trust Boundary Hardening ---
    def test_r2_f01_serve_file_allows_verify_store_root(self):
        """Verify serve_file properly serves audio within verify_store when allowed_root is specified."""
        test_case_dir = self.test_dir / "CASE-TEST-001" / "before"
        test_case_dir.mkdir(parents=True, exist_ok=True)
        audio_file = test_case_dir / "canonical_audio.wav"
        fake_wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
        audio_file.write_bytes(fake_wav)

        handler = SEAPHandler.__new__(SEAPHandler)
        handler.wfile = io.BytesIO()
        response_codes = []
        handler.send_response = lambda code: response_codes.append(code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        handler.send_error = lambda code, msg=None: response_codes.append(code)

        handler.serve_file(str(audio_file), "audio/wav", allowed_root=str(self.test_dir))

        self.assertIn(200, response_codes)
        self.assertEqual(handler.wfile.getvalue(), fake_wav)

    def test_r2_f01_serve_file_rejects_file_outside_allowed_root(self):
        """Verify serve_file strictly rejects file when it is outside specified allowed_root."""
        secret_file = self.test_dir / "secret.txt"
        secret_file.write_text("classified data", encoding="utf-8")

        sub_root = self.test_dir / "restricted_sub"
        sub_root.mkdir(exist_ok=True)

        handler = SEAPHandler.__new__(SEAPHandler)
        handler.wfile = io.BytesIO()
        response_codes = []
        handler.send_response = lambda code: response_codes.append(code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        handler.send_error = lambda code, msg=None: response_codes.append(code)

        handler.serve_file(str(secret_file), "text/plain", allowed_root=str(sub_root))

        self.assertNotIn(200, response_codes)
        self.assertIn(404, response_codes)
        self.assertEqual(len(handler.wfile.getvalue()), 0)

    def test_r2_f01_verify00_serve_audio_rejects_traversal_identifiers(self):
        """Verify handle_verify00_serve_audio rejects path traversal characters in case_id or phase."""
        handler = SEAPHandler.__new__(SEAPHandler)
        handler.wfile = io.BytesIO()
        response_codes = []
        handler.send_response = lambda code: response_codes.append(code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        handler.send_error = lambda code, msg=None: response_codes.append(code)

        # Path traversal in phase
        handler.handle_verify00_serve_audio("CASE-TEST-001", "../../before")
        self.assertIn(404, response_codes)

        # Path traversal in case_id
        response_codes.clear()
        handler.handle_verify00_serve_audio("../../../etc", "before")
        self.assertIn(404, response_codes)

    # --- Strict Provenance: Audio Store Reference Boundary Enforcement ---
    def test_strict_provenance_store_ref_outside_trusted_namespaces_rejected(self):
        """Verify resolve_store_ref rejects arbitrary external absolute paths and traversal refs."""
        service = PronunciationService(
            acoustic_adapter=FixtureAcousticAdapter(),
            evidence_base_dir=self.test_dir
        )

        with tempfile.TemporaryDirectory(prefix="untrusted_audio_dir_") as untrusted_dir:
            untrusted_audio = Path(untrusted_dir) / "audio.wav"
            untrusted_audio.write_bytes(b"dummy audio content")

            # 1. Arbitrary absolute path outside trusted roots must resolve to None
            resolved = service.resolve_store_ref(str(untrusted_audio))
            self.assertIsNone(resolved)

            # 2. Directory traversal via store:// must resolve to None
            resolved_trav = service.resolve_store_ref("store://../../untrusted_audio.wav")
            self.assertIsNone(resolved_trav)

    def test_strict_provenance_analyze_rejects_untrusted_source_store_ref(self):
        """Verify service.analyze with untrusted source_store_ref fails closed with SOURCE_REF_NOT_FOUND."""
        service = PronunciationService(
            acoustic_adapter=FixtureAcousticAdapter(),
            evidence_base_dir=self.test_dir
        )
        fixture = self.repo_root / "demo_app/static/fixtures/seap_intro_fixture.wav"
        if not fixture.is_file():
            self.skipTest("Fixture wav not present")
        audio = fixture.read_bytes()
        sha = hashlib.sha256(audio).hexdigest()

        with tempfile.TemporaryDirectory(prefix="external_store_") as ext_dir:
            ext_file = Path(ext_dir) / "sample.wav"
            ext_file.write_bytes(audio)

            # Supply untrusted external path in CanonicalizationProvenance
            prov = CanonicalizationProvenance(
                source_sha256=sha,
                canonical_sha256=sha,
                source_store_ref=str(ext_file),
                canonical_store_ref=str(fixture),
                conversion_applied=False,
            )

            with self.assertRaises(InvalidProvenanceError) as ctx:
                service.analyze(audio, "xin chào", provenance=prov, persist_evidence=False)
            self.assertEqual(ctx.exception.code, "SOURCE_REF_NOT_FOUND")

    def test_strict_provenance_analyze_rejects_disk_hash_mismatch(self):
        """Verify service.analyze raises SOURCE_STORE_HASH_MISMATCH when store ref bytes diverge from declared hash."""
        service = PronunciationService(
            acoustic_adapter=FixtureAcousticAdapter(),
            evidence_base_dir=self.test_dir
        )
        fixture = self.repo_root / "demo_app/static/fixtures/seap_intro_fixture.wav"
        if not fixture.is_file():
            self.skipTest("Fixture wav not present")
        audio = fixture.read_bytes()
        actual_sha = hashlib.sha256(audio).hexdigest()

        # Place legitimate file in test_dir (trusted namespace) but declare conflicting hash
        test_audio = self.test_dir / "test_audio.wav"
        test_audio.write_bytes(audio)
        tampered_sha = "a" * 64

        prov = CanonicalizationProvenance(
            source_sha256=tampered_sha,
            canonical_sha256=actual_sha,
            source_store_ref=str(test_audio),
            canonical_store_ref=str(fixture),
            conversion_applied=True,
            canonicalization_run_id="some-run"
        )

        with self.assertRaises(InvalidProvenanceError) as ctx:
            service.analyze(audio, "xin chào", provenance=prov, persist_evidence=False)
        self.assertEqual(ctx.exception.code, "SOURCE_STORE_HASH_MISMATCH")


if __name__ == "__main__":
    unittest.main()
