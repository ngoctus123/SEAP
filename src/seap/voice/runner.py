"""SEAP Contextual Voice Decision (CVD) - Pipeline Orchestrator.

Integrates audio QA, baseline ASR, uncertainty detection, context extraction,
challenger re-decoding, and policy arbitration into a unified, bounded workflow.
Enforces shadow mode by default, request budgeting (max 3 challenger calls),
token-exact matching, and index-specific transcript reconstruction.
"""

import os
import re
import hashlib
from typing import List, Optional, Dict, Any, Tuple
from seap.voice.contracts import (
    CVDInput,
    CVDResult,
    PipelineStatus,
    Decision,
    DecisionStatus,
    TimingStatus,
    Candidate,
    CandidateSource,
    CVDWordSpan,
    UncertaintySpan,
    TimestampCoordinate,
    convert_timestamp_coordinate,
    ASRSegmentEvidence,
    AudioQualityReport,
    ParsedASRWords
)
from seap.audio.canonicalize import canonicalize_audio
from seap.voice.quality import analyze_audio_file, analyze_audio_bytes
from seap.voice.uncertainty import detect_uncertainty_spans
from seap.voice.context import build_context_prompt, crop_audio_segment
from seap.voice.policy import evaluate_decision
from seap.voice.groq_adapter import GroqAdapter, GroqASRError, parse_words_from_groq, parse_segments_from_groq

MAX_CHALLENGER_CALLS = 3


def calculate_span_risk_score(
    span: UncertaintySpan,
    glossary: List[str],
    segments: List[ASRSegmentEvidence],
    qa_report: AudioQualityReport
) -> Tuple[float, str]:
    """Calculate deterministic risk priority score for an uncertainty span.
    
    Features:
    - Segment anomaly severity (no_speech_prob, compression_ratio, avg_logprob)
    - Low acoustic / word confidence
    - Glossary / domain criticality
    - Uncertainty type severity
    - Audio QA risk status
    """
    score = 0.0
    factors = []

    # 1. Uncertainty type base weight
    if span.uncertainty_type.value == "SEGMENT_ANOMALY":
        score += 0.35
        factors.append("segment_anomaly_type(+0.35)")
    elif span.uncertainty_type.value == "HOMOPHONE_CONFUSION":
        score += 0.25
        factors.append("homophone_confusion_type(+0.25)")
    elif span.uncertainty_type.value == "LOW_ACOUSTIC_CONFIDENCE":
        score += 0.20
        factors.append("low_conf_type(+0.20)")

    # 2. Confidence gap
    if span.confidence is not None:
        conf_risk = round((1.0 - span.confidence) * 0.4, 3)
        score += conf_risk
        factors.append(f"low_confidence_gap(+{conf_risk:.3f})")
    else:
        score += 0.20
        factors.append("missing_confidence_proxy(+0.20)")

    # 3. Glossary / Domain terminology importance
    norm_base = span.baseline_text.strip().lower()
    in_glossary = False
    if glossary:
        glossary_set = set(g.strip().lower() for g in glossary)
        if norm_base in glossary_set or any(c.strip().lower() in glossary_set for c in span.confusion_set):
            in_glossary = True
    if in_glossary:
        score += 0.40
        factors.append("glossary_domain_critical(+0.40)")

    # 4. Overlapping Segment anomaly severity
    for seg in segments:
        if seg.start_sec <= span.end_sec and seg.end_sec >= span.start_sec:
            if seg.no_speech_prob is not None and seg.no_speech_prob > 0.4:
                score += 0.25
                factors.append(f"seg_no_speech_risk({seg.no_speech_prob:.2f})(+0.25)")
            if seg.compression_ratio is not None and seg.compression_ratio > 2.0:
                score += 0.20
                factors.append(f"seg_high_compression({seg.compression_ratio:.2f})(+0.20)")
            if seg.avg_logprob is not None and seg.avg_logprob < -1.0:
                score += 0.15
                factors.append(f"seg_low_logprob({seg.avg_logprob:.2f})(+0.15)")
            break

    # 5. QA Risk status
    if qa_report.quality_status == "WARN":
        score += 0.10
        factors.append("qa_audio_warning(+0.10)")

    return round(score, 4), "; ".join(factors)


def replace_token_preserving_punct(original_token: str, replacement_core: str) -> str:
    """Preserve leading and trailing punctuation on replaced token."""
    m = re.match(r"^([^\w]*)([\w]+)([^\w]*)$", original_token, re.UNICODE)
    if m:
        prefix, _, suffix = m.groups()
        return f"{prefix}{replacement_core}{suffix}"
    return replacement_core


def reconstruct_transcript(baseline_text: str, words: List[CVDWordSpan], span_replacements: Dict[int, str]) -> str:
    """Reconstruct transcript by replacing disputed tokens while strictly preserving all punctuation, spacing, and newlines."""
    if not span_replacements:
        return baseline_text

    char_spans: List[Tuple[int, int]] = []
    current_pos = 0
    for w in words:
        # Match w.word bounded by word boundaries or punctuation (avoid substring matches like mineral -> myral)
        pattern = re.compile(rf"(?<!\w){re.escape(w.word)}(?!\w)", re.UNICODE)
        m = pattern.search(baseline_text, current_pos)
        if m:
            char_spans.append((m.start(), m.end()))
            current_pos = m.end()
        else:
            char_spans.append((-1, -1))

    result = list(baseline_text)
    for token_idx in sorted(span_replacements.keys(), reverse=True):
        if token_idx < len(char_spans):
            c_start, c_end = char_spans[token_idx]
            if c_start != -1 and c_end != -1:
                original_slice = baseline_text[c_start:c_end]
                replacement = span_replacements[token_idx]
                preserved = replace_token_preserving_punct(original_slice, replacement)
                result[c_start:c_end] = list(preserved)

    return "".join(result)


def is_shadow_enabled(cvd_input: CVDInput) -> bool:
    """Determine whether shadow mode is active (default: True/Shadow)."""
    if cvd_input.is_shadow is not None:
        return cvd_input.is_shadow

    env_val = os.environ.get("SEAP_CVD_ENABLED", "false").strip().lower()
    # Live replacement is only active if explicitly set to true/1/on
    is_live = env_val in ("1", "true", "yes", "on")
    return not is_live


class CVDRunner:
    """Executes the Contextual Voice Decision pipeline for spoken audio."""

    def __init__(self, adapter: Optional[GroqAdapter] = None, tenant_verifier: Optional[Any] = None):
        self.adapter = adapter or GroqAdapter()
        self.tenant_verifier = tenant_verifier

    def process(self, cvd_input: CVDInput) -> CVDResult:
        """Run the full CVD pipeline on the provided audio input."""
        shadow_mode = is_shadow_enabled(cvd_input)
        is_simulation = getattr(self.adapter, "is_simulation", False)

        # Step 1: Read audio bytes & verify file existence
        if not os.path.isfile(cvd_input.audio_path):
            qa_report = analyze_audio_file(cvd_input.audio_path)
            return CVDResult(
                utterance_id=cvd_input.utterance_id,
                tenant_id=cvd_input.tenant_id,
                asset_hash=cvd_input.asset_hash,
                pipeline_status=PipelineStatus.REJECTED_AUDIO,
                simulation=is_simulation,
                is_shadow=shadow_mode,
                quality_report=qa_report,
                baseline_transcript="",
                resolved_transcript="",
                spans_evaluated=0,
                decisions=[],
                degradation_reason="Audio QA failed: FILE_NOT_FOUND"
            )

        try:
            with open(cvd_input.audio_path, "rb") as f:
                raw_audio_bytes = f.read()
        except Exception as e:
            qa_report = analyze_audio_file(cvd_input.audio_path)
            return CVDResult(
                utterance_id=cvd_input.utterance_id,
                tenant_id=cvd_input.tenant_id,
                asset_hash=cvd_input.asset_hash,
                pipeline_status=PipelineStatus.FAILED,
                simulation=is_simulation,
                is_shadow=shadow_mode,
                quality_report=qa_report,
                baseline_transcript="",
                resolved_transcript="",
                spans_evaluated=0,
                decisions=[],
                degradation_reason=f"Failed to read audio file: {type(e).__name__}"
            )

        # Asset Hash Verification on raw input audio before processing (P1-05)
        actual_hash = hashlib.sha256(raw_audio_bytes).hexdigest()
        if cvd_input.asset_hash and cvd_input.asset_hash != actual_hash:
            qa_report = analyze_audio_bytes(raw_audio_bytes, filename=os.path.basename(cvd_input.audio_path))
            return CVDResult(
                utterance_id=cvd_input.utterance_id,
                tenant_id=cvd_input.tenant_id,
                asset_hash=cvd_input.asset_hash,
                pipeline_status=PipelineStatus.FAILED,
                simulation=is_simulation,
                is_shadow=shadow_mode,
                quality_report=qa_report,
                baseline_transcript="",
                resolved_transcript="",
                spans_evaluated=0,
                decisions=[],
                degradation_reason=f"ASSET_HASH_MISMATCH: Input hash '{cvd_input.asset_hash}' does not match computed audio hash '{actual_hash}'"
            )

        # Canonicalize raw audio into standard 16kHz mono 16-bit PCM WAV
        canon_res = canonicalize_audio(raw_audio_bytes, filename=os.path.basename(cvd_input.audio_path))
        if not canon_res.success:
            qa_report = analyze_audio_bytes(raw_audio_bytes, filename=os.path.basename(cvd_input.audio_path))
            return CVDResult(
                utterance_id=cvd_input.utterance_id,
                tenant_id=cvd_input.tenant_id,
                asset_hash=cvd_input.asset_hash,
                pipeline_status=PipelineStatus.REJECTED_AUDIO,
                simulation=is_simulation,
                is_shadow=shadow_mode,
                quality_report=qa_report,
                baseline_transcript="",
                resolved_transcript="",
                spans_evaluated=0,
                decisions=[],
                degradation_reason=f"Audio canonicalization failed: {canon_res.error_message}"
            )

        # Audio QA Gatekeeper on canonical PCM bytes
        qa_report = analyze_audio_bytes(canon_res.canonical_bytes, filename=os.path.basename(cvd_input.audio_path))
        if not qa_report.is_valid:
            issues_str = "; ".join(qa_report.issues)
            return CVDResult(
                utterance_id=cvd_input.utterance_id,
                tenant_id=cvd_input.tenant_id,
                asset_hash=cvd_input.asset_hash,
                pipeline_status=PipelineStatus.REJECTED_AUDIO,
                simulation=is_simulation,
                is_shadow=shadow_mode,
                quality_report=qa_report,
                baseline_transcript="",
                resolved_transcript="",
                spans_evaluated=0,
                decisions=[],
                degradation_reason=f"Audio QA failed: {issues_str}"
            )

        audio_bytes = canon_res.canonical_bytes

        # Provenance & Tenant Ownership Verification (P1-02):
        # Any caller specifying a tenant_id must be verified against a trusted authorization boundary.
        if cvd_input.tenant_id:
            is_authorized = False
            if self.tenant_verifier is not None:
                try:
                    if callable(self.tenant_verifier):
                        is_authorized = bool(self.tenant_verifier(cvd_input.tenant_id, cvd_input.asset_hash))
                    elif hasattr(self.tenant_verifier, "verify"):
                        is_authorized = bool(self.tenant_verifier.verify(cvd_input.tenant_id, cvd_input.asset_hash))
                    elif hasattr(self.tenant_verifier, "__contains__"):
                        is_authorized = cvd_input.tenant_id in self.tenant_verifier
                except Exception:
                    is_authorized = False

            if not is_authorized or not cvd_input.asset_hash:
                return CVDResult(
                    utterance_id=cvd_input.utterance_id,
                    tenant_id=cvd_input.tenant_id,
                    asset_hash=cvd_input.asset_hash,
                    pipeline_status=PipelineStatus.FAILED,
                    simulation=is_simulation,
                    is_shadow=shadow_mode,
                    quality_report=qa_report,
                    baseline_transcript="",
                    resolved_transcript="",
                    spans_evaluated=0,
                    decisions=[],
                    degradation_reason=f"PROVENANCE_UNVERIFIED: Tenant '{cvd_input.tenant_id}' has not been verified for asset '{cvd_input.asset_hash}'"
                )

        # Step 2: Baseline ASR Pass
        try:
            baseline_resp = self.adapter.transcribe(
                audio_bytes=audio_bytes,
                filename=os.path.basename(cvd_input.audio_path),
                language=cvd_input.language,
                prompt=cvd_input.prompt_context,
                temperature=cvd_input.temperature,
                request_kind="baseline"
            )
        except GroqASRError as e:
            return CVDResult(
                utterance_id=cvd_input.utterance_id,
                tenant_id=cvd_input.tenant_id,
                asset_hash=cvd_input.asset_hash,
                pipeline_status=PipelineStatus.FAILED,
                simulation=is_simulation,
                is_shadow=shadow_mode,
                quality_report=qa_report,
                baseline_transcript="",
                resolved_transcript="",
                spans_evaluated=0,
                decisions=[],
                degradation_reason=f"Baseline ASR failed: {str(e)}"
            )

        # Validate provider envelope (P1-06: structured failure for non-object JSON)
        if not isinstance(baseline_resp, dict):
            return CVDResult(
                utterance_id=cvd_input.utterance_id,
                tenant_id=cvd_input.tenant_id,
                asset_hash=cvd_input.asset_hash,
                pipeline_status=PipelineStatus.FAILED,
                simulation=is_simulation,
                is_shadow=shadow_mode,
                quality_report=qa_report,
                baseline_transcript="",
                resolved_transcript="",
                spans_evaluated=0,
                decisions=[],
                degradation_reason=f"PROVIDER_MALFORMED_RESPONSE: Expected JSON object from ASR provider, got {type(baseline_resp).__name__}"
            )

        # Baseline text preservation & validation (P1-04, P1-05)
        raw_text = baseline_resp.get("text")
        if raw_text is None or not isinstance(raw_text, str):
            return CVDResult(
                utterance_id=cvd_input.utterance_id,
                tenant_id=cvd_input.tenant_id,
                asset_hash=cvd_input.asset_hash,
                pipeline_status=PipelineStatus.FAILED,
                simulation=is_simulation,
                is_shadow=shadow_mode,
                quality_report=qa_report,
                baseline_transcript="",
                resolved_transcript="",
                spans_evaluated=0,
                decisions=[],
                degradation_reason=f"PROVIDER_MALFORMED_RESPONSE: Expected string for text, got {type(raw_text).__name__}"
            )
        baseline_text = raw_text

        # Step 2b: Parse Baseline Words
        try:
            words = parse_words_from_groq(baseline_resp)
        except (ValueError, TypeError) as e:
            return CVDResult(
                utterance_id=cvd_input.utterance_id,
                tenant_id=cvd_input.tenant_id,
                asset_hash=cvd_input.asset_hash,
                pipeline_status=PipelineStatus.FAILED,
                simulation=is_simulation,
                is_shadow=shadow_mode,
                quality_report=qa_report,
                baseline_transcript=baseline_text,
                resolved_transcript=baseline_text,
                spans_evaluated=0,
                decisions=[],
                degradation_reason=f"PROVIDER_MALFORMED_RESPONSE: {str(e)}"
            )

        has_word_timing = bool(words)
        if not words and baseline_text:
            raw_tokens = baseline_text.split()
            for idx, tok in enumerate(raw_tokens):
                words.append(
                    CVDWordSpan(
                        word=tok,
                        start_sec=0.0,
                        end_sec=0.0,
                        confidence=None
                    )
                )

        # Step 2c: Parse Baseline Segments for acoustic evidence and anomaly checks
        baseline_segments = parse_segments_from_groq(baseline_resp)

        # Step 3: Acoustic & Semantic Uncertainty Detection
        detected_spans = detect_uncertainty_spans(
            words=words,
            language=cvd_input.language,
            segments=baseline_segments
        )

        if not detected_spans:
            return CVDResult(
                utterance_id=cvd_input.utterance_id,
                tenant_id=cvd_input.tenant_id,
                asset_hash=cvd_input.asset_hash,
                pipeline_status=PipelineStatus.COMPLETED,
                simulation=is_simulation,
                is_shadow=shadow_mode,
                quality_report=qa_report,
                baseline_transcript=baseline_text,
                resolved_transcript=baseline_text,
                spans_evaluated=0,
                decisions=[],
                degradation_reason=None
            )

        # Step 4: Budgeted Challenger Evaluation with Deterministic Risk-Ranking
        decisions: List[Decision] = []
        pipeline_status = PipelineStatus.COMPLETED
        degradation_reason = None
        span_replacements: Dict[int, str] = {}

        # Session budget enforcement (P1-03): baseline used 1 call, remaining calls allocated to challenger
        if cvd_input.session_budget_calls is not None:
            max_challengers = min(MAX_CHALLENGER_CALLS, max(0, cvd_input.session_budget_calls - 1))
        else:
            max_challengers = MAX_CHALLENGER_CALLS

        # Rank detected spans deterministically by priority/risk score
        scored_spans: List[Tuple[float, str, int, UncertaintySpan]] = []
        for orig_idx, span in enumerate(detected_spans):
            r_score, r_factors = calculate_span_risk_score(
                span=span,
                glossary=cvd_input.glossary,
                segments=baseline_segments,
                qa_report=qa_report
            )
            scored_spans.append((r_score, r_factors, orig_idx, span))

        # Sort spans descending by risk score, tie-break by token_index, start_sec
        scored_spans.sort(key=lambda item: (-item[0], item[3].token_index, item[3].start_sec))

        for rank, (r_score, r_factors, orig_idx, span) in enumerate(scored_spans):
            # Budget check: cap challenger calls to top-K highest risk spans
            if rank >= max_challengers:
                decisions.append(
                    Decision(
                        span_id=span.span_id,
                        token_index=span.token_index,
                        status=DecisionStatus.NEEDS_REVIEW,
                        selected_text=span.baseline_text,
                        confidence_delta=None,
                        rationale=f"BUDGET_CAP_REACHED: Exceeded maximum {max_challengers} challenger evaluations per utterance (Risk rank #{rank+1}, score {r_score:.3f} [{r_factors}] below top-K cutoff).",
                        timing_status=TimingStatus.UNALTERED,
                        protected_guard_triggered=False,
                        candidates=[
                            Candidate(
                                candidate_text=span.baseline_text,
                                source=CandidateSource.BASELINE,
                                confidence=span.confidence
                            )
                        ]
                    )
                )
                continue

            # Check if word timing is missing (P1-03: no crop at zero for missing word timing)
            if not has_word_timing or (span.start_sec == 0.0 and span.end_sec == 0.0):
                decisions.append(
                    Decision(
                        span_id=span.span_id,
                        token_index=span.token_index,
                        status=DecisionStatus.NEEDS_REVIEW,
                        selected_text=span.baseline_text,
                        confidence_delta=None,
                        rationale="TIMING_UNAVAILABLE: Provider response lacked word-level timestamps; crop-based challenger evaluation skipped.",
                        timing_status=TimingStatus.TIMING_UNAVAILABLE,
                        protected_guard_triggered=False,
                        candidates=[
                            Candidate(
                                candidate_text=span.baseline_text,
                                source=CandidateSource.BASELINE,
                                confidence=span.confidence
                            )
                        ]
                    )
                )
                continue

            # Prepare spoken context prompt
            context_prompt = build_context_prompt(
                words=words,
                target_span=span,
                glossary=cvd_input.glossary
            )

            # Slice target audio crop
            try:
                crop_bytes, crop_start, crop_end = crop_audio_segment(
                    audio_path=cvd_input.audio_path,
                    start_sec=span.start_sec,
                    end_sec=span.end_sec,
                    audio_bytes=audio_bytes
                )
            except Exception as e:
                pipeline_status = PipelineStatus.DEGRADED
                degradation_reason = f"Audio crop failure: {type(e).__name__} - {str(e)}"
                decisions.append(
                    Decision(
                        span_id=span.span_id,
                        token_index=span.token_index,
                        status=DecisionStatus.NEEDS_REVIEW,
                        selected_text=span.baseline_text,
                        confidence_delta=None,
                        rationale=f"Audio crop failure: {type(e).__name__}",
                        timing_status=TimingStatus.UNALTERED,
                        candidates=[
                            Candidate(
                                candidate_text=span.baseline_text,
                                source=CandidateSource.BASELINE,
                                confidence=span.confidence
                            )
                        ]
                    )
                )
                continue

            crop_duration = crop_end - crop_start

            # Challenger ASR call
            try:
                challenger_resp = self.adapter.transcribe(
                    audio_bytes=crop_bytes,
                    filename=f"crop_{span.span_id}.wav",
                    language=cvd_input.language,
                    prompt=context_prompt,
                    temperature=0.0,
                    request_kind="challenger"
                )
            except GroqASRError as e:
                pipeline_status = PipelineStatus.DEGRADED
                degradation_reason = f"Provider degraded: {str(e)}"
                decisions.append(
                    Decision(
                        span_id=span.span_id,
                        token_index=span.token_index,
                        status=DecisionStatus.NEEDS_REVIEW,
                        selected_text=span.baseline_text,
                        confidence_delta=None,
                        rationale=f"Challenger ASR degraded: {str(e)}",
                        timing_status=TimingStatus.UNALTERED,
                        candidates=[
                            Candidate(
                                candidate_text=span.baseline_text,
                                source=CandidateSource.BASELINE,
                                confidence=span.confidence
                            )
                        ]
                    )
                )
                continue

            # Validate challenger envelope
            if not isinstance(challenger_resp, dict):
                pipeline_status = PipelineStatus.DEGRADED
                degradation_reason = f"Challenger returned non-object response: {type(challenger_resp).__name__}"
                decisions.append(
                    Decision(
                        span_id=span.span_id,
                        token_index=span.token_index,
                        status=DecisionStatus.NEEDS_REVIEW,
                        selected_text=span.baseline_text,
                        confidence_delta=None,
                        rationale="Malformed challenger response object",
                        timing_status=TimingStatus.UNALTERED,
                        candidates=[
                            Candidate(
                                candidate_text=span.baseline_text,
                                source=CandidateSource.BASELINE,
                                confidence=span.confidence
                            )
                        ]
                    )
                )
                continue

            # Inspect challenger word timestamps (P1-06: malformed challenger words degrade and abstain)
            try:
                challenger_words = parse_words_from_groq(challenger_resp, coordinate=TimestampCoordinate.CROP_LOCAL)
            except (ValueError, TypeError) as e:
                pipeline_status = PipelineStatus.DEGRADED
                degradation_reason = f"Challenger words malformed: {str(e)}"
                decisions.append(
                    Decision(
                        span_id=span.span_id,
                        token_index=span.token_index,
                        status=DecisionStatus.NEEDS_REVIEW,
                        selected_text=span.baseline_text,
                        confidence_delta=None,
                        rationale=f"Malformed challenger words: {str(e)}",
                        timing_status=TimingStatus.UNALTERED,
                        candidates=[
                            Candidate(
                                candidate_text=span.baseline_text,
                                source=CandidateSource.BASELINE,
                                confidence=span.confidence
                            )
                        ]
                    )
                )
                continue

            # Validate challenger text field (P1-04: malformed text degrades pipeline)
            raw_chal_text = challenger_resp.get("text")
            if raw_chal_text is None or not isinstance(raw_chal_text, str):
                pipeline_status = PipelineStatus.DEGRADED
                degradation_reason = f"Challenger returned malformed text: expected string, got {type(raw_chal_text).__name__}"
                decisions.append(
                    Decision(
                        span_id=span.span_id,
                        token_index=span.token_index,
                        status=DecisionStatus.NEEDS_REVIEW,
                        selected_text=span.baseline_text,
                        confidence_delta=None,
                        rationale=f"Malformed challenger response: expected string for text, got {type(raw_chal_text).__name__}",
                        timing_status=TimingStatus.UNALTERED,
                        protected_guard_triggered=False,
                        candidates=[
                            Candidate(
                                candidate_text=span.baseline_text,
                                source=CandidateSource.BASELINE,
                                confidence=span.confidence
                            )
                        ]
                    )
                )
                continue

            challenger_text = raw_chal_text.strip()
            if not challenger_text:
                decisions.append(
                    Decision(
                        span_id=span.span_id,
                        token_index=span.token_index,
                        status=DecisionStatus.KEEP_BASELINE,
                        selected_text=span.baseline_text,
                        confidence_delta=None,
                        rationale="CHALLENGER_EMPTY: Challenger returned empty text transcript; retained baseline.",
                        timing_status=TimingStatus.UNALTERED,
                        protected_guard_triggered=False,
                        candidates=[
                            Candidate(
                                candidate_text=span.baseline_text,
                                source=CandidateSource.BASELINE,
                                confidence=span.confidence
                            )
                        ]
                    )
                )
                continue

            # Challenger consistency check: verify word tokens and text do not contradict (disjointness & target candidate agreement)
            if challenger_words:
                words_combined_text = " ".join(getattr(cw, "word", "") for cw in challenger_words).strip().lower()
                clean_text = re.sub(r"[^\w\s]", "", challenger_text.lower()).strip()
                clean_words = re.sub(r"[^\w\s]", "", words_combined_text).strip()
                text_tokens = set(clean_text.split())
                word_tokens = set(clean_words.split())

                # Check 1: Token disjointness
                if text_tokens and word_tokens and not (text_tokens & word_tokens):
                    decisions.append(
                        Decision(
                            span_id=span.span_id,
                            token_index=span.token_index,
                            status=DecisionStatus.NEEDS_REVIEW,
                            selected_text=span.baseline_text,
                            confidence_delta=None,
                            rationale="CHALLENGER_INCONSISTENCY: Challenger words and text are disjoint; escalated to human review.",
                            timing_status=TimingStatus.UNALTERED,
                            protected_guard_triggered=False,
                            candidates=[
                                Candidate(
                                    candidate_text=span.baseline_text,
                                    source=CandidateSource.BASELINE,
                                    confidence=span.confidence
                                )
                            ]
                        )
                    )
                    continue

                # Check 2: Target-aware consistency between text and word alignment
                confusion_candidates = set(re.sub(r"[^\w]", "", c).lower() for c in span.confusion_set if c.strip())
                if confusion_candidates:
                    text_cand_matches = text_tokens & confusion_candidates
                    word_cand_matches = word_tokens & confusion_candidates
                    if text_cand_matches and word_cand_matches and not (text_cand_matches & word_cand_matches):
                        decisions.append(
                            Decision(
                                span_id=span.span_id,
                                token_index=span.token_index,
                                status=DecisionStatus.NEEDS_REVIEW,
                                selected_text=span.baseline_text,
                                confidence_delta=None,
                                rationale=f"CHALLENGER_INCONSISTENCY: Target candidate mismatch between text ({sorted(text_cand_matches)}) and word alignment ({sorted(word_cand_matches)}); escalated to human review.",
                                timing_status=TimingStatus.UNALTERED,
                                protected_guard_triggered=False,
                                candidates=[
                                    Candidate(
                                        candidate_text=span.baseline_text,
                                        source=CandidateSource.BASELINE,
                                        confidence=span.confidence
                                    )
                                ]
                            )
                        )
                        continue

            candidates: List[Candidate] = [
                Candidate(
                    candidate_text=span.baseline_text,
                    source=CandidateSource.BASELINE,
                    confidence=span.confidence,
                    context_alignment_score=None
                )
            ]

            # Target span in crop-local coordinates
            target_start_crop = span.start_sec - crop_start
            target_end_crop = span.end_sec - crop_start

            has_precise_timing = False
            malformed_timestamp_detected = False

            if challenger_words:
                for cw in challenger_words:
                    cw_start = getattr(cw, "start_sec", getattr(cw, "start", 0.0))
                    cw_end = getattr(cw, "end_sec", getattr(cw, "end", 0.0))
                    cw_word = getattr(cw, "word", "")
                    cw_conf = getattr(cw, "confidence", None)
                    cw_coord = getattr(cw, "coordinate", TimestampCoordinate.CROP_LOCAL)

                    # Explicit coordinate normalization without numeric value inference
                    if cw_coord == TimestampCoordinate.CROP_LOCAL:
                        cw_s = cw_start
                        cw_e = cw_end
                    elif cw_coord == TimestampCoordinate.UTTERANCE_GLOBAL:
                        try:
                            cw_s = convert_timestamp_coordinate(cw_start, crop_start, TimestampCoordinate.UTTERANCE_GLOBAL, TimestampCoordinate.CROP_LOCAL)
                            cw_e = convert_timestamp_coordinate(cw_end, crop_start, TimestampCoordinate.UTTERANCE_GLOBAL, TimestampCoordinate.CROP_LOCAL)
                        except ValueError as err:
                            pipeline_status = PipelineStatus.DEGRADED
                            degradation_reason = f"MALFORMED_CHALLENGER_TIMESTAMP: {err}"
                            malformed_timestamp_detected = True
                            break
                    else:
                        pipeline_status = PipelineStatus.DEGRADED
                        degradation_reason = f"UNKNOWN_COORDINATE_SYSTEM: {cw_coord}"
                        malformed_timestamp_detected = True
                        break

                    # 1. Zero or inverted duration check (P1 / Run 05 fail-closed)
                    if cw_e <= cw_s:
                        pipeline_status = PipelineStatus.DEGRADED
                        degradation_reason = f"ZERO_OR_NEGATIVE_DURATION_TIMESTAMP: word '{cw_word}' interval [{cw_s:.4f}, {cw_e:.4f}] non-positive duration"
                        malformed_timestamp_detected = True
                        break

                    # 2. Bounds check: candidate must be strictly within crop window [0, crop_duration] (P1-02 fail-closed)
                    if cw_s < 0.0 or cw_s > crop_duration or cw_e > crop_duration:
                        pipeline_status = PipelineStatus.DEGRADED
                        degradation_reason = f"OUT_OF_BOUNDS_CHALLENGER_TIMESTAMP: word '{cw_word}' interval [{cw_s:.4f}, {cw_e:.4f}] outside crop [0.0, {crop_duration:.4f}]"
                        malformed_timestamp_detected = True
                        break

                    # 3. Overlap check: candidate must genuinely overlap target interval in crop (P1-04)
                    overlap = min(cw_e, target_end_crop) - max(cw_s, target_start_crop)
                    if overlap <= 0:
                        continue

                    norm_cw = re.sub(r"[^\w]", "", cw_word).lower()
                    for c_word in span.confusion_set:
                        if norm_cw == c_word.strip().lower():
                            candidates.append(
                                Candidate(
                                    candidate_text=c_word,
                                    source=CandidateSource.GROQ_CHALLENGER,
                                    confidence=cw_conf,
                                    context_alignment_score=None
                                )
                            )
                            has_precise_timing = True

                if malformed_timestamp_detected:
                    decision = Decision(
                        span_id=span.span_id,
                        token_index=span.token_index,
                        status=DecisionStatus.NEEDS_REVIEW,
                        selected_text=span.baseline_text,
                        confidence_delta=0.0,
                        rationale=f"MALFORMED_CHALLENGER_TIMESTAMP: Challenger returned invalid or out-of-bounds timestamp coordinate relative to crop window",
                        timing_status=TimingStatus.NEEDS_MANUAL_ALIGNMENT,
                        protected_guard_triggered=False,
                        candidates=candidates
                    )
                    decisions.append(decision)
                    continue
            else:
                challenger_tokens = re.findall(r"\b\w+\b", challenger_text.lower())
                for c_word in span.confusion_set:
                    c_norm = c_word.strip().lower()
                    if c_norm in challenger_tokens:
                        candidates.append(
                            Candidate(
                                candidate_text=c_word,
                                source=CandidateSource.GROQ_CHALLENGER,
                                confidence=challenger_resp.get("confidence"),
                                context_alignment_score=None
                            )
                        )

            # Arbitrate using policy
            decision = evaluate_decision(
                span=span,
                candidates=candidates,
                has_precise_timing=has_precise_timing
            )

            if decision.status == DecisionStatus.SELECT_ALTERNATIVE:
                # Token boundary and substring guard (P1-02):
                # Verify source token exists as a discrete whole word in baseline_text
                if not re.search(rf"(?<!\w){re.escape(span.baseline_text)}(?!\w)", baseline_text):
                    decision = Decision(
                        span_id=span.span_id,
                        token_index=span.token_index,
                        status=DecisionStatus.NEEDS_REVIEW,
                        selected_text=span.baseline_text,
                        confidence_delta=decision.confidence_delta,
                        rationale=f"TOKEN_ALIGNMENT_MISMATCH: Disputed token '{span.baseline_text}' does not match whole word boundary in baseline transcript.",
                        timing_status=TimingStatus.UNALTERED,
                        protected_guard_triggered=False,
                        candidates=candidates
                    )
                else:
                    span_replacements[span.token_index] = decision.selected_text

            decisions.append(decision)

        # Sort decisions deterministically by token_index to preserve transcript order
        decisions.sort(key=lambda d: d.token_index)

        # Step 5: Reconstruct Resolved Transcript (P1-04: preserve spacing and punctuation)
        if shadow_mode or not span_replacements:
            resolved_text = baseline_text
        else:
            resolved_text = reconstruct_transcript(baseline_text, words, span_replacements)

        return CVDResult(
            utterance_id=cvd_input.utterance_id,
            tenant_id=cvd_input.tenant_id,
            asset_hash=cvd_input.asset_hash,
            pipeline_status=pipeline_status,
            simulation=is_simulation,
            is_shadow=shadow_mode,
            quality_report=qa_report,
            baseline_transcript=baseline_text,
            resolved_transcript=resolved_text,
            spans_evaluated=len(detected_spans),
            decisions=decisions,
            degradation_reason=degradation_reason
        )