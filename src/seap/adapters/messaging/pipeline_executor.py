"""Leased, revision-safe execution of the SEAP processing pipeline."""

from __future__ import annotations

import inspect
import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Protocol, runtime_checkable

from seap.adapters.messaging.dlq import (
    PermanentError,
    StaleRevisionError,
    TransientError,
)
from seap.adapters.storage.local_s3_store import (
    StorageIntegrityError,
    StorageNotFoundError,
    StorageSecurityError,
)
from seap.domain.rubric import RubricCriterion
from seap.features.contracts import (
    AcousticFeaturesResult,
    CandidateEvidence,
    FeatureExtractionBundle,
    LinguisticFeaturesResult,
    SpeechRateWindow,
)
from seap.domain.evidence import EvidenceType
from seap.rubric_mapper.contracts import AbstentionReason, RubricMappingContext
from seap.voice.contracts import (
    ASRSegmentEvidence,
    AudioQualityReport,
    CVDWordSpan,
    TimestampCoordinate,
    TimingStatus,
)
from seap.voice.groq_adapter import (
    GroqASRError,
    parse_segments_from_groq,
    parse_words_from_groq,
)

logger = logging.getLogger(__name__)

STAGES = ("VERIFY", "NORMALIZE", "ASR", "FEATURES", "PROPOSALS")


@runtime_checkable
class ASRProvider(Protocol):
    def transcribe(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        language: str = "vi",
    ) -> Dict[str, Any]:
        ...


class PipelineExecutor:
    """Executes pipeline stages under database leases and fencing tokens."""

    def __init__(
        self,
        settings,
        db,
        storage,
        submission_repo,
        pipeline_repo,
        rubric_repo,
        evidence_repo,
        outbox_repo,
        rubric_mapper,
        asr_provider_factory,
    ) -> None:
        self.settings = settings
        self.db = db
        self.storage = storage
        self.submission_repo = submission_repo
        self.pipeline_repo = pipeline_repo
        self.rubric_repo = rubric_repo
        self.evidence_repo = evidence_repo
        self.outbox_repo = outbox_repo
        self.rubric_mapper = rubric_mapper
        self.asr_provider_factory = asr_provider_factory

    def execute_run(
        self,
        tenant_id,
        run_id,
        worker_id="worker-1",
        input_revision=None,
        lease_ttl_seconds=None,
        max_attempts=3,
    ):
        results = []
        for stage in STAGES:
            result = self.execute_stage(
                tenant_id, run_id, stage, worker_id=worker_id,
                input_revision=input_revision,
                lease_ttl_seconds=lease_ttl_seconds,
                max_attempts=max_attempts,
            )
            results.append(result)
            if result.get("status") not in ("SUCCEEDED", "SKIPPED"):
                break
        return {"run_id": str(run_id), "stages": results,
                "status": results[-1].get("status") if results else "PENDING"}

    def execute_stage(
        self,
        tenant_id,
        run_id,
        stage_name,
        worker_id="worker-1",
        input_revision=None,
        lease_ttl_seconds=None,
        max_attempts=3,
        simulate_before_commit=None,
    ):
        stage = str(stage_name).upper()
        if stage not in STAGES:
            raise ValueError(f"Unsupported pipeline stage: {stage_name}")
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")

        lease_ttl = lease_ttl_seconds or getattr(self.settings, "lease_ttl_seconds", 120)
        with self.db.tenant_session(str(tenant_id)) as conn:
            run = self.pipeline_repo.get_run(conn, tenant_id, run_id)
            if run is None:
                raise PermanentError("Pipeline run not found", "PIPELINE_RUN_NOT_FOUND")
            revision = int(input_revision if input_revision is not None else run["input_revision"])
            if int(run["input_revision"]) != revision:
                raise StaleRevisionError(
                    f"Requested input revision {revision} is no longer current"
                )
            lease = self.pipeline_repo.claim_stage_lease(
                conn, tenant_id, run_id, stage, revision, worker_id,
                lease_ttl_seconds=lease_ttl,
            )
        if lease is None:
            return {"stage": stage, "status": "SKIPPED", "reason": "lease_not_claimed"}

        token = int(lease["fencing_token"])
        attempt = int(lease.get("attempts") or 1)
        try:
            artifact = self._execute_work(
                tenant_id, run_id, stage, revision, lease
            )
            with self.db.tenant_session(str(tenant_id)) as conn:
                if simulate_before_commit is not None:
                    simulate_before_commit(conn, stage, revision, token)
                current = self.pipeline_repo.get_run(conn, tenant_id, run_id)
                if current is None or int(current["input_revision"]) != revision:
                    raise StaleRevisionError(
                        f"Pipeline run revision changed while executing {stage}"
                    )
                self._persist_artifact(
                    conn, tenant_id, run_id, stage, revision, artifact
                )
                if stage == "VERIFY" and str(current.get("status")) == "VERIFIED":
                    self.pipeline_repo.update_run_status(
                        conn, tenant_id, run_id, "PROCESSING"
                    )
                elif stage == "PROPOSALS":
                    target = (
                        "NEEDS_MANUAL_ALIGNMENT"
                        if artifact.get("needs_manual_alignment")
                        else "READY_FOR_REVIEW"
                    )
                    self.pipeline_repo.update_run_status(
                        conn, tenant_id, run_id, target
                    )
                self._transition_submission_status(
                    conn, tenant_id, context_submission_id=current.get("submission_id"),
                    allowed_current=("VERIFIED",) if stage == "VERIFY" else (
                        ("PROCESSING",) if stage == "PROPOSALS" else ()
                    ),
                    target=(
                        "PROCESSING" if stage == "VERIFY" else
                        ("NEEDS_MANUAL_ALIGNMENT" if artifact.get("needs_manual_alignment") else "READY_FOR_REVIEW")
                    ),
                ) if stage in ("VERIFY", "PROPOSALS") else None
                completed = self.pipeline_repo.complete_stage(
                    conn, tenant_id, run_id, stage, revision,
                    worker_id, token,
                    output_artifact_id=artifact.get("artifact_id"),
                )
            return {
                "stage": stage, "status": "SUCCEEDED",
                "input_revision": revision, "fencing_token": token,
                "output": artifact, "execution": completed,
            }
        except (TransientError, PermanentError) as exc:
            retryable = isinstance(exc, TransientError) and attempt < max_attempts
            with self.db.tenant_session(str(tenant_id)) as conn:
                run_for_submission = self.pipeline_repo.get_run(conn, tenant_id, run_id)
                if not retryable:
                    self._transition_submission_status(
                        conn, tenant_id,
                        context_submission_id=(run_for_submission or {}).get("submission_id"),
                        allowed_current=("PROCESSING",),
                        target="FAILED",
                    )
                failed = self.pipeline_repo.fail_stage(
                    conn, tenant_id, run_id, stage, revision,
                    worker_id, token, retryable=retryable,
                )
                if not retryable:
                    self.outbox_repo.enqueue(
                        conn=conn, tenant_id=tenant_id,
                        event_type="DLQ_DEAD_LETTER",
                        aggregate_type="StageExecution",
                        aggregate_id=failed.get("id", run_id),
                        payload={
                            "run_id": str(run_id), "stage_name": stage,
                            "input_revision": revision,
                            "error_code": getattr(exc, "error_code", type(exc).__name__),
                            "error_message": str(exc), "worker_id": worker_id,
                            "stage_execution_id": str(failed.get("id")) if failed.get("id") else None,
                        },
                    )
            return {
                "stage": stage, "status": "RETRY_WAIT" if retryable else "DEAD_LETTERED",
                "error": str(exc), "error_code": getattr(exc, "error_code", None),
            }

    def _execute_work(self, tenant_id, run_id, stage, revision, lease):
        context = self._load_context(tenant_id, run_id)
        submission = context["submission"]
        sid = str(context.get("submission_id") or self._value(submission, "id"))
        tid = str(tenant_id)
        with self.db.tenant_session(str(tenant_id)) as conn:
            audio = self._audio_bytes(conn, tenant_id, context["submission_id"])
        base = {"submission": submission, "submission_id": sid, "audio_bytes": audio}

        if stage == "VERIFY":
            from seap.voice.quality import analyze_audio_bytes
            quality = analyze_audio_bytes(audio)
            if not quality.is_valid or quality.quality_status == "REJECT":
                raise PermanentError("Audio rejected by audio quality verification", "AUDIO_REJECTED")
            qa_uri = f"store://audio/{tid}/{sid}/qa_{run_id}_v{revision}.json"
            self._storage_put(
                qa_uri,
                json.dumps(self._jsonable(quality), ensure_ascii=False).encode("utf-8"),
                "application/json",
            )
            return {**base, "audio_quality": quality, "qa_uri": qa_uri, "artifact_id": qa_uri}

        if stage == "NORMALIZE":
            from seap.audio.canonicalize import canonicalize_audio
            canon = canonicalize_audio(audio)
            if not canon.success:
                raise PermanentError(
                    canon.error_message or "Audio canonicalization failed",
                    "AUDIO_CANONICALIZATION_FAILED",
                )
            wav = canon.canonical_bytes
            uri = f"store://audio/{tid}/{sid}/canonical_v{revision}.wav"
            self._storage_put(uri, wav, "audio/wav")
            return {**base, "canonical_audio": wav, "audio_uri": uri, "artifact_id": uri}

        canonical_uri = f"store://audio/{tid}/{sid}/canonical_v{revision}.wav"
        canonical = self._storage_get(canonical_uri)
        if canonical is None and revision > 1:
            canonical = self._storage_get(f"store://audio/{tid}/{sid}/canonical_v1.wav")
        if canonical is None:
            canonical = audio

        if stage == "ASR":
            transcript_uri = f"store://transcripts/{tid}/{sid}/{run_id}/v{revision}.json"
            if revision > 1:
                existing_tx = self._storage_get(transcript_uri)
                if existing_tx is not None:
                    transcript = json.loads(existing_tx.decode("utf-8"))
                    return {**base, "transcript": transcript, "transcript_uri": transcript_uri,
                            "artifact_id": transcript_uri}
            provider = self.asr_provider_factory() if self.asr_provider_factory else None
            if provider is None:
                raise TransientError("ASR provider is unavailable", "ASR_PROVIDER_UNAVAILABLE")
            try:
                response = provider.transcribe(canonical, filename="audio.wav", language="vi")
            except GroqASRError as exc:
                if exc.is_degraded or "timeout" in str(exc).lower():
                    raise TransientError(str(exc), "ASR_TRANSIENT") from exc
                raise PermanentError(str(exc), "ASR_PROVIDER_REJECTED") from exc
            except (TimeoutError, ConnectionError) as exc:
                raise TransientError(str(exc), "ASR_TRANSIENT") from exc
            except Exception as exc:
                raise PermanentError(str(exc), "ASR_PROVIDER_REJECTED") from exc
            if response is None:
                raise TransientError("ASR provider returned no response", "ASR_EMPTY_RESPONSE")
            if not isinstance(response, dict) or not any(k in response for k in ("text", "words", "segments")):
                raise PermanentError("Malformed ASR response", "ASR_MALFORMED_RESPONSE")
            try:
                parsed_words = parse_words_from_groq(response)
                segments = parse_segments_from_groq(response)
                if not isinstance(segments, list):
                    raise ValueError("ASR segments must be a list")
            except Exception as exc:
                raise PermanentError(f"Could not parse ASR response: {exc}", "ASR_PARSE_REJECTED") from exc
            from seap.voice.student_corrector import StudentCorrector
            raw_text, corrected_text, corrections = StudentCorrector().analyze(
                response.get("text", ""), segments=response.get("segments", [])
            )
            from seap.voice.uncertainty import detect_uncertainty_spans
            uncertainty = detect_uncertainty_spans(parsed_words.words, segments=segments)
            transcript = {
                "response": response,
                "words": self._jsonable(parsed_words.words),
                "word_coordinate": parsed_words.coordinate.value,
                "segments": self._jsonable(segments),
                "raw_text": raw_text,
                "corrected_text": corrected_text,
                "corrections": self._jsonable(corrections),
                "uncertainty": self._jsonable(uncertainty),
            }
            self._storage_put(transcript_uri, json.dumps(
                transcript, ensure_ascii=False, default=str
            ).encode("utf-8"), "application/json")
            return {**base, "transcript": transcript, "transcript_uri": transcript_uri,
                    "artifact_id": transcript_uri}

        if stage == "FEATURES":
            from seap.features import extract_all_features
            transcript_uri = f"store://transcripts/{tid}/{sid}/{run_id}/v{revision}.json"
            raw = self._storage_get(transcript_uri)
            if raw is None:
                raise TransientError("Transcript artifact is missing", "TRANSCRIPT_MISSING")
            transcript = json.loads(raw.decode("utf-8"))
            cvd_words = self._transcript_words(transcript)
            features = extract_all_features(
                canonical, cvd_words,
                run_key=str(run_id), source_revision=revision,
            )
            feature_uri = f"store://transcripts/{tid}/{sid}/{run_id}/features_v{revision}.json"
            payload = self._jsonable(features)
            self._storage_put(feature_uri, json.dumps(
                payload, ensure_ascii=False, default=str
            ).encode("utf-8"), "application/json")
            return {**base, "features": payload, "features_uri": feature_uri,
                    "artifact_id": feature_uri}

        if stage == "PROPOSALS":
            return self._map_proposals(tenant_id, run_id, revision, context)
        raise ValueError(stage)

    def _load_context(self, tenant_id, run_id):
        with self.db.tenant_session(str(tenant_id)) as conn:
            run = self.pipeline_repo.get_run(conn, tenant_id, run_id)
            submission_id = run.get("submission_id") if run else None
            submission = None
            for method in ("get_by_id", "get_submission", "get"):
                fn = getattr(self.submission_repo, method, None)
                if fn is not None and submission_id is not None:
                    try:
                        submission = fn(conn, tenant_id, submission_id)
                    except TypeError:
                        submission = fn(conn=conn, tenant_id=tenant_id, submission_id=submission_id)
                    if submission:
                        break
            if run is None or submission is None:
                raise PermanentError("Pipeline run or submission not found", "PIPELINE_CONTEXT_MISSING")
            return {"run": run, "submission": submission, "submission_id": submission_id}

    def _map_proposals(self, tenant_id, run_id, revision, context):
        with self.db.tenant_session(str(tenant_id)) as conn:
            run = self.pipeline_repo.get_run(conn, tenant_id, run_id)
            rubric_revision_id = str(run["rubric_revision_id"])
            criteria_rows = self.rubric_repo.list_criteria(conn, tenant_id, run["rubric_revision_id"])
            criteria = tuple(
                RubricCriterion(
                    id=str(self._value(row, "id")),
                    tenant_id=str(tenant_id),
                    rubric_revision_id=rubric_revision_id,
                    criterion_key=self._value(row, "criterion_key"),
                    title=self._value(row, "title"),
                    description=self._value(row, "description") or "",
                    min_value=float(self._value(row, "min_value") or 0),
                    max_value=float(self._value(row, "max_value") or 10),
                    weight=float(self._value(row, "weight") or 0),
                    ordinal_position=int(self._value(row, "ordinal_position") or 0),
                )
                for row in (criteria_rows or ())
            )
            sid = str(context["submission_id"])
            transcript_uri = f"store://transcripts/{tenant_id}/{sid}/{run_id}/v{revision}.json"
            feature_uri = f"store://transcripts/{tenant_id}/{sid}/{run_id}/features_v{revision}.json"
            qa_uri = f"store://audio/{tenant_id}/{sid}/qa_{run_id}_v{revision}.json"
            transcript_raw = self._storage_get(transcript_uri)
            feature_raw = self._storage_get(feature_uri)
            qa_raw = self._storage_get(qa_uri)
            if qa_raw is None and revision > 1:
                qa_raw = self._storage_get(
                    f"store://audio/{tenant_id}/{sid}/qa_{run_id}_v1.json"
                )
            if not criteria:
                raise PermanentError("No rubric criteria found", "RUBRIC_CRITERIA_MISSING")
            if transcript_raw is None or feature_raw is None:
                raise PermanentError("Transcript or feature artifact is missing", "MAPPING_INPUT_MISSING")
            transcript = json.loads(transcript_raw.decode("utf-8"))
            features = json.loads(feature_raw.decode("utf-8"))
            quality_data = json.loads(qa_raw.decode("utf-8")) if qa_raw else {}
            quality = AudioQualityReport(
                is_valid=bool(quality_data.get("is_valid", False)),
                duration_sec=float(quality_data.get("duration_sec", 0)),
                sample_rate_hz=int(quality_data.get("sample_rate_hz", 0)),
                channels=int(quality_data.get("channels", 0)),
                peak_ratio=float(quality_data.get("peak_ratio", 0)),
                rms_dbfs=float(quality_data.get("rms_dbfs", -100)),
                issues=list(quality_data.get("issues", [])),
                quality_status=str(quality_data.get("quality_status", "REJECT")),
            )
            segments = tuple(
                ASRSegmentEvidence(
                    id=int(item.get("id", index)),
                    start_sec=float(item["start_sec"]),
                    end_sec=float(item["end_sec"]),
                    text=str(item.get("text", "")),
                    seek=int(item.get("seek", 0)),
                    avg_logprob=item.get("avg_logprob"),
                    no_speech_prob=item.get("no_speech_prob"),
                    compression_ratio=item.get("compression_ratio"),
                    temperature=item.get("temperature"),
                )
                for index, item in enumerate(transcript.get("segments", []))
            )
            words = self._transcript_words(transcript)
            timing_status = (
                TimingStatus.PRECISE_ALIGNED
                if words and all(word.end_sec > word.start_sec for word in words)
                else TimingStatus.NEEDS_MANUAL_ALIGNMENT
            )
            ctx = RubricMappingContext(
                tenant_id=str(tenant_id),
                run_id=str(run_id),
                rubric_revision_id=rubric_revision_id,
                criteria=criteria,
                source_revision=revision,
                proposal_revision=1,
                audio_quality=quality,
                timing_status=timing_status,
                asr_segments=segments,
            )
            feature_bundle = self._feature_bundle(features)
            mapped = self.rubric_mapper.map_bundle(feature_bundle, ctx)
            return {
                "artifact_id": None,
                "needs_manual_alignment": any(
                    AbstentionReason.NEEDS_MANUAL_ALIGNMENT in getattr(res, "abstention_reasons", ())
                    for res in getattr(mapped, "results", ())
                ),
                "mapping_result": mapped,
                "mapping": self._jsonable(mapped),
                "rubric_revision_id": rubric_revision_id,
            }

    def _persist_artifact(self, conn, tenant_id, run_id, stage, revision, artifact):
        if stage != "PROPOSALS":
            return None

        mapped = artifact.get("mapping_result")
        if mapped is None:
            raise PermanentError("Rubric mapper returned no mapping result", "RUBRIC_MAPPING_EMPTY")

        for result in getattr(mapped, "results", ()):
            criterion_id = result.criterion_id
            evidence_id_map = {}
            for evidence in result.evidences:
                evidence_key = str(getattr(evidence, "id", id(evidence)))
                row = self.evidence_repo.insert_evidence(
                    conn, tenant_id, run_id, criterion_id,
                    artifact.get("rubric_revision_id"),
                    source_revision=revision,
                    word_ids=list(getattr(evidence, "word_ids", ())),
                    audio_start_ms=getattr(evidence, "audio_start_ms", None),
                    audio_end_ms=getattr(evidence, "audio_end_ms", None),
                    method_revision="v1",
                    status="VALID",
                    coverage_scope=getattr(evidence, "coverage_scope", None),
                    evidence_type=getattr(
                        getattr(evidence, "evidence_type", "SPAN_DIRECT"),
                        "value",
                        getattr(evidence, "evidence_type", "SPAN_DIRECT"),
                    ),
                )
                evidence_id_map[evidence_key] = str(row["id"])

            proposal = result.proposal
            linked_ids = [
                evidence_id_map[str(getattr(item, "id", id(item)))]
                for item in result.evidences
                if str(getattr(item, "id", id(item))) in evidence_id_map
            ]
            self.evidence_repo.insert_proposal_with_evidence(
                conn, tenant_id, run_id, criterion_id,
                artifact.get("rubric_revision_id"), linked_ids,
                getattr(proposal, "proposed_value", None),
                getattr(proposal, "rationale", ""),
                getattr(proposal, "confidence", None),
                getattr(proposal, "model_revision", "seap_rule_mapper_v1.0"),
                status=getattr(proposal.status, "value", proposal.status),
                input_revision=revision,
            )
        return None

    def _audio_bytes(self, conn, tenant_id, submission_id):
        asset = self.submission_repo.get_audio_asset(conn, tenant_id, submission_id)
        if not asset:
            raise PermanentError("Submission audio asset is unavailable", "AUDIO_NOT_FOUND")
        object_key = str(asset["object_key"])
        uri = (
            object_key
            if object_key.startswith("store://")
            else f"store://audio/{object_key.lstrip('/')}"
        )
        try:
            return self.storage.get_bytes(uri, expected_sha256=asset.get("sha256"))
        except (StorageIntegrityError, StorageSecurityError, StorageNotFoundError) as exc:
            raise PermanentError(str(exc), "AUDIO_STORAGE_INVALID") from exc

    def _storage_get(self, uri):
        try:
            return self.storage.get_bytes(uri)
        except StorageNotFoundError:
            return None

    def _storage_put(self, uri, data, content_type):
        for name in ("put_bytes", "write", "put", "upload"):
            fn = getattr(self.storage, name, None)
            if fn:
                try:
                    return fn(uri, data, content_type=content_type)
                except TypeError:
                    return fn(uri, data)
        raise TransientError("Storage adapter does not support writes", "STORAGE_WRITE_UNAVAILABLE")

    @staticmethod
    def _feature_bundle(payload):
        def candidate(item):
            values = dict(item)
            raw_type = values.get("evidence_type", EvidenceType.SPAN_DIRECT.value)
            values["evidence_type"] = EvidenceType(raw_type)
            values["word_ids"] = tuple(values.get("word_ids", ()))
            return CandidateEvidence(**values)

        acoustic_data = dict(payload.get("acoustic", {}))
        acoustic_data["speech_rate_windows"] = tuple(
            SpeechRateWindow(**item)
            for item in acoustic_data.get("speech_rate_windows", ())
        )
        acoustic_data["candidates"] = tuple(
            candidate(item) for item in acoustic_data.get("candidates", ())
        )
        acoustic = AcousticFeaturesResult(**acoustic_data)

        linguistic_data = dict(payload.get("linguistic", {}))
        linguistic_data["candidates"] = tuple(
            candidate(item) for item in linguistic_data.get("candidates", ())
        )
        linguistic = LinguisticFeaturesResult(**linguistic_data)
        return FeatureExtractionBundle(
            source_revision=int(payload["source_revision"]),
            rule_version=str(payload["rule_version"]),
            acoustic=acoustic,
            linguistic=linguistic,
        )

    def _transition_submission_status(
        self, conn, tenant_id, context_submission_id, allowed_current, target
    ):
        if not context_submission_id or not allowed_current:
            return None
        submission = self.submission_repo.get_submission(
            conn, tenant_id, context_submission_id
        )
        current = self._value(submission, "status") if submission else None
        current = getattr(current, "value", current)
        if current in allowed_current:
            return self.submission_repo.update_status(
                conn, tenant_id, context_submission_id, target,
                expected_current_status=current,
            )
        return None

    @staticmethod
    def _transcript_words(transcript):
        raw_words = transcript.get("words", ())
        if isinstance(raw_words, dict):
            raw_words = raw_words.get("words", ())
        coordinate_value = transcript.get("word_coordinate", "UTTERANCE_GLOBAL")
        coordinate = TimestampCoordinate(coordinate_value)
        words = []
        for item in raw_words or ():
            if isinstance(item, CVDWordSpan):
                words.append(item)
                continue
            item_coordinate = item.get("coordinate", coordinate.value)
            if isinstance(item_coordinate, dict):
                item_coordinate = item_coordinate.get("value", coordinate.value)
            words.append(CVDWordSpan(
                word=str(item.get("word", "")),
                start_sec=float(item.get("start_sec", item.get("start", 0))),
                end_sec=float(item.get("end_sec", item.get("end", 0))),
                confidence=item.get("confidence"),
                coordinate=TimestampCoordinate(item_coordinate),
            ))
        return words

    @staticmethod
    def _value(value, key):
        return value.get(key) if isinstance(value, dict) else getattr(value, key, None)

    @staticmethod
    def _jsonable(value):
        if hasattr(value, "to_dict"):
            return value.to_dict()
        if hasattr(value, "__dataclass_fields__"):
            from dataclasses import asdict
            return asdict(value)
        if isinstance(value, dict):
            return {str(k): PipelineExecutor._jsonable(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [PipelineExecutor._jsonable(v) for v in value]
        if hasattr(value, "value"):
            return value.value
        return value
