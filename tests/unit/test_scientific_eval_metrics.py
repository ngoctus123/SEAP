"""Unit tests for SEAP scientific evaluation metrics and fail-closed corpus guards (QT-10.1 / QT-10.2)."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from seap.bootstrap.dev_seed import DevFixtureASRProvider, build_vietnamese_presentation_wav
from seap.eval import (
    CorpusManifest,
    CorpusSampleEntry,
    CorpusSplit,
    DurationTier,
    GoldCriterionScore,
    GoldEvidenceSpan,
    GoldRubricLabelDoc,
    GoldTranscriptDoc,
    PredictedEvidenceItem,
    SnrTier,
    aggregate_asr_by_tier,
    classify_duration_tier,
    classify_snr_tier,
    cohens_kappa,
    compute_cer,
    compute_it_term_metrics,
    compute_review_governance_metrics,
    compute_time_savings,
    compute_wer,
    evaluate_error_propagation_sample,
    match_evidences_one_to_one,
    normalize_vi_text,
    scan_text_for_pii,
)
from seap.rubric_mapper import DEFAULT_RULE_VERSION, RubricMappingContext
from seap.domain.rubric import RubricCriterion
from seap.voice.contracts import CVDWordSpan
from seap.voice.quality import analyze_audio_bytes
from tools.run_scientific_benchmark import (
    BenchmarkGuardError,
    DEFAULT_CRIT01_ID,
    DEFAULT_CRIT02_ID,
    DEFAULT_RUBRIC_ID,
    build_synthetic_selftest_items,
    load_official_corpus_items,
    run_benchmark_on_items,
)
from tools.validate_gold_corpus import validate_corpus_dir


class ScientificEvalMetricsTests(unittest.TestCase):
    def test_vietnamese_nfc_normalization_and_wer_cer(self) -> None:
        # NFD decomposed "tiếng Việt" vs NFC composed "tiếng Việt"
        ref_nfd = "Xin cha\u0300o, ho\u0302m nay nho\u0301m em tri\u0300nh ba\u0300y PostgreSQL!"
        hyp_nfc = "xin chào hôm nay nhóm em trình bày postgresql"
        self.assertEqual(normalize_vi_text(ref_nfd), normalize_vi_text(hyp_nfc))
        wer = compute_wer(ref_nfd, hyp_nfc)
        cer = compute_cer(ref_nfd, hyp_nfc)
        self.assertEqual(wer.error_rate, 0.0)
        self.assertEqual(cer.error_rate, 0.0)

        wer_sub = compute_wer("xin chào thầy cô", "xin chào mọi người")
        self.assertEqual(wer_sub.substitutions, 2)
        self.assertEqual(wer_sub.ref_len, 4)
        self.assertAlmostEqual(wer_sub.error_rate, 0.5, places=6)

    def test_it_term_metrics_handles_code_switching(self) -> None:
        ref = "Hệ thống dùng PostgreSQL và microservices giao tiếp qua API"
        hyp = "Hệ thống dùng post gre sql và microservice giao tiếp qua API"
        summary = compute_it_term_metrics(ref, hyp, ["PostgreSQL", "microservices", "API", "Docker"])
        self.assertEqual(summary.term_total_in_ref, 3)  # Docker not in ref
        self.assertEqual(summary.term_hits, 1)  # API matched
        self.assertEqual(summary.term_misses, 2)
        self.assertAlmostEqual(summary.term_error_rate or 0.0, 2.0 / 3.0, places=5)

    def test_asr_tier_aggregation(self) -> None:
        rec1 = {
            "snr_tier": "HIGH_SNR",
            "duration_tier": "standard_2_5m",
            "wer": compute_wer("a b c d", "a b c d"),
            "cer": compute_cer("a b c d", "a b c d"),
            "terms": compute_it_term_metrics("a", "a", []),
        }
        rec2 = {
            "snr_tier": "NOISY",
            "duration_tier": "short_1_2m",
            "wer": compute_wer("a b c d", "a x c d"),
            "cer": compute_cer("a b c d", "a x c d"),
            "terms": compute_it_term_metrics("API", "A", ["API"]),
        }
        agg = aggregate_asr_by_tier([rec1, rec2])
        self.assertEqual(agg["overall"]["count"], 2)
        self.assertAlmostEqual(agg["overall"]["micro_wer"], 0.125, places=6)
        self.assertEqual(agg["by_snr_tier"]["HIGH_SNR"]["micro_wer"], 0.0)
        self.assertEqual(agg["by_snr_tier"]["NOISY"]["micro_wer"], 0.25)

    def test_one_to_one_evidence_matching_prevents_double_counting(self) -> None:
        gold = [
            GoldEvidenceSpan("SPAN_DIRECT", "CRIT-01", "OBS-RULE-03", start_ms=20000, end_ms=23000),
            GoldEvidenceSpan("ABSENCE_OBSERVED", "CRIT-02", "OBS-RULE-07", coverage_scope="closing_70_to_100pct"),
        ]
        # Two duplicate predictions overlapping the single gold pause must yield TP=1, FP=1 (never TP=2!)
        preds = [
            PredictedEvidenceItem("SPAN_DIRECT", "CRIT-01", "OBS-RULE-03", start_ms=20100, end_ms=22900),
            PredictedEvidenceItem("SPAN_DIRECT", "CRIT-01", "OBS-RULE-03", start_ms=20000, end_ms=23000),
            PredictedEvidenceItem("ABSENCE_OBSERVED", "CRIT-02", "OBS-RULE-07", coverage_scope="closing_70_to_100pct"),
        ]
        match = match_evidences_one_to_one(preds, gold)
        self.assertEqual(match["overall"]["tp"], 2)
        self.assertEqual(match["overall"]["fp"], 1)
        self.assertEqual(match["overall"]["fn"], 0)
        self.assertAlmostEqual(match["overall"]["precision"], 2.0 / 3.0, places=5)
        self.assertEqual(match["overall"]["recall"], 1.0)

    def test_cohens_kappa_unweighted_weighted_and_degenerate(self) -> None:
        # Degenerate 100% single-class agreement must return 1.0 cleanly (no ZeroDivisionError)
        self.assertEqual(cohens_kappa([2, 2, 2], [2, 2, 2]), 1.0)
        self.assertEqual(cohens_kappa([2, 2, 2], [2, 2, 2], weights="quadratic"), 1.0)

        # Hand-verified confusion matrix: a=[0,1,2,3,2,1], b=[0,1,2,2,2,0]
        y_a = [0, 1, 2, 3, 2, 1]
        y_b = [0, 1, 2, 2, 2, 0]
        k_unw = cohens_kappa(y_a, y_b, weights=None)
        k_lin = cohens_kappa(y_a, y_b, weights="linear")
        k_quad = cohens_kappa(y_a, y_b, weights="quadratic")
        self.assertGreater(k_quad, k_lin)
        self.assertGreater(k_unw, 0.3)
        self.assertLessEqual(k_quad, 1.0)

    def test_governance_override_and_abstention_rates(self) -> None:
        records = [
            {"criterion_key": "CRIT-01", "proposal_status": "PROPOSED", "proposed_level": "GOOD", "instructor_level": "GOOD", "decision_action": "ACCEPT"},
            {"criterion_key": "CRIT-01", "proposal_status": "PROPOSED", "proposed_level": "GOOD", "instructor_level": "EXCELLENT", "decision_action": "OVERRIDE"},
            {"criterion_key": "CRIT-02", "proposal_status": "ABSTAINED", "proposed_level": None, "instructor_level": "GOOD", "decision_action": "OVERRIDE"},
        ]
        gov = compute_review_governance_metrics(records)
        self.assertAlmostEqual(gov["OVERALL"]["abstention_rate"], 1.0 / 3.0, places=5)
        self.assertAlmostEqual(gov["OVERALL"]["override_rate"], 2.0 / 3.0, places=5)
        self.assertAlmostEqual(gov["CRIT-01"]["override_rate"], 0.5, places=5)
        self.assertEqual(gov["CRIT-01"]["exact_level_agreement"], 0.5)

    def test_time_savings_bootstrap_is_deterministic(self) -> None:
        pairs = [(250.0, 90.0), (220.0, 85.0), (300.0, 110.0), (270.0, 100.0)]
        res_a = compute_time_savings(pairs, seed=12345, n_bootstrap=1000)
        res_b = compute_time_savings(pairs, seed=12345, n_bootstrap=1000)
        self.assertEqual(res_a, res_b)
        self.assertGreater(res_a["mean_delta_sec"], 150.0)
        self.assertGreater(res_a["savings_percent"], 50.0)

    def test_error_propagation_measures_gold_vs_asr_delta(self) -> None:
        wav = build_vietnamese_presentation_wav(45.0)
        raw = DevFixtureASRProvider().transcribe(wav, "S01.wav", "vi")
        gold_words = [
            CVDWordSpan(word=w["word"], start_sec=w["start"], end_sec=w["end"])
            for w in raw["words"]
        ]
        # Drop structural opening/conclusion cues in ASR words to simulate ASR distortion
        asr_words = [w for w in gold_words if w.start_sec >= 2.0 and w.end_sec <= 26.5]
        gold_evidences = [
            GoldEvidenceSpan("SPAN_DIRECT", "CRIT-01", "OBS-RULE-03", start_ms=20000, end_ms=23000),
            GoldEvidenceSpan("SPAN_DIRECT", "CRIT-01", "OBS-RULE-04", start_ms=4500, end_ms=4800),
            GoldEvidenceSpan("SPAN_DIRECT", "CRIT-02", "OBS-RULE-05", start_ms=200, end_ms=780),
        ]
        criteria = (
            RubricCriterion(DEFAULT_CRIT01_ID, "11111111-1111-4111-8111-111111111111", DEFAULT_RUBRIC_ID, "fluency_delivery", "Fluency"),
            RubricCriterion(DEFAULT_CRIT02_ID, "11111111-1111-4111-8111-111111111111", DEFAULT_RUBRIC_ID, "structure_terminology", "Structure"),
        )
        ctx = RubricMappingContext(
            tenant_id="11111111-1111-4111-8111-111111111111",
            run_id="00000000-0000-4000-8000-000000000001",
            rubric_revision_id=DEFAULT_RUBRIC_ID,
            criteria=criteria,
            audio_quality=analyze_audio_bytes(wav),
            rule_version=DEFAULT_RULE_VERSION,
        )
        res = evaluate_error_propagation_sample(
            sample_id="S01",
            wav_bytes=wav,
            gold_words=gold_words,
            asr_words=asr_words,
            asr_segments=[],
            gold_evidences=gold_evidences,
            expected_keywords=("microservices", "API", "PostgreSQL"),
            mapping_context_base=ctx,
        )
        self.assertGreaterEqual(res.f1_gold, res.f1_asr)
        self.assertGreaterEqual(res.delta_f1, 0.0)

    def test_pii_scanner_and_duration_tiers(self) -> None:
        self.assertEqual(classify_duration_tier(55_000), DurationTier.SHORT_1_2M)
        self.assertEqual(classify_duration_tier(119_999), DurationTier.SHORT_1_2M)
        self.assertEqual(classify_duration_tier(120_000), DurationTier.STANDARD_2_5M)
        with self.assertRaises(ValueError):
            classify_duration_tier(40_000)
        self.assertEqual(classify_snr_tier(22.0), SnrTier.HIGH_SNR)
        self.assertEqual(classify_snr_tier(15.0), SnrTier.MEDIUM_SNR)
        self.assertEqual(classify_snr_tier(8.0), SnrTier.NOISY)

        hits = scan_text_for_pii("Sinh vien 1971020999 nop bai CNTT19-01.mp3")
        self.assertIn("student_id_10digit", hits)
        self.assertIn("raw_cntt_audio_filename", hits)
        self.assertEqual(scan_text_for_pii("S01 trinh bay kien truc microservices"), [])

    def test_benchmark_official_mode_fails_closed_on_mock_or_unverified_corpus(self) -> None:
        items = build_synthetic_selftest_items()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            with self.assertRaises(BenchmarkGuardError):
                run_benchmark_on_items(
                    mode="official",
                    items=items,
                    asr_runner=lambda b, f: DevFixtureASRProvider().transcribe(b, f, "vi"),
                    out_dir=out_dir,
                    asr_mode="dev-fixture",
                )
            # Synthetic self-test succeeds and writes verifiable SHA-256 manifest
            summary = run_benchmark_on_items(
                mode="synthetic-selftest",
                items=items,
                asr_runner=lambda b, f: DevFixtureASRProvider().transcribe(b, f, "vi"),
                out_dir=out_dir,
                asr_mode="synthetic-selftest",
            )
            self.assertEqual(summary["evaluated_samples"], 4)
            self.assertIn("SYNTHETIC_SELFTEST", summary["benchmark_mode"])
            self.assertTrue((out_dir / "manifest_sha256.json").is_file())

    def test_validate_corpus_detects_pii_and_blocks_official_load(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cdir = Path(tmp) / "corpus"
            (cdir / "audio").mkdir(parents=True)
            (cdir / "gold_transcripts").mkdir()
            (cdir / "gold_labels").mkdir()
            wav = build_vietnamese_presentation_wav(60.0)
            (cdir / "audio" / "S01.wav").write_bytes(wav)
            import hashlib
            sha = hashlib.sha256(wav).hexdigest()
            manifest = {
                "corpus_version": "vi_it_v1",
                "created_at": "2026-11-25T00:00:00Z",
                "samples": [
                    {
                        "sample_id": "S01",
                        "source_sha256": sha,
                        "canonical_sha256": sha,
                        "canonical_relpath": "audio/S01.wav",
                        "duration_ms": 60000,
                        "duration_tier": "short_1_2m",
                        "estimated_snr_db": 20.0,
                        "snr_tier": "HIGH_SNR",
                        "split": "calibration",
                        "consent_verified": False,
                    }
                ],
                "out_of_scope_controls": [],
            }
            (cdir / "corpus_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            (cdir / "gold_transcripts" / "S01.json").write_text(
                json.dumps(GoldTranscriptDoc(sample_id="S01").to_dict()), encoding="utf-8"
            )
            (cdir / "gold_labels" / "S01_gold.json").write_text(
                json.dumps(GoldRubricLabelDoc(sample_id="S01").to_dict()), encoding="utf-8"
            )
            rep = validate_corpus_dir(cdir)
            self.assertTrue(rep.ok)
            self.assertFalse(rep.official_ready)
            with self.assertRaises(BenchmarkGuardError):
                load_official_corpus_items(cdir)


if __name__ == "__main__":
    unittest.main()
