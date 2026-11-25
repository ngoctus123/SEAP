"""QT-07.3 contract and evidence-mapping tests.

The tests use real domain/feature contracts and exercise the public extraction
and mapping APIs. Synthetic bundles are used only to isolate mapper gates.
"""
from __future__ import annotations

import ast
import importlib
import json
import math
import os
import struct
import subprocess
import sys
import unittest
import uuid
import wave
from io import BytesIO
from pathlib import Path

from seap.domain.evidence import EvidenceType
from seap.domain.proposal import ProposalStatus
from seap.domain.rubric import RubricCriterion
from seap.features import CandidateEvidence, FeatureExtractionBundle, extract_all_features
from seap.rubric_mapper import EvidenceRubricMapper
from seap.rubric_mapper.contracts import (
    AbstentionReason,
    RubricLevelName,
    RubricMappingContext,
    make_proposal_id,
)
from seap.voice.contracts import (
    ASRSegmentEvidence,
    AudioQualityReport,
    CVDWordSpan,
    TimingStatus,
)


TENANT_ID = str(uuid.UUID("10000000-0000-4000-8000-000000000001"))
RUN_ID = str(uuid.UUID("20000000-0000-4000-8000-000000000002"))
REVISION_ID = str(uuid.UUID("30000000-0000-4000-8000-000000000003"))
OTHER_REVISION_ID = str(uuid.UUID("30000000-0000-4000-8000-000000000004"))
CRIT01_ID = str(uuid.UUID("40000000-0000-4000-8000-000000000001"))
CRIT02_ID = str(uuid.UUID("40000000-0000-4000-8000-000000000002"))


def criterion(key: str = "CRIT-01", *, criterion_id: str | None = None,
              revision_id: str = REVISION_ID) -> RubricCriterion:
    return RubricCriterion(
        id=criterion_id or (CRIT01_ID if key in ("CRIT-01", "fluency_delivery") else CRIT02_ID),
        tenant_id=TENANT_ID,
        rubric_revision_id=revision_id,
        criterion_key=key,
        title=key,
        min_value=0,
        max_value=10,
    )


def candidate(rule: str, key: str, index: int, *,
              evidence_type: EvidenceType = EvidenceType.SPAN_DIRECT,
              start_ms: int | None = None, end_ms: int | None = None,
              scope: str | None = None, value: dict | None = None,
              source_revision: int = 1, rule_version: str = "v1.0") -> CandidateEvidence:
    if evidence_type == EvidenceType.ABSENCE_OBSERVED:
        start_ms = end_ms = None
    elif start_ms is None:
        start_ms, end_ms = 1000 + index * 100, 1050 + index * 100
    return CandidateEvidence(
        evidence_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"qt073-test:{rule}:{key}:{index}:{source_revision}")),
        rule_code=rule,
        criterion_key=key,
        feature_type=rule,
        evidence_type=evidence_type,
        start_ms=start_ms,
        end_ms=end_ms,
        snippet=f"fixture evidence {index}",
        coverage_scope=scope,
        feature_value=value or {},
        rule_version=rule_version,
        confidence=0.9,
        source_revision=source_revision,
    )


def bundle_for(*, rate: float = 150.0, cv: float | None = 0.1,
               pauses: tuple[dict, ...] = (), fillers: float = 1.0,
               opening: bool = True, conclusion: bool = True,
               transitions: int = 2, coverage: float | None = 0.9,
               duration_ms: int = 45_000, acoustic_insufficient: bool = False,
               linguistic_insufficient: bool = False,
               pause_scan: bool = True, keyword_configured: bool = True,
               candidates: tuple[CandidateEvidence, ...] | None = None,
               source_revision: int = 1, rule_version: str = "v1.0") -> FeatureExtractionBundle:
    generated: list[CandidateEvidence] = []
    if candidates is None:
        generated.extend([
            candidate("OBS-RULE-01", "CRIT-01", 1),
            candidate("OBS-RULE-04", "CRIT-01", 2),
            candidate("OBS-RULE-05", "CRIT-02", 3),
            candidate("OBS-RULE-06", "CRIT-02", 4),
            candidate("OBS-RULE-07", "CRIT-02", 5),
            candidate("OBS-RULE-08", "CRIT-02", 6),
        ])
        for i, pause in enumerate(pauses):
            generated.append(candidate(
                "OBS-RULE-03", "CRIT-01", 10 + i,
                value={"severity": pause.get("severity", "MODERATE"),
                       "duration_ms": pause.get("duration_ms", 1000)},
            ))
        if not opening:
            generated.append(candidate(
                "OBS-RULE-05", "CRIT-02", 30,
                evidence_type=EvidenceType.ABSENCE_OBSERVED,
                scope="opening",
            ))
        if not conclusion:
            generated.append(candidate(
                "OBS-RULE-07", "CRIT-02", 31,
                evidence_type=EvidenceType.ABSENCE_OBSERVED,
                scope="conclusion",
            ))
    else:
        generated = list(candidates)

    acoustic = {
        "insufficient_data": acoustic_insufficient,
        "duration_ms": duration_ms,
        "speech_rate_global": rate,
        "speech_rate_cv": cv,
        "candidates": tuple(item for item in generated if item.criterion_key in ("CRIT-01", "fluency_delivery")),
        "metadata": {"pause_rule": "OBS-RULE-03" if pause_scan else None},
    }
    linguistic = {
        "insufficient_data": linguistic_insufficient,
        "candidates": tuple(item for item in generated if item.criterion_key in ("CRIT-02", "structure_terminology")),
        "features": {
            "duration_ms": duration_ms,
            "fillers_per_min": fillers,
            "opening_found": opening,
            "conclusion_found": conclusion,
            "transition_count": transitions,
            "keyword_configured": keyword_configured,
            "keyword_coverage_ratio": coverage,
        },
    }
    from seap.features.contracts import AcousticFeaturesResult, LinguisticFeaturesResult
    return FeatureExtractionBundle(
        source_revision=source_revision,
        rule_version=rule_version,
        acoustic=AcousticFeaturesResult(**acoustic),
        linguistic=LinguisticFeaturesResult(**linguistic),
    )


def context_for(*keys: str, audio_quality: AudioQualityReport | None = None,
                timing: TimingStatus = TimingStatus.PRECISE_ALIGNED,
                segments: tuple[ASRSegmentEvidence, ...] = (),
                expected_revision: str | None = None,
                source_revision: int = 1,
                rule_version: str = "v1.0") -> RubricMappingContext:
    criteria = tuple(criterion(key) for key in keys)
    return RubricMappingContext(
        tenant_id=TENANT_ID,
        run_id=RUN_ID,
        rubric_revision_id=REVISION_ID,
        criteria=criteria,
        source_revision=source_revision,
        audio_quality=audio_quality,
        timing_status=timing,
        asr_segments=segments,
        expected_rubric_revision_id=expected_revision,
        rule_version=rule_version,
    )


def map_one(bundle: FeatureExtractionBundle, key: str = "CRIT-01",
            **context_kwargs):
    return EvidenceRubricMapper().map_bundle(
        bundle, context_for(key, **context_kwargs)
    ).results[0]


def wav_16khz(duration_sec: float = 45.0) -> bytes:
    """Create a deterministic mono PCM16 WAV with speech-like periodic energy."""
    rate = 16_000
    frames = bytearray()
    for i in range(int(rate * duration_sec)):
        sample = int(3500 * math.sin(2 * math.pi * 180 * i / rate)
                     + 900 * math.sin(2 * math.pi * 360 * i / rate))
        frames.extend(struct.pack("<h", sample))
    output = BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))
    return output.getvalue()


class TestEvidenceRubricMapper(unittest.TestCase):
    def setUp(self):
        self.mapper = EvidenceRubricMapper()

    def assert_abstained(self, result, reason: AbstentionReason):
        self.assertEqual(result.proposal.status, ProposalStatus.ABSTAINED)
        self.assertIsNone(result.proposal.proposed_value)
        self.assertEqual(result.proposal.evidence_ids, ())
        self.assertIsNone(result.proposal.confidence)
        self.assertEqual(result.evidences, ())
        self.assertIn(reason, result.abstention_reasons)

    def test_crit01_all_four_levels(self):
        cases = (
            (150, 0.10, (), 1, RubricLevelName.EXCELLENT, 9.25),
            (120, 0.25, (), 4, RubricLevelName.GOOD, 7.75),
            (150, 0.10, ({"duration_ms": 1000},), 10, RubricLevelName.SATISFACTORY, 6.0),
            (80, 0.45, tuple({"duration_ms": 4500, "severity": "SEVERE"} for _ in range(2)),
             12, RubricLevelName.NEEDS_IMPROVEMENT, 3.5),
        )
        for rate, cv, pauses, fillers, level, score in cases:
            with self.subTest(level=level):
                result = map_one(bundle_for(rate=rate, cv=cv, pauses=pauses, fillers=fillers))
                self.assertEqual(result.level, level)
                self.assertEqual(result.proposal.proposed_value, score)
                self.assertEqual(result.proposal.status, ProposalStatus.PROPOSED)
                self.assertTrue(result.proposal.evidence_ids)
                result.proposal.validate_against_criterion(criterion())

    def test_crit01_anti_single_metric_and_pause_rank(self):
        optimal_but_filler_heavy = map_one(
            bundle_for(rate=150, cv=0.05, pauses=(), fillers=10)
        )
        self.assertEqual(optimal_but_filler_heavy.level, RubricLevelName.SATISFACTORY)
        self.assertEqual(optimal_but_filler_heavy.indicator_summary["filler_rank"], 1)

        five_pauses = ({"severity": "SEVERE", "duration_ms": 4500},
                       *({"severity": "MODERATE", "duration_ms": 1000} for _ in range(4)))
        result = map_one(bundle_for(pauses=five_pauses))
        self.assertEqual(result.indicator_summary["pause_count"], 5)
        self.assertEqual(result.indicator_summary["pause_rank"], 1)

    def test_crit02_all_four_levels_and_absence_grounding(self):
        cases = (
            (True, True, 2, 0.9, RubricLevelName.EXCELLENT, 9.25),
            (True, True, 1, 0.6, RubricLevelName.GOOD, 7.75),
            (True, False, 0, 0.6, RubricLevelName.SATISFACTORY, 6.0),
            (False, False, 0, 0.1, RubricLevelName.NEEDS_IMPROVEMENT, 3.5),
        )
        for opening, conclusion, transitions, coverage, level, score in cases:
            with self.subTest(level=level):
                result = map_one(
                    bundle_for(opening=opening, conclusion=conclusion,
                               transitions=transitions, coverage=coverage),
                    "CRIT-02",
                )
                self.assertEqual(result.level, level)
                self.assertEqual(result.proposal.proposed_value, score)
                result.proposal.validate_against_criterion(criterion("CRIT-02"))
                if not opening or not conclusion:
                    absence = [
                        evidence for evidence in result.evidences
                        if evidence.evidence_type == EvidenceType.ABSENCE_OBSERVED
                    ]
                    self.assertTrue(absence)
                    self.assertTrue(all(item.coverage_scope for item in absence))
                    self.assertTrue(all(item.audio_start_ms is None and item.audio_end_ms is None
                                        and not item.word_ids for item in absence))

    def test_real_end_to_end_extraction_proposes_both_criteria(self):
        words = []
        vocabulary = (
            "Kính", "thưa", "thầy", "cô", "hôm", "nay", "em", "trình", "bày",
            "trí", "tuệ", "nhân", "tạo", "trong", "công", "nghệ", "thông", "tin",
            "tiếp", "theo", "chúng", "ta", "phân", "tích", "dữ", "liệu",
            "mô", "hình", "học", "máy", "ứng", "dụng", "thực", "tiễn",
            "cuối", "cùng", "tóm", "lại", "xin", "cảm", "ơn",
        )
        for index, word in enumerate(vocabulary):
            start = 0.25 + index * 0.95
            words.append(CVDWordSpan(word, start, start + 0.45, confidence=0.98))
        wav_bytes = wav_16khz(45)
        features = extract_all_features(
            wav_bytes, words,
            expected_keywords=("trí tuệ nhân tạo", "học máy", "dữ liệu"),
            run_key="qt073-e2e-run",
            source_revision=1,
            rule_version="v1.0",
        )
        output = self.mapper.map_bundle(
            features,
            context_for("CRIT-01", "CRIT-02"),
        )
        self.assertEqual(len(output.results), 2)
        for result in output.results:
            with self.subTest(criterion=result.criterion_key):
                self.assertEqual(result.proposal.status, ProposalStatus.PROPOSED)
                self.assertIsNotNone(result.proposal.proposed_value)
                self.assertGreaterEqual(len(result.proposal.evidence_ids), 1)
                self.assertEqual(set(result.proposal.evidence_ids),
                                 {item.id for item in result.evidences})
                result.proposal.validate_against_criterion(
                    next(c for c in context_for("CRIT-01", "CRIT-02").criteria
                         if c.id == result.criterion_id)
                )
                self.assertEqual(
                    result.proposal.id,
                    make_proposal_id(TENANT_ID, RUN_ID, result.criterion_id, REVISION_ID),
                )
        self.assertEqual(
            [item.proposal.id for item in output.results],
            [item.proposal.id for item in self.mapper.map_bundle(
                features, context_for("CRIT-01", "CRIT-02")
            ).results],
        )
        json.dumps(output.to_dict(), ensure_ascii=False)

    def test_audio_qa_failed_rejects_but_warn_reduces_confidence(self):
        rejected = AudioQualityReport(False, 45, 16000, 1, 0.1, -20,
                                      quality_status="REJECT")
        result = map_one(bundle_for(), audio_quality=rejected)
        self.assert_abstained(result, AbstentionReason.AUDIO_QA_FAILED)

        warned = AudioQualityReport(True, 45, 16000, 1, 0.1, -20,
                                    quality_status="WARN")
        normal = map_one(bundle_for(), audio_quality=AudioQualityReport(
            True, 45, 16000, 1, 0.1, -20, quality_status="PASS"))
        degraded = map_one(bundle_for(), audio_quality=warned)
        self.assertEqual(degraded.proposal.status, ProposalStatus.PROPOSED)
        self.assertLess(degraded.proposal.confidence, normal.proposal.confidence)

    def test_manual_alignment_and_timing_unavailable_abstain(self):
        for timing in (TimingStatus.NEEDS_MANUAL_ALIGNMENT,
                       TimingStatus.TIMING_UNAVAILABLE):
            with self.subTest(timing=timing):
                self.assert_abstained(
                    map_one(bundle_for(), timing=timing),
                    AbstentionReason.NEEDS_MANUAL_ALIGNMENT,
                )

    def test_asr_anomaly_strictly_above_threshold_abstains(self):
        above = ASRSegmentEvidence(1, 0, 16, "uncertain", avg_logprob=-2.0)
        at_limit = ASRSegmentEvidence(1, 0, 15.75, "boundary", avg_logprob=-2.0)
        self.assert_abstained(
            map_one(bundle_for(), segments=(above,)),
            AbstentionReason.LOW_ASR_CONFIDENCE,
        )
        boundary = map_one(bundle_for(), segments=(at_limit,))
        self.assertEqual(boundary.proposal.status, ProposalStatus.PROPOSED)

    def test_crit01_missing_pause_scan_abstains(self):
        self.assert_abstained(
            map_one(bundle_for(pause_scan=False)),
            AbstentionReason.INSUFFICIENT_EVIDENCE,
        )

    def test_crit02_short_speech_and_unconfigured_keywords_abstain(self):
        short = map_one(bundle_for(duration_ms=29_999), "CRIT-02")
        self.assert_abstained(short, AbstentionReason.SPEECH_TOO_SHORT)
        unconfigured = map_one(
            bundle_for(keyword_configured=False, coverage=None), "CRIT-02"
        )
        self.assert_abstained(unconfigured, AbstentionReason.KEYWORDS_NOT_CONFIGURED)

    def test_linguistic_insufficient_data_abstains(self):
        self.assert_abstained(
            map_one(bundle_for(linguistic_insufficient=True)),
            AbstentionReason.INSUFFICIENT_EVIDENCE,
        )

    def test_rubric_revision_mismatch_abstains(self):
        result = map_one(
            bundle_for(),
            expected_revision=OTHER_REVISION_ID,
        )
        self.assert_abstained(result, AbstentionReason.RUBRIC_REVISION_MISMATCH)

    def test_stale_bundle_and_candidate_revision_and_out_of_bounds(self):
        stale_bundle = bundle_for(source_revision=2)
        self.assert_abstained(
            map_one(stale_bundle),
            AbstentionReason.STALE_OR_INVALID_EVIDENCE,
        )

        stale_candidate = candidate(
            "OBS-RULE-01", "CRIT-01", 80, source_revision=2
        )
        candidates = (stale_candidate,)
        stale = bundle_for(candidates=candidates)
        self.assert_abstained(
            map_one(stale),
            AbstentionReason.STALE_OR_INVALID_EVIDENCE,
        )

        out_of_bounds = candidate(
            "OBS-RULE-01", "CRIT-01", 81,
            start_ms=44_900, end_ms=45_100,
        )
        invalid = bundle_for(candidates=(out_of_bounds,))
        self.assert_abstained(
            map_one(invalid),
            AbstentionReason.STALE_OR_INVALID_EVIDENCE,
        )

    def test_unsupported_criterion_abstains(self):
        unsupported = criterion("UNMAPPED-99")
        ctx = RubricMappingContext(
            tenant_id=TENANT_ID, run_id=RUN_ID,
            rubric_revision_id=REVISION_ID, criteria=(unsupported,),
        )
        result = self.mapper.map_bundle(bundle_for(), ctx).results[0]
        self.assert_abstained(result, AbstentionReason.UNSUPPORTED_CRITERION)
        self.assertIsNone(result.criterion_code)

    def test_criterion_aliases_map_to_same_codes(self):
        for alias, code in (
            ("fluency_delivery", "CRIT-01"),
            ("structure_terminology", "CRIT-02"),
            ("CRIT-01", "CRIT-01"),
            ("CRIT-02", "CRIT-02"),
        ):
            with self.subTest(alias=alias):
                result = map_one(bundle_for(), alias)
                self.assertEqual(result.criterion_code, code)
                self.assertEqual(result.proposal.status, ProposalStatus.PROPOSED)

    def test_br15_pronunciation_candidate_is_ignored_and_module_not_imported(self):
        importlib.import_module("seap.rubric_mapper")
        injected = candidate("PRON-V0B", "CRIT-01", 99)
        # The pronunciation candidate is deliberately present in the feature
        # bundle; it must not become mapper evidence or affect the score.
        base = bundle_for()
        altered = bundle_for(candidates=(
            *base.acoustic.candidates,
            *base.linguistic.candidates,
            injected,
        ))
        baseline = map_one(base)
        result = map_one(altered)
        self.assertEqual(result.proposal.proposed_value, baseline.proposal.proposed_value)
        self.assertEqual(result.proposal.evidence_ids, baseline.proposal.evidence_ids)
        self.assertNotIn(injected.evidence_id, result.proposal.evidence_ids)
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, seap.rubric_mapper; assert 'seap.pronunciation' not in sys.modules",
            ],
            env={
                **os.environ,
                "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
            },
            check=True,
            capture_output=True,
            text=True,
        )
        mapper_root = Path(__file__).resolve().parents[2] / "src" / "seap" / "rubric_mapper"
        for source_file in mapper_root.rglob("*.py"):
            tree = ast.parse(source_file.read_text(encoding="utf-8"), filename=str(source_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported_names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    imported_names = [node.module or ""]
                else:
                    continue
                self.assertFalse(
                    any(
                        "pronunciation" in name.lower() or "seap.pronunciation" in name.lower()
                        for name in imported_names
                    ),
                    msg=f"Pronunciation import found in {source_file}: {imported_names}",
                )
        mapper_module = importlib.import_module("seap.rubric_mapper.evidence_rubric_mapper")
        self.assertFalse(any("pronunciation" in name for name in mapper_module.__dict__))


if __name__ == "__main__":
    unittest.main()
