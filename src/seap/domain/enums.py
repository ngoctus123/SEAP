"""
Domain Enums for SEAP Platform.
Defines all canonical states, stages, actions, and sources.
"""

from enum import Enum


class SubmissionStatus(str, Enum):
    """
    Lifecycle states of a student speech submission.
    State transitions are strictly validated by SubmissionStateMachine.
    """
    UPLOADING = "UPLOADING"
    VERIFYING = "VERIFYING"
    UPLOAD_INVALID = "UPLOAD_INVALID"
    VERIFIED = "VERIFIED"
    PROCESSING = "PROCESSING"
    FAILED = "FAILED"
    NEEDS_MANUAL_ALIGNMENT = "NEEDS_MANUAL_ALIGNMENT"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    IN_REVIEW = "IN_REVIEW"
    FINALIZED = "FINALIZED"
    ARCHIVED = "ARCHIVED"
    HOLD_ACTIVE = "HOLD_ACTIVE"
    PURGE_PENDING = "PURGE_PENDING"
    PURGING = "PURGING"
    PURGED = "PURGED"


class StageName(str, Enum):
    """
    Individual stage names in the speech assessment processing pipeline.
    """
    VERIFY = "VERIFY"
    NORMALIZE = "NORMALIZE"
    ASR = "ASR"
    ALIGN = "ALIGN"
    FEATURES = "FEATURES"
    SEMANTIC = "SEMANTIC"
    PROPOSALS = "PROPOSALS"
    REPORT = "REPORT"


class StageStatus(str, Enum):
    """
    Execution states of an individual pipeline stage.
    """
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    RETRY_WAIT = "RETRY_WAIT"
    SUCCEEDED = "SUCCEEDED"
    DEAD_LETTERED = "DEAD_LETTERED"


class ReviewAction(str, Enum):
    """
    Reviewer rubric decision actions.
    """
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    OVERRIDE = "OVERRIDE"


class TimingSource(str, Enum):
    """
    Provenance of word-level timestamp alignment.
    """
    ASR_NATIVE = "ASR_NATIVE"
    FORCED_ALIGNMENT = "FORCED_ALIGNMENT"
    MANUAL_ADJUSTED = "MANUAL_ADJUSTED"
