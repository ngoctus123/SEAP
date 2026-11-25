"""Error propagation evaluation: Oracle Gold Transcript vs ASR Transcript (QT-10.2)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from seap.eval.evidence_metrics import match_evidences_one_to_one
from seap.eval.schemas import GoldEvidenceSpan
from seap.features import extract_all_features
from seap.rubric_mapper import EvidenceRubricMapper, RubricMappingContext
from seap.voice.contracts import ASRSegmentEvidence, CVDWordSpan, TimingStatus


@dataclass(frozen=True)
class ErrorPropagationSampleResult:
    sample_id: str
    f1_gold: float
    f1_asr: float
    delta_f1: float
    precision_gold: float
    precision_asr: float
    recall_gold: float
    recall_asr: float
    gold_levels: dict[str, str | None]
    asr_levels: dict[str, str | None]
    level_changed: dict[str, bool]

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample_id": self.sample_id,
            "f1_gold": self.f1_gold,
            "f1_asr": self.f1_asr,
            "delta_f1": self.delta_f1,
            "precision_gold": self.precision_gold,
            "precision_asr": self.precision_asr,
            "recall_gold": self.recall_gold,
            "recall_asr": self.recall_asr,
            "gold_levels": self.gold_levels,
            "asr_levels": self.asr_levels,
            "level_changed": self.level_changed,
        }


def evaluate_error_propagation_sample(
    *,
    sample_id: str,
    wav_bytes: bytes,
    gold_words: Sequence[CVDWordSpan],
    asr_words: Sequence[CVDWordSpan],
    asr_segments: Sequence[ASRSegmentEvidence],
    gold_evidences: Sequence[GoldEvidenceSpan],
    expected_keywords: Sequence[str],
    mapping_context_base: RubricMappingContext,
    iou_threshold: float = 0.5,
    collar_ms: int = 500,
) -> ErrorPropagationSampleResult:
    """Run identical feature extraction + rubric mapping under Gold vs ASR transcripts."""
    mapper = EvidenceRubricMapper()

    gold_bundle = extract_all_features(
        wav_bytes,
        gold_words,
        expected_keywords=expected_keywords,
        run_key=f"{sample_id}:gold",
        source_revision=mapping_context_base.source_revision,
        rule_version=mapping_context_base.rule_version,
    )
    gold_ctx = RubricMappingContext(
        tenant_id=mapping_context_base.tenant_id,
        run_id=mapping_context_base.run_id,
        rubric_revision_id=mapping_context_base.rubric_revision_id,
        criteria=mapping_context_base.criteria,
        source_revision=mapping_context_base.source_revision,
        proposal_revision=mapping_context_base.proposal_revision,
        audio_quality=mapping_context_base.audio_quality,
        timing_status=TimingStatus.PRECISE_ALIGNED if gold_words else TimingStatus.TIMING_UNAVAILABLE,
        asr_segments=(),
        model_revision=mapping_context_base.model_revision,
        rule_version=mapping_context_base.rule_version,
        expected_rubric_revision_id=mapping_context_base.expected_rubric_revision_id,
        min_crit02_duration_ms=mapping_context_base.min_crit02_duration_ms,
        max_anomalous_asr_ratio=mapping_context_base.max_anomalous_asr_ratio,
    )
    gold_out = mapper.map_bundle(gold_bundle, gold_ctx)
    gold_candidates = tuple(gold_bundle.acoustic.candidates) + tuple(gold_bundle.linguistic.candidates)
    gold_match = match_evidences_one_to_one(
        gold_candidates,
        gold_evidences,
        iou_threshold=iou_threshold,
        collar_ms=collar_ms,
    )

    asr_bundle = extract_all_features(
        wav_bytes,
        asr_words,
        expected_keywords=expected_keywords,
        run_key=f"{sample_id}:asr",
        source_revision=mapping_context_base.source_revision,
        rule_version=mapping_context_base.rule_version,
    )
    asr_ctx = RubricMappingContext(
        tenant_id=mapping_context_base.tenant_id,
        run_id=mapping_context_base.run_id,
        rubric_revision_id=mapping_context_base.rubric_revision_id,
        criteria=mapping_context_base.criteria,
        source_revision=mapping_context_base.source_revision,
        proposal_revision=mapping_context_base.proposal_revision,
        audio_quality=mapping_context_base.audio_quality,
        timing_status=mapping_context_base.timing_status,
        asr_segments=tuple(asr_segments),
        model_revision=mapping_context_base.model_revision,
        rule_version=mapping_context_base.rule_version,
        expected_rubric_revision_id=mapping_context_base.expected_rubric_revision_id,
        min_crit02_duration_ms=mapping_context_base.min_crit02_duration_ms,
        max_anomalous_asr_ratio=mapping_context_base.max_anomalous_asr_ratio,
    )
    asr_out = mapper.map_bundle(asr_bundle, asr_ctx)
    asr_candidates = tuple(asr_bundle.acoustic.candidates) + tuple(asr_bundle.linguistic.candidates)
    asr_match = match_evidences_one_to_one(
        asr_candidates,
        gold_evidences,
        iou_threshold=iou_threshold,
        collar_ms=collar_ms,
    )

    gold_levels = {
        (res.criterion_code or res.criterion_key): (res.level.value if res.level else "ABSTAINED")
        for res in gold_out.results
    }
    asr_levels = {
        (res.criterion_code or res.criterion_key): (res.level.value if res.level else "ABSTAINED")
        for res in asr_out.results
    }
    level_changed = {
        crit: gold_levels.get(crit) != asr_levels.get(crit)
        for crit in sorted(set(gold_levels) | set(asr_levels))
    }

    f1_gold = float(gold_match["overall"]["f1"])
    f1_asr = float(asr_match["overall"]["f1"])
    return ErrorPropagationSampleResult(
        sample_id=sample_id,
        f1_gold=f1_gold,
        f1_asr=f1_asr,
        delta_f1=round(f1_gold - f1_asr, 6),
        precision_gold=float(gold_match["overall"]["precision"]),
        precision_asr=float(asr_match["overall"]["precision"]),
        recall_gold=float(gold_match["overall"]["recall"]),
        recall_asr=float(asr_match["overall"]["recall"]),
        gold_levels=gold_levels,
        asr_levels=asr_levels,
        level_changed=level_changed,
    )


def summarize_error_propagation(results: Sequence[ErrorPropagationSampleResult]) -> dict[str, Any]:
    if not results:
        return {
            "count": 0,
            "mean_f1_gold": None,
            "mean_f1_asr": None,
            "mean_delta_f1": None,
            "criterion_level_shift_rate": None,
        }
    n = len(results)
    shifts = [changed for item in results for changed in item.level_changed.values()]
    return {
        "count": n,
        "mean_f1_gold": round(sum(r.f1_gold for r in results) / n, 6),
        "mean_f1_asr": round(sum(r.f1_asr for r in results) / n, 6),
        "mean_delta_f1": round(sum(r.delta_f1 for r in results) / n, 6),
        "criterion_level_shift_rate": round(sum(1 for s in shifts if s) / len(shifts), 6) if shifts else 0.0,
    }
