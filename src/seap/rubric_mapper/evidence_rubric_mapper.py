"""Deterministic evidence-to-rubric mapping for QT-07.3.

The mapper consumes QT-07.2 feature bundles and emits reviewable score
proposals. It does not call external services or use pronunciation scoring.
"""
from __future__ import annotations

from typing import Any, Iterable

from seap.domain.exceptions import DomainError
from seap.domain.proposal import ProposalStatus, ScoreProposal
from seap.features.contracts import CandidateEvidence, FeatureExtractionBundle
from seap.rubric_mapper.contracts import (
    ALLOWED_RULES_BY_CRITERION,
    CRITERION_KEY_ALIASES,
    DEFAULT_RUBRIC_V1_LEVELS,
    AbstentionReason,
    CriterionMappingResult,
    RubricLevelName,
    RubricMappingContext,
    RubricMappingOutput,
    make_proposal_id,
)
from seap.voice.contracts import TimingStatus


def _candidate_pool(bundle: FeatureExtractionBundle) -> tuple[CandidateEvidence, ...]:
    return tuple(bundle.acoustic.candidates) + tuple(bundle.linguistic.candidates)


def _global_abstention_reasons(
    bundle: FeatureExtractionBundle,
    context: RubricMappingContext,
) -> tuple[AbstentionReason, ...]:
    reasons: list[AbstentionReason] = []
    if (
        context.expected_rubric_revision_id is not None
        and context.expected_rubric_revision_id != context.rubric_revision_id
    ) or any(
        criterion.tenant_id != context.tenant_id
        or criterion.rubric_revision_id != context.rubric_revision_id
        for criterion in context.criteria
    ):
        reasons.append(AbstentionReason.RUBRIC_REVISION_MISMATCH)

    quality = context.audio_quality
    if quality is not None and (
        not quality.is_valid or str(quality.quality_status).upper() == "REJECT"
    ):
        reasons.append(AbstentionReason.AUDIO_QA_FAILED)

    if context.timing_status in (
        TimingStatus.NEEDS_MANUAL_ALIGNMENT,
        TimingStatus.TIMING_UNAVAILABLE,
    ):
        reasons.append(AbstentionReason.NEEDS_MANUAL_ALIGNMENT)

    anomalous_ratio = _anomalous_asr_ratio(bundle, context)
    if anomalous_ratio > context.max_anomalous_asr_ratio:
        reasons.append(AbstentionReason.LOW_ASR_CONFIDENCE)

    if (
        bundle.source_revision != context.source_revision
        or bundle.rule_version != context.rule_version
    ):
        reasons.append(AbstentionReason.STALE_OR_INVALID_EVIDENCE)
    return tuple(dict.fromkeys(reasons))


def _anomalous_asr_ratio(
    bundle: FeatureExtractionBundle,
    context: RubricMappingContext,
) -> float:
    duration_ms = getattr(bundle.acoustic, "duration_ms", 0) or 0
    denominator = duration_ms / 1000.0
    if denominator <= 0:
        denominator = sum(
            max(0.0, segment.end_sec - segment.start_sec)
            for segment in context.asr_segments
        )
    if denominator <= 0:
        return 0.0
    anomalous = sum(
        max(0.0, segment.end_sec - segment.start_sec)
        for segment in context.asr_segments
        if (
            (segment.avg_logprob is not None and segment.avg_logprob < -1.0)
            or (segment.no_speech_prob is not None and segment.no_speech_prob > 0.6)
        )
    )
    return anomalous / denominator


def _abstained_proposal(
    criterion: Any,
    context: RubricMappingContext,
    reasons: Iterable[AbstentionReason],
    rationale: str,
) -> ScoreProposal:
    return ScoreProposal(
        id=make_proposal_id(
            context.tenant_id,
            context.run_id,
            criterion.id,
            context.rubric_revision_id,
            context.proposal_revision,
            context.rule_version,
        ),
        tenant_id=context.tenant_id,
        run_id=context.run_id,
        criterion_id=criterion.id,
        rubric_revision_id=context.rubric_revision_id,
        model_revision=context.model_revision,
        evidence_ids=(),
        proposed_value=None,
        rationale=rationale,
        confidence=None,
        proposal_revision=context.proposal_revision,
        status=ProposalStatus.ABSTAINED,
    )


def _valid_evidence_for_criterion(
    candidates: tuple[CandidateEvidence, ...],
    criterion: Any,
    criterion_code: str,
    bundle: FeatureExtractionBundle,
    context: RubricMappingContext,
) -> tuple[tuple[Any, ...], int]:
    allowed = set(ALLOWED_RULES_BY_CRITERION[criterion_code])
    duration_ms = int(
        getattr(bundle.acoustic, "duration_ms", 0)
        or getattr(bundle.linguistic, "features", {}).get("duration_ms")
        or 0
    )
    valid: list[Any] = []
    seen: set[str] = set()
    dropped = 0
    for candidate in candidates:
        if candidate.rule_code not in allowed:
            continue
        candidate_code = CRITERION_KEY_ALIASES.get(candidate.criterion_key)
        if candidate_code != criterion_code:
            continue
        if (
            candidate.source_revision != context.source_revision
            or candidate.rule_version != context.rule_version
        ):
            dropped += 1
            continue
        try:
            evidence = candidate.to_domain_evidence(
                context.tenant_id,
                context.run_id,
                criterion.id,
                context.rubric_revision_id,
            )
            if duration_ms > 0:
                evidence.validate_bounds(duration_ms)
        except (DomainError, ValueError):
            dropped += 1
            continue
        if evidence.id in seen:
            continue
        seen.add(evidence.id)
        valid.append(evidence)
    return tuple(valid), dropped


def _rank_crit01(
    acoustic: Any,
    linguistic: Any,
    evidence: tuple[Any, ...],
) -> tuple[RubricLevelName, dict[str, Any]]:
    rate = acoustic.speech_rate_global
    cv = acoustic.speech_rate_cv

    window_anomalies = sum(
        1 for item in evidence if item.method_revision and
        getattr(item, "evidence_type", None) is not None
        and item.id and item.status.value == "VALID"
        and item.id in {
            candidate.evidence_id for candidate in acoustic.candidates
            if candidate.rule_code == "OBS-RULE-02"
        }
    )
    if rate < 100 or rate > 210:
        r_rate = 1
    elif (
        130 <= rate <= 175
        and (cv is None or cv <= 0.20)
        and window_anomalies == 0
    ):
        r_rate = 4
    elif (
        115 <= rate <= 190
        and (cv is None or cv <= 0.30)
        and window_anomalies == 0
    ):
        r_rate = 3
    else:
        r_rate = 2

    pauses = [
        item for item in evidence
        if item.id in {
            candidate.evidence_id for candidate in acoustic.candidates
            if candidate.rule_code == "OBS-RULE-03"
        }
    ]
    total_pauses = len(pauses)
    severe_count = sum(
        1 for item in pauses
        if next(
            (
                candidate.feature_value.get("severity") == "SEVERE"
                or candidate.feature_value.get("duration_ms", 0) >= 4000
                for candidate in acoustic.candidates
                if candidate.evidence_id == item.id
            ),
            False,
        )
    )
    if severe_count >= 2 or total_pauses >= 5:
        r_pause = 1
    elif severe_count == 1 or total_pauses >= 3:
        r_pause = 2
    elif total_pauses >= 1:
        r_pause = 3
    else:
        r_pause = 4

    fillers_per_min = linguistic.features["fillers_per_min"]
    if fillers_per_min <= 2:
        filler_rank = 4
    elif fillers_per_min <= 5:
        filler_rank = 3
    elif fillers_per_min <= 9:
        filler_rank = 2
    else:
        filler_rank = 1

    r_filler = filler_rank
    ranks = (r_rate, r_pause, r_filler)
    average = sum(ranks) / len(ranks)
    minimum = min(ranks)
    if minimum == 4:
        level = RubricLevelName.EXCELLENT
    elif average >= 2.5 and minimum >= 2:
        level = RubricLevelName.GOOD
    elif average >= 1.5:
        level = RubricLevelName.SATISFACTORY
    else:
        level = RubricLevelName.NEEDS_IMPROVEMENT
    return level, {
        "speech_rate_global": rate,
        "speech_rate_cv": cv,
        "speech_rate_rank": r_rate,
        "speech_rate_window_anomaly_count": window_anomalies,
        "pause_count": total_pauses,
        "severe_pause_count": severe_count,
        "pause_rank": r_pause,
        "fillers_per_min": fillers_per_min,
        "filler_rank": filler_rank,
        "indicator_ranks": list(ranks),
        "indicator_average": average,
        "indicator_minimum": minimum,
    }


def _rank_crit02(
    linguistic: Any,
    evidence: tuple[Any, ...],
) -> tuple[RubricLevelName, dict[str, Any]]:
    features = linguistic.features
    opening = bool(features.get("opening_found"))
    conclusion = bool(features.get("conclusion_found"))
    transitions = int(features.get("transition_count", 0))
    present_count = int(opening) + int(conclusion) + int(transitions > 0)
    if opening and conclusion and transitions >= 2:
        structure_rank = 4
    elif opening and conclusion and transitions >= 1:
        structure_rank = 3
    elif present_count == 2:
        structure_rank = 2
    else:
        structure_rank = 1

    coverage = features.get("keyword_coverage_ratio")
    if coverage is None:
        keyword_rank = 0
    elif coverage >= 0.75:
        keyword_rank = 4
    elif coverage >= 0.50:
        keyword_rank = 3
    elif coverage >= 0.25:
        keyword_rank = 2
    else:
        keyword_rank = 1

    ranks = (structure_rank, keyword_rank)
    average = sum(ranks) / len(ranks)
    minimum = min(ranks)
    if minimum == 4:
        level = RubricLevelName.EXCELLENT
    elif minimum >= 3:
        level = RubricLevelName.GOOD
    elif average >= 2.0:
        level = RubricLevelName.SATISFACTORY
    else:
        level = RubricLevelName.NEEDS_IMPROVEMENT
    absence_scopes = [
        item.coverage_scope for item in evidence
        if getattr(item.evidence_type, "value", item.evidence_type) == "ABSENCE_OBSERVED"
    ]
    return level, {
        "opening_found": opening,
        "conclusion_found": conclusion,
        "transition_count": transitions,
        "structure_rank": structure_rank,
        "keyword_coverage_ratio": coverage,
        "keyword_rank": keyword_rank,
        "indicator_ranks": list(ranks),
        "indicator_average": average,
        "indicator_minimum": minimum,
        "absence_observed_scopes": absence_scopes,
    }


def _build_rationale(
    level: RubricLevelName,
    criterion_code: str,
    summary: dict[str, Any],
    evidence: tuple[Any, ...],
) -> str:
    level_label = {
        RubricLevelName.EXCELLENT: "Xuất sắc",
        RubricLevelName.GOOD: "Khá",
        RubricLevelName.SATISFACTORY: "Đạt",
        RubricLevelName.NEEDS_IMPROVEMENT: "Cần cải thiện",
    }[level]
    rule_codes = summary.get("rule_codes", [])
    evidence_ids = [item.id for item in evidence]
    absences = summary.get("absence_observed_scopes", [])
    return (
        f"Đề xuất mức {level_label} ({level.value}) cho {criterion_code} theo bộ quy tắc v1.0. "
        f"Các chỉ báo định lượng: {summary}. Quy tắc minh chứng: {rule_codes}. "
        f"ABSENCE_OBSERVED: {absences or 'không có'}. "
        f"Evidence IDs: {evidence_ids}. Đây là đề xuất có căn cứ để giảng viên kiểm tra và xác nhận; "
        "không thay thế quyết định đánh giá của giảng viên."
    )


class EvidenceRubricMapper:
    """Map QT-07.2 feature candidates to criterion-level score proposals."""

    def map_bundle(
        self,
        bundle: FeatureExtractionBundle,
        context: RubricMappingContext,
    ) -> RubricMappingOutput:
        if not isinstance(bundle, FeatureExtractionBundle):
            raise TypeError("bundle must be a FeatureExtractionBundle")
        if not isinstance(context, RubricMappingContext):
            raise TypeError("context must be a RubricMappingContext")

        global_reasons = _global_abstention_reasons(bundle, context)
        anomalous_ratio = _anomalous_asr_ratio(bundle, context)
        candidates = _candidate_pool(bundle)
        results = []

        for criterion in context.criteria:
            criterion_key = criterion.criterion_key
            criterion_code = CRITERION_KEY_ALIASES.get(criterion_key)
            if global_reasons:
                reasons = global_reasons
                proposal = _abstained_proposal(
                    criterion, context, reasons,
                    "Hệ thống tạm dừng đề xuất điểm do điều kiện an toàn hoặc tính nhất quán dữ liệu: "
                    + ", ".join(reason.value for reason in reasons)
                    + ". Cần xử lý nguyên nhân trước khi giảng viên xem xét.",
                )
                results.append(CriterionMappingResult(
                    criterion_id=criterion.id,
                    criterion_key=criterion_key,
                    criterion_code=criterion_code,
                    proposal=proposal,
                    evidences=(),
                    level=None,
                    abstention_reasons=reasons,
                    indicator_summary={"global_abstention": [reason.value for reason in reasons]},
                ))
                continue

            if criterion_code is None:
                reasons = (AbstentionReason.UNSUPPORTED_CRITERION,)
                proposal = _abstained_proposal(
                    criterion, context, reasons,
                    f"Tiêu chí '{criterion_key}' chưa được hỗ trợ bởi EvidenceRubricMapper; "
                    "không tạo điểm tự động, cần giảng viên đánh giá thủ công.",
                )
                results.append(CriterionMappingResult(
                    criterion_id=criterion.id,
                    criterion_key=criterion_key,
                    criterion_code=None,
                    proposal=proposal,
                    evidences=(),
                    abstention_reasons=reasons,
                    indicator_summary={"unsupported_criterion_key": criterion_key},
                ))
                continue

            evidence, dropped = _valid_evidence_for_criterion(
                candidates, criterion, criterion_code, bundle, context
            )
            reasons: list[AbstentionReason] = []
            acoustic = bundle.acoustic
            linguistic = bundle.linguistic
            summary: dict[str, Any] = {}

            if criterion_code == "CRIT-01":
                if (
                    acoustic.insufficient_data
                    or acoustic.speech_rate_global is None
                    or acoustic.duration_ms <= 0
                    or acoustic.metadata.get("pause_rule") != "OBS-RULE-03"
                    or linguistic.insufficient_data
                    or "fillers_per_min" not in linguistic.features
                ):
                    reasons.append(AbstentionReason.INSUFFICIENT_EVIDENCE)
                if not evidence:
                    reasons.append(
                        AbstentionReason.STALE_OR_INVALID_EVIDENCE
                        if dropped > 0 else AbstentionReason.INSUFFICIENT_EVIDENCE
                    )
                if not reasons:
                    level, summary = _rank_crit01(acoustic, linguistic, evidence)
            else:
                if linguistic.insufficient_data:
                    reasons.append(AbstentionReason.INSUFFICIENT_EVIDENCE)
                crit02_duration_ms = int(
                    linguistic.features.get("duration_ms") or acoustic.duration_ms or 0
                )
                if crit02_duration_ms < context.min_crit02_duration_ms:
                    reasons.append(AbstentionReason.SPEECH_TOO_SHORT)
                if (
                    not linguistic.features.get("keyword_configured", False)
                    or linguistic.features.get("keyword_coverage_ratio") is None
                ):
                    reasons.append(AbstentionReason.KEYWORDS_NOT_CONFIGURED)
                if not evidence:
                    reasons.append(
                        AbstentionReason.STALE_OR_INVALID_EVIDENCE
                        if dropped > 0 else AbstentionReason.INSUFFICIENT_EVIDENCE
                    )
                if not reasons:
                    level, summary = _rank_crit02(linguistic, evidence)

            if reasons:
                reasons_tuple = tuple(dict.fromkeys(reasons))
                proposal = _abstained_proposal(
                    criterion, context, reasons_tuple,
                    f"Không thể đề xuất điểm cho {criterion_code}: "
                    + ", ".join(reason.value for reason in reasons_tuple)
                    + ". Cần bổ sung hoặc xác minh dữ liệu; giảng viên quyết định đánh giá cuối cùng.",
                )
                results.append(CriterionMappingResult(
                    criterion_id=criterion.id,
                    criterion_key=criterion_key,
                    criterion_code=criterion_code,
                    proposal=proposal,
                    evidences=(),
                    level=None,
                    abstention_reasons=reasons_tuple,
                    indicator_summary={
                        **summary,
                        "valid_evidence_count": len(evidence),
                        "dropped_evidence_count": dropped,
                    },
                ))
                continue

            summary["rule_codes"] = sorted({
                candidate.rule_code
                for candidate in candidates
                if candidate.evidence_id in {item.id for item in evidence}
            })
            score = DEFAULT_RUBRIC_V1_LEVELS[level].score_points
            quality_warn = (
                context.audio_quality is not None
                and str(context.audio_quality.quality_status).upper() == "WARN"
            )
            confidence = round(
                min(
                    0.95,
                    max(
                        0.50,
                        0.90
                        - (0.15 if quality_warn else 0.0)
                        - 0.20 * anomalous_ratio
                        - (0.05 if criterion_code == "CRIT-01" and acoustic.speech_rate_cv is None else 0.0),
                    ),
                ),
                3,
            )
            rationale = _build_rationale(level, criterion_code, summary, evidence)
            proposal = ScoreProposal(
                id=make_proposal_id(
                    context.tenant_id,
                    context.run_id,
                    criterion.id,
                    context.rubric_revision_id,
                    context.proposal_revision,
                    context.rule_version,
                ),
                tenant_id=context.tenant_id,
                run_id=context.run_id,
                criterion_id=criterion.id,
                rubric_revision_id=context.rubric_revision_id,
                model_revision=context.model_revision,
                evidence_ids=tuple(item.id for item in evidence),
                proposed_value=score,
                rationale=rationale,
                confidence=confidence,
                proposal_revision=context.proposal_revision,
                status=ProposalStatus.PROPOSED,
            )
            proposal.validate_against_criterion(criterion)
            results.append(CriterionMappingResult(
                criterion_id=criterion.id,
                criterion_key=criterion_key,
                criterion_code=criterion_code,
                proposal=proposal,
                evidences=evidence,
                level=level,
                abstention_reasons=(),
                indicator_summary={
                    **summary,
                    "valid_evidence_count": len(evidence),
                    "dropped_evidence_count": dropped,
                    "anomalous_asr_ratio": anomalous_ratio,
                    "audio_quality_status": (
                        context.audio_quality.quality_status
                        if context.audio_quality is not None else None
                    ),
                },
            ))

        return RubricMappingOutput(
            tenant_id=context.tenant_id,
            run_id=context.run_id,
            rubric_revision_id=context.rubric_revision_id,
            source_revision=context.source_revision,
            rule_version=context.rule_version,
            model_revision=context.model_revision,
            results=tuple(results),
        )


def map_features_to_rubric(
    bundle: FeatureExtractionBundle,
    context: RubricMappingContext,
) -> RubricMappingOutput:
    """Convenience function for one-shot feature-to-rubric mapping."""
    return EvidenceRubricMapper().map_bundle(bundle, context)


__all__ = ["EvidenceRubricMapper", "map_features_to_rubric"]
