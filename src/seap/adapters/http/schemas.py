"""HTTP request/response DTOs for the SEAP API (Pydantic v2)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from seap.domain.enums import ReviewAction, SubmissionStatus, StageName, StageStatus
from seap.domain.feedback import (
    FeedbackErrorType,
    FeedbackStage,
    FeedbackVerificationStatus,
)


class APIModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        use_enum_values=True,
        json_encoders={datetime: lambda value: value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")},
    )


class ErrorDetail(APIModel):
    code: str
    message: str
    trace_id: str


class ErrorResponse(APIModel):
    error: ErrorDetail


class DevTokenRequest(APIModel):
    subject: str
    role: str
    tenant_id: str
    email: Optional[str] = None
    user_id: Optional[str] = None
    expires_in: int = Field(default=3600, gt=0)


class DevTokenResponse(APIModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class CreateSubmissionRequest(APIModel):
    title: Optional[str] = None
    course_id: Optional[str] = None
    consent_version: str = "v1.0"


class SubmissionResponse(APIModel):
    submission_id: str
    tenant_id: str
    student_user_id: Optional[str] = None
    title: Optional[str] = None
    course_id: Optional[str] = None
    status: SubmissionStatus
    created_at: datetime
    updated_at: Optional[datetime] = None


class SubmissionListResponse(APIModel):
    items: list[SubmissionResponse] = Field(default_factory=list)
    total: int = Field(ge=0)
    limit: Optional[int] = Field(default=None, ge=1)
    offset: int = Field(default=0, ge=0)


class UploadInitRequest(APIModel):
    filename: str
    content_type: str
    size_bytes: int = Field(gt=0)
    sha256: Optional[str] = None


class UploadSessionResponse(APIModel):
    upload_session_id: str
    submission_id: str
    upload_target: Optional[str] = None
    upload_url: Optional[str] = None
    object_key: Optional[str] = None
    expires_at: datetime
    status: str


class CompleteSubmissionRequest(APIModel):
    upload_session_id: str
    consent_granted: bool
    consent_version: Optional[str] = None
    sha256: Optional[str] = None


class CompletionResponse(APIModel):
    submission_id: str
    run_id: Optional[str] = None
    job_id: Optional[str] = None
    status: SubmissionStatus | str
    completed_at: datetime


class StartRunRequest(APIModel):
    pipeline_version: Optional[str] = None
    rubric_revision_id: Optional[str] = None


class RunResponse(APIModel):
    run_id: str
    submission_id: str
    status: StageStatus | str
    current_stage: Optional[str] = None
    input_revision: int = Field(default=1, ge=1)
    pipeline_version: Optional[str] = None
    rubric_revision_id: Optional[str] = None
    stages: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
    updated_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class TranscriptResponse(APIModel):
    transcript_id: Optional[str] = None
    run_id: str
    revision: int = Field(ge=1)
    raw_text: Optional[str] = None
    corrected_text: Optional[str] = None
    text: Optional[str] = None
    segments: list[dict[str, Any]] = Field(default_factory=list)
    words: list[dict[str, Any]] = Field(default_factory=list)
    uncertainty: list[dict[str, Any]] = Field(default_factory=list)
    language: Optional[str] = None
    created_at: Optional[datetime] = None


class TranscriptCorrectionRequest(APIModel):
    expected_revision: int = Field(ge=1)
    corrected_text: str
    edits: list[dict[str, Any]] = Field(default_factory=list)


class TranscriptRevisionResponse(APIModel):
    transcript_id: Optional[str] = None
    run_id: str
    revision: int = Field(ge=1)
    status: str = "CURRENT"
    invalidated_revision: Optional[int] = None
    raw_text: Optional[str] = None
    corrected_text: Optional[str] = None
    text: Optional[str] = None
    created_at: Optional[datetime] = None


class CreateEvidenceRequest(APIModel):
    evidence_type: str
    criterion_id: UUID
    rule_id: Optional[str] = None
    start_ms: Optional[int] = Field(default=None, ge=0)
    end_ms: Optional[int] = Field(default=None, ge=0)
    text_span: Optional[str] = None
    note: Optional[str] = None
    source_revision: int = Field(default=1, ge=1)
    word_ids: list[str] = Field(default_factory=list)
    coverage_scope: Optional[str] = None

    @model_validator(mode="after")
    def validate_interval(self):
        if self.start_ms is not None and self.end_ms is not None and self.end_ms <= self.start_ms:
            raise ValueError("INVALID_EVIDENCE_INTERVAL: end_ms must be greater than start_ms")
        return self


class EvidenceResponse(APIModel):
    evidence_id: str
    run_id: str
    evidence_type: str
    criterion_id: Optional[str] = None
    rule_id: Optional[str] = None
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None
    text_span: Optional[str] = None
    note: Optional[str] = None
    source_revision: int = Field(ge=1)
    word_ids: list[str] = Field(default_factory=list)
    coverage_scope: Optional[str] = None
    created_at: datetime


class EvidenceListResponse(APIModel):
    items: list[EvidenceResponse] = Field(default_factory=list)
    total: int = Field(ge=0)


class SubmitReviewRequest(APIModel):
    expected_revision: int = Field(ge=0)
    action: ReviewAction
    reason: Optional[str] = None
    final_value: Optional[float] = None

    @model_validator(mode="after")
    def validate_review_requirements(self):
        if self.action in (ReviewAction.REJECT, ReviewAction.OVERRIDE) and not (self.reason or "").strip():
            raise ValueError("REVIEW_REASON_REQUIRED: A non-blank reason is required for REJECT and OVERRIDE")
        if self.action == ReviewAction.OVERRIDE and self.final_value is None:
            raise ValueError("OVERRIDE_VALUE_REQUIRED: final_value is required for OVERRIDE")
        return self


class ReviewDecisionResponse(APIModel):
    decision_id: str
    proposal_id: str
    review_id: Optional[str] = None
    submission_id: Optional[str] = None
    action: ReviewAction
    revision: int = Field(ge=0)
    reason: Optional[str] = None
    final_value: Optional[float] = None
    reviewer_user_id: str
    created_at: datetime


class CreateFeedbackAnnotationRequest(APIModel):
    expected_revision: int = Field(ge=0)
    verification_status: FeedbackVerificationStatus
    stage: Optional[FeedbackStage] = None
    error_type: Optional[FeedbackErrorType] = None
    reason_code: Optional[str] = None
    reviewer_comment: Optional[str] = None

    @field_validator("verification_status")
    @classmethod
    def reject_raw_status(cls, value):
        if value == FeedbackVerificationStatus.RAW:
            raise ValueError("RAW feedback annotations cannot be submitted")
        return value


class FeedbackAnnotationResponse(APIModel):
    feedback_event_id: str
    revision: int = Field(ge=0)
    verification_status: FeedbackVerificationStatus
    stage: Optional[FeedbackStage] = None
    error_type: Optional[FeedbackErrorType] = None
    reason_code: Optional[str] = None
    reviewer_comment: Optional[str] = None
    created_at: datetime


class PublishReportRequest(APIModel):
    expected_revision: int = Field(ge=1)
    run_id: str
    rubric_revision_id: str


class ReportResponse(APIModel):
    report_id: str
    submission_id: str
    run_id: str
    rubric_revision_id: Optional[str] = None
    version: int = Field(ge=1)
    revision: Optional[int] = Field(default=None, ge=1)
    is_latest: bool = True
    content_sha256: Optional[str] = None
    published_at: datetime
    report_url: Optional[str] = None


class ReportListResponse(APIModel):
    items: list[ReportResponse] = Field(default_factory=list)
    total: int = Field(ge=0)


class AssignReviewerRequest(APIModel):
    reviewer_user_id: str


class ReopenSubmissionResponse(APIModel):
    submission_id: str
    status: SubmissionStatus
    reopened_at: datetime
