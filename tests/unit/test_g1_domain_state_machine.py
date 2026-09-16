"""
Unit Tests for SEAP Domain State Machine and Invariants (Gate 1 - G1.2)
Zero external dependencies; tests pure Python domain logic.
"""

import unittest
from datetime import datetime, timezone, timedelta

import sys
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE_DIR, "src"))

from seap.domain.enums import SubmissionStatus, StageStatus, TimingSource, StageName
from seap.domain.exceptions import (
    InvalidStateTransitionError,
    InvariantViolationError,
    StaleFencingTokenError,
)
from seap.domain.state_machine import (
    SubmissionStateMachine,
    StageExecutionStateMachine,
    can_transition_submission,
    can_transition_stage,
)
from seap.domain.entities import (
    WordSpan,
    AudioMetadata,
    StageClaim,
    EventEnvelope,
)


class TestSubmissionStateMachine(unittest.TestCase):
    """Test positive and negative transitions for Submission lifecycle."""

    def test_initial_state_defaults_to_uploading(self):
        sm = SubmissionStateMachine()
        self.assertEqual(sm.current_status, SubmissionStatus.UPLOADING)
        self.assertEqual(len(sm.history), 0)

    def test_happy_path_lifecycle(self):
        """UPLOADING -> VERIFYING -> VERIFIED -> PROCESSING -> READY_FOR_REVIEW -> IN_REVIEW -> FINALIZED -> ARCHIVED -> PURGE_PENDING -> PURGING -> PURGED"""
        sm = SubmissionStateMachine()

        sm.transition_to(SubmissionStatus.VERIFYING, actor="uploader", reason="Upload complete requested")
        self.assertEqual(sm.current_status, SubmissionStatus.VERIFYING)

        sm.transition_to(SubmissionStatus.VERIFIED, actor="verifier", reason="Checksum & parts verified")
        self.assertEqual(sm.current_status, SubmissionStatus.VERIFIED)

        sm.transition_to(SubmissionStatus.PROCESSING, actor="dispatcher", reason="Job queued to Celery")
        self.assertEqual(sm.current_status, SubmissionStatus.PROCESSING)

        sm.transition_to(SubmissionStatus.READY_FOR_REVIEW, actor="asr_worker", reason="ASR & acoustic completed")
        self.assertEqual(sm.current_status, SubmissionStatus.READY_FOR_REVIEW)

        sm.transition_to(SubmissionStatus.IN_REVIEW, actor="instructor_1", reason="Instructor opened review")
        self.assertEqual(sm.current_status, SubmissionStatus.IN_REVIEW)

        sm.transition_to(SubmissionStatus.FINALIZED, actor="instructor_1", reason="Review finalized with 2 criteria")
        self.assertEqual(sm.current_status, SubmissionStatus.FINALIZED)

        sm.transition_to(SubmissionStatus.ARCHIVED, actor="retention_service", reason="Semester closed")
        self.assertEqual(sm.current_status, SubmissionStatus.ARCHIVED)

        sm.transition_to(SubmissionStatus.PURGE_PENDING, actor="retention_cron", reason="Retention policy expired")
        self.assertEqual(sm.current_status, SubmissionStatus.PURGE_PENDING)

        sm.transition_to(SubmissionStatus.PURGING, actor="purge_coordinator", reason="Purge authorization granted")
        self.assertEqual(sm.current_status, SubmissionStatus.PURGING)

        sm.transition_to(SubmissionStatus.PURGED, actor="purge_coordinator", reason="All artifacts purged")
        self.assertEqual(sm.current_status, SubmissionStatus.PURGED)

        self.assertEqual(len(sm.history), 10)

    def test_upload_invalid_and_retry(self):
        """VERIFYING -> UPLOAD_INVALID -> UPLOADING"""
        sm = SubmissionStateMachine(SubmissionStatus.VERIFYING)
        sm.transition_to(SubmissionStatus.UPLOAD_INVALID, reason="Corrupted header")
        self.assertEqual(sm.current_status, SubmissionStatus.UPLOAD_INVALID)

        sm.transition_to(SubmissionStatus.UPLOADING, reason="User initiates retry")
        self.assertEqual(sm.current_status, SubmissionStatus.UPLOADING)

    def test_manual_alignment_branch(self):
        """PROCESSING -> NEEDS_MANUAL_ALIGNMENT -> READY_FOR_REVIEW"""
        sm = SubmissionStateMachine(SubmissionStatus.PROCESSING)
        sm.transition_to(SubmissionStatus.NEEDS_MANUAL_ALIGNMENT, reason="Whisper confidence below threshold")
        self.assertEqual(sm.current_status, SubmissionStatus.NEEDS_MANUAL_ALIGNMENT)

        sm.transition_to(SubmissionStatus.READY_FOR_REVIEW, reason="Manual word boundaries verified")
        self.assertEqual(sm.current_status, SubmissionStatus.READY_FOR_REVIEW)

    def test_pipeline_failure_and_retry(self):
        """PROCESSING -> FAILED -> PROCESSING"""
        sm = SubmissionStateMachine(SubmissionStatus.PROCESSING)
        sm.transition_to(SubmissionStatus.FAILED, reason="Groq 500 error after retries exhausted")
        self.assertEqual(sm.current_status, SubmissionStatus.FAILED)

        sm.transition_to(SubmissionStatus.PROCESSING, reason="Admin replays pipeline run")
        self.assertEqual(sm.current_status, SubmissionStatus.PROCESSING)

    def test_correction_reopens_review(self):
        """FINALIZED -> IN_REVIEW"""
        sm = SubmissionStateMachine(SubmissionStatus.FINALIZED)
        sm.transition_to(SubmissionStatus.IN_REVIEW, actor="senior_instructor", reason="Correction revision requested")
        self.assertEqual(sm.current_status, SubmissionStatus.IN_REVIEW)

    def test_legal_hold_transitions(self):
        """ARCHIVED -> HOLD_ACTIVE -> ARCHIVED"""
        sm = SubmissionStateMachine(SubmissionStatus.ARCHIVED)
        sm.transition_to(SubmissionStatus.HOLD_ACTIVE, reason="Dispute investigation initiated")
        self.assertEqual(sm.current_status, SubmissionStatus.HOLD_ACTIVE)

        sm.transition_to(SubmissionStatus.ARCHIVED, reason="Dispute resolved, hold released")
        self.assertEqual(sm.current_status, SubmissionStatus.ARCHIVED)

    def test_legal_hold_from_purge_pending(self):
        """PURGE_PENDING -> HOLD_ACTIVE -> PURGE_PENDING"""
        sm = SubmissionStateMachine(SubmissionStatus.PURGE_PENDING)
        sm.transition_to(SubmissionStatus.HOLD_ACTIVE, reason="Emergency hold before purge execution")
        self.assertEqual(sm.current_status, SubmissionStatus.HOLD_ACTIVE)

        sm.transition_to(SubmissionStatus.PURGE_PENDING, reason="Hold released")
        self.assertEqual(sm.current_status, SubmissionStatus.PURGE_PENDING)

    # Negative Transition Tests (Prohibited Transitions)
    def test_negative_transition_uploading_to_finalized(self):
        sm = SubmissionStateMachine(SubmissionStatus.UPLOADING)
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(SubmissionStatus.FINALIZED)

    def test_negative_transition_uploading_to_processing(self):
        sm = SubmissionStateMachine(SubmissionStatus.UPLOADING)
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(SubmissionStatus.PROCESSING)

    def test_negative_transition_processing_to_finalized(self):
        sm = SubmissionStateMachine(SubmissionStatus.PROCESSING)
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(SubmissionStatus.FINALIZED)

    def test_negative_transition_purged_cannot_resurrect(self):
        sm = SubmissionStateMachine(SubmissionStatus.PURGED)
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(SubmissionStatus.UPLOADING)
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(SubmissionStatus.HOLD_ACTIVE)
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(SubmissionStatus.FINALIZED)

    def test_negative_transition_verifying_to_in_review(self):
        sm = SubmissionStateMachine(SubmissionStatus.VERIFYING)
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(SubmissionStatus.IN_REVIEW)

    def test_purging_failure_returns_to_purge_pending_never_failed(self):
        """PURGING -> PURGE_PENDING is allowed; PURGING -> FAILED or PROCESSING is strictly prohibited."""
        sm = SubmissionStateMachine(SubmissionStatus.PURGING)

        # Prohibited: PURGING -> FAILED (would create PURGING -> FAILED -> PROCESSING loophole)
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(SubmissionStatus.FAILED)

        # Prohibited: PURGING -> PROCESSING
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(SubmissionStatus.PROCESSING)

        # Allowed: PURGING -> PURGE_PENDING (partial failure rolls back to pending purge under lifecycle lock)
        sm.transition_to(SubmissionStatus.PURGE_PENDING, reason="S3 partial delete error; retention retry scheduled")
        self.assertEqual(sm.current_status, SubmissionStatus.PURGE_PENDING)


class TestStageExecutionStateMachine(unittest.TestCase):
    """Test stage lifecycle: PENDING -> RUNNING -> SUCCEEDED / DEAD_LETTERED."""

    def test_happy_stage_execution(self):
        sm = StageExecutionStateMachine()
        self.assertEqual(sm.current_status, StageStatus.PENDING)

        sm.transition_to(StageStatus.RUNNING, actor="worker-1", reason="Claimed lease")
        self.assertEqual(sm.current_status, StageStatus.RUNNING)

        now = datetime.now(timezone.utc)
        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="worker-1",
            fencing_token=1,
            lease_until=now + timedelta(seconds=60),
            claimed_at=now
        )
        sm.transition_to(
            StageStatus.SUCCEEDED,
            actor="worker-1",
            reason="Output artifact committed",
            claim=claim,
            fencing_token=1,
            now=now
        )
        self.assertEqual(sm.current_status, StageStatus.SUCCEEDED)

    def test_stage_execution_completion_missing_claim_fails_closed(self):
        sm = StageExecutionStateMachine(StageStatus.RUNNING)
        with self.assertRaises(InvariantViolationError):
            sm.transition_to(StageStatus.SUCCEEDED)

    def test_stage_execution_completion_missing_fencing_token_fails_closed(self):
        sm = StageExecutionStateMachine(StageStatus.RUNNING)
        now = datetime.now(timezone.utc)
        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=1,
            lease_until=now + timedelta(seconds=60),
            claimed_at=now
        )
        with self.assertRaises(InvariantViolationError):
            sm.transition_to(StageStatus.SUCCEEDED, claim=claim, fencing_token=None)

    def test_retry_wait_loop(self):
        sm = StageExecutionStateMachine()
        sm.transition_to(StageStatus.RUNNING)
        sm.transition_to(StageStatus.RETRY_WAIT, reason="Rate limit 429 backoff")
        self.assertEqual(sm.current_status, StageStatus.RETRY_WAIT)

        sm.transition_to(StageStatus.RUNNING, reason="Backoff timer expired")
        self.assertEqual(sm.current_status, StageStatus.RUNNING)

        sm.transition_to(StageStatus.DEAD_LETTERED, reason="Retry budget exhausted")
        self.assertEqual(sm.current_status, StageStatus.DEAD_LETTERED)

    def test_operator_replay_from_dead_lettered(self):
        sm = StageExecutionStateMachine(StageStatus.DEAD_LETTERED)
        sm.transition_to(StageStatus.PENDING, actor="operator", reason="Replay authorized with new model version")
        self.assertEqual(sm.current_status, StageStatus.PENDING)

    def test_negative_stage_transition_pending_to_succeeded(self):
        sm = StageExecutionStateMachine(StageStatus.PENDING)
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(StageStatus.SUCCEEDED)

    def test_negative_stage_transition_succeeded_is_terminal(self):
        sm = StageExecutionStateMachine(StageStatus.SUCCEEDED)
        with self.assertRaises(InvalidStateTransitionError):
            sm.transition_to(StageStatus.RUNNING)

    def test_stage_execution_completion_with_claim_validation(self):
        sm = StageExecutionStateMachine(StageStatus.RUNNING)
        now = datetime.now(timezone.utc)
        valid_claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=10,
            lease_until=now + timedelta(seconds=60),
            claimed_at=now
        )
        # Matching token and unexpired lease -> SUCCEEDED
        sm.transition_to(StageStatus.SUCCEEDED, claim=valid_claim, fencing_token=10, now=now)
        self.assertEqual(sm.current_status, StageStatus.SUCCEEDED)

    def test_stage_execution_completion_stale_token_rejected(self):
        sm = StageExecutionStateMachine(StageStatus.RUNNING)
        now = datetime.now(timezone.utc)
        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=10,
            lease_until=now + timedelta(seconds=60),
            claimed_at=now
        )
        # Stale token must be rejected with StaleFencingTokenError
        with self.assertRaises(StaleFencingTokenError):
            sm.transition_to(StageStatus.SUCCEEDED, claim=claim, fencing_token=9, now=now)

    def test_stage_execution_completion_expired_lease_rejected(self):
        sm = StageExecutionStateMachine(StageStatus.RUNNING)
        now = datetime.now(timezone.utc)
        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=10,
            lease_until=now + timedelta(seconds=30),
            claimed_at=now
        )
        # Calling completion AFTER lease has expired must raise InvariantViolationError
        completion_time = now + timedelta(seconds=45)
        with self.assertRaises(InvariantViolationError):
            sm.transition_to(StageStatus.SUCCEEDED, claim=claim, fencing_token=10, now=completion_time)


class TestDomainEntitiesAndInvariants(unittest.TestCase):
    """Test Domain Invariants enforcement on creation."""

    def test_valid_word_span(self):
        span = WordSpan(
            word_id="w-001",
            transcript_revision=1,
            start_ms=100,
            end_ms=450,
            text="Xin",
            timing_source=TimingSource.ASR_NATIVE,
            confidence=0.98
        )
        self.assertEqual(span.text, "Xin")
        # Bounds check against 15000 ms audio
        span.validate_bounds(asset_duration_ms=15000)

    def test_invalid_word_span_empty_text(self):
        with self.assertRaises(InvariantViolationError):
            WordSpan(
                word_id="w-001",
                transcript_revision=1,
                start_ms=100,
                end_ms=450,
                text="   ",
                timing_source=TimingSource.ASR_NATIVE
            )

    def test_invalid_word_span_inverted_timing(self):
        with self.assertRaises(InvariantViolationError):
            WordSpan(
                word_id="w-001",
                transcript_revision=1,
                start_ms=500,
                end_ms=500,  # start must be strictly less than end
                text="chào",
                timing_source=TimingSource.ASR_NATIVE
            )

    def test_invalid_word_span_negative_start(self):
        with self.assertRaises(InvariantViolationError):
            WordSpan(
                word_id="w-001",
                transcript_revision=1,
                start_ms=-10,
                end_ms=200,
                text="thầy",
                timing_source=TimingSource.ASR_NATIVE
            )

    def test_invalid_word_span_confidence_range(self):
        with self.assertRaises(InvariantViolationError):
            WordSpan(
                word_id="w-001",
                transcript_revision=1,
                start_ms=100,
                end_ms=200,
                text="cô",
                timing_source=TimingSource.ASR_NATIVE,
                confidence=1.5  # Exceeds 1.0
            )

    def test_invalid_word_span_exceeds_audio_bounds(self):
        span = WordSpan(
            word_id="w-001",
            transcript_revision=1,
            start_ms=14000,
            end_ms=16000,
            text="hết",
            timing_source=TimingSource.ASR_NATIVE
        )
        with self.assertRaises(InvariantViolationError):
            span.validate_bounds(asset_duration_ms=15000)  # Audio is only 15000 ms

    def test_valid_audio_metadata(self):
        meta = AudioMetadata(
            sha256="3466942c81917085b75711f1e537bbf41f93e4834987faaccaec4b0413887c94",
            byte_size=505422,
            duration_ms=15790,
            sample_rate=16000,
            channels=1
        )
        self.assertEqual(meta.duration_ms, 15790)

    def test_invalid_audio_metadata_hash_length(self):
        with self.assertRaises(InvariantViolationError):
            AudioMetadata(
                sha256="short_hash",
                byte_size=100,
                duration_ms=1000
            )

    def test_invalid_audio_metadata_negative_size(self):
        with self.assertRaises(InvariantViolationError):
            AudioMetadata(
                sha256="3466942c81917085b75711f1e537bbf41f93e4834987faaccaec4b0413887c94",
                byte_size=-10,
                duration_ms=1000
            )

    def test_valid_stage_claim_and_expiry(self):
        now = datetime.now(timezone.utc)
        future = now + timedelta(seconds=60)
        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=42,
            lease_until=future,
            claimed_at=now
        )
        self.assertFalse(claim.is_expired())

        # Claim that was valid at claimed_at in the past, but has now expired
        past_claimed = now - timedelta(seconds=60)
        past_lease = now - timedelta(seconds=10)
        expired_claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=42,
            lease_until=past_lease,
            claimed_at=past_claimed
        )
        self.assertTrue(expired_claim.is_expired())

    def test_invalid_stage_claim_fencing_token(self):
        now = datetime.now(timezone.utc)
        with self.assertRaises(InvariantViolationError):
            StageClaim(
                stage_id="s-1",
                tenant_id="t-1",
                worker_id="w-1",
                fencing_token=0,  # Non-positive token prohibited
                lease_until=now + timedelta(seconds=60),
                claimed_at=now
            )

    def test_stage_claim_boundary_duration_limits(self):
        now = datetime.now(timezone.utc)
        # Less than 5 seconds rejected
        with self.assertRaises(InvariantViolationError):
            StageClaim(
                stage_id="s-1",
                tenant_id="t-1",
                worker_id="w-1",
                fencing_token=1,
                lease_until=now + timedelta(seconds=4),
                claimed_at=now
            )
        # Greater than 600 seconds rejected
        with self.assertRaises(InvariantViolationError):
            StageClaim(
                stage_id="s-1",
                tenant_id="t-1",
                worker_id="w-1",
                fencing_token=1,
                lease_until=now + timedelta(seconds=601),
                claimed_at=now
            )
        # Non-UTC timezone rejected
        naive_dt = datetime.now()
        with self.assertRaises(InvariantViolationError):
            StageClaim(
                stage_id="s-1",
                tenant_id="t-1",
                worker_id="w-1",
                fencing_token=1,
                lease_until=naive_dt
            )

    def test_stage_claim_renewal_rules(self):
        now = datetime.now(timezone.utc)
        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=1,
            lease_until=now + timedelta(seconds=30),
            claimed_at=now
        )
        # Valid renewal of 45 seconds (extends from now+30s to now+45s)
        renewed = claim.renew(extension_sec=45, now=now)
        self.assertFalse(renewed.is_expired(now))
        self.assertEqual(renewed.lease_until, now + timedelta(seconds=45))

        # Renewal on expired lease rejected
        future = now + timedelta(seconds=35)
        with self.assertRaises(InvariantViolationError):
            claim.renew(extension_sec=45, now=future)

        # Extension < 5s rejected
        with self.assertRaises(InvariantViolationError):
            claim.renew(extension_sec=4, now=now)

        # Extension > 600s rejected
        with self.assertRaises(InvariantViolationError):
            claim.renew(extension_sec=601, now=now)

        # Extension exceeding max deadline rejected
        max_deadline = now + timedelta(seconds=40)
        with self.assertRaises(InvariantViolationError):
            claim.renew(extension_sec=45, now=now, max_deadline=max_deadline)

    def test_stage_claim_exact_deadline_expiry(self):
        """Completion and renewal at exact deadline (now == lease_until) must be rejected."""
        now = datetime.now(timezone.utc)
        deadline = now + timedelta(seconds=60)
        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=1,
            lease_until=deadline,
            claimed_at=now
        )
        # Exactly at deadline, is_expired must be True (now >= lease_until)
        self.assertTrue(claim.is_expired(deadline))

        # Completion at exact deadline must raise InvariantViolationError
        with self.assertRaises(InvariantViolationError):
            claim.validate_can_complete(claim.fencing_token, now=deadline)

        # Renewal at exact deadline must raise InvariantViolationError
        with self.assertRaises(InvariantViolationError):
            claim.renew(extension_sec=30, now=deadline)

    def test_stage_claim_repro_renew_600s_initial_with_30s_at_590s(self):
        """
        Bug repro: Initial lease 600s, renew 30s at t=590s.
        Previously failed because claimed_at was retained and total (620s) > 600s.
        Now separated attempt_started_at allows renewal up to 1800s limit.
        """
        t0 = datetime(2026, 9, 8, 12, 0, 0, tzinfo=timezone.utc)
        t_lease = t0 + timedelta(seconds=600)
        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=1,
            lease_until=t_lease,
            claimed_at=t0,
            attempt_started_at=t0
        )
        t590 = t0 + timedelta(seconds=590)
        renewed = claim.renew(extension_sec=30, now=t590)

        self.assertEqual(renewed.lease_until, t0 + timedelta(seconds=620))
        self.assertEqual(renewed.claimed_at, t590)
        self.assertEqual(renewed.attempt_started_at, t0)
        self.assertFalse(renewed.is_expired(t590))

    def test_stage_claim_multiple_renewals_and_attempt_limit_1800s(self):
        """Attempt deadline is strictly enforced at 1800s total from attempt_started_at."""
        t0 = datetime(2026, 9, 8, 12, 0, 0, tzinfo=timezone.utc)
        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=1,
            lease_until=t0 + timedelta(seconds=500),
            claimed_at=t0,
            attempt_started_at=t0
        )
        # Step 1: renew at 400s by 500s -> lease_until = 900s
        c1 = claim.renew(extension_sec=500, now=t0 + timedelta(seconds=400))
        self.assertEqual(c1.lease_until, t0 + timedelta(seconds=900))

        # Step 2: renew at 800s by 500s -> lease_until = 1300s
        c2 = c1.renew(extension_sec=500, now=t0 + timedelta(seconds=800))
        self.assertEqual(c2.lease_until, t0 + timedelta(seconds=1300))

        # Step 3: renew at 1200s by 500s -> lease_until = 1700s
        c3 = c2.renew(extension_sec=500, now=t0 + timedelta(seconds=1200))
        self.assertEqual(c3.lease_until, t0 + timedelta(seconds=1700))

        # Step 4: renew at 1600s by 150s -> lease_until = 1750s (allowed <= 1800s)
        c4 = c3.renew(extension_sec=150, now=t0 + timedelta(seconds=1600))
        self.assertEqual(c4.lease_until, t0 + timedelta(seconds=1750))

        # Step 5: attempting to renew beyond 1800s (e.g. extension_sec=300 -> 1900s) must be rejected
        with self.assertRaises(InvariantViolationError):
            c4.renew(extension_sec=300, now=t0 + timedelta(seconds=1600))

    def test_stage_claim_renewal_cannot_shorten(self):
        """Renewal cannot shorten or fail to extend the current lease_until."""
        t0 = datetime(2026, 9, 8, 12, 0, 0, tzinfo=timezone.utc)
        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=1,
            lease_until=t0 + timedelta(seconds=60),
            claimed_at=t0
        )
        # At t=10s, extending by 10s would give t=20s <= 60s
        with self.assertRaises(InvariantViolationError):
            claim.renew(extension_sec=10, now=t0 + timedelta(seconds=10))

        # At t=10s, extending by 50s would give t=60s == current lease_until (not strictly greater)
        with self.assertRaises(InvariantViolationError):
            claim.renew(extension_sec=50, now=t0 + timedelta(seconds=10))

    def test_stage_claim_naive_datetime_rejection_all_operations(self):
        """Reject naive datetimes with InvariantViolationError across all inputs."""
        naive = datetime(2026, 9, 8, 12, 0, 0)
        aware = datetime(2026, 9, 8, 12, 0, 0, tzinfo=timezone.utc)

        # 1. Constructor lease_until naive
        with self.assertRaises(InvariantViolationError):
            StageClaim(stage_id="s-1", tenant_id="t-1", worker_id="w-1", fencing_token=1, lease_until=naive)

        # 2. Constructor claimed_at naive
        with self.assertRaises(InvariantViolationError):
            StageClaim(stage_id="s-1", tenant_id="t-1", worker_id="w-1", fencing_token=1, lease_until=aware + timedelta(seconds=30), claimed_at=naive)

        # 3. Constructor attempt_started_at naive
        with self.assertRaises(InvariantViolationError):
            StageClaim(stage_id="s-1", tenant_id="t-1", worker_id="w-1", fencing_token=1, lease_until=aware + timedelta(seconds=30), claimed_at=aware, attempt_started_at=naive)

        claim = StageClaim(
            stage_id="s-1",
            tenant_id="t-1",
            worker_id="w-1",
            fencing_token=1,
            lease_until=aware + timedelta(seconds=30),
            claimed_at=aware
        )

        # 4. is_expired with naive now
        with self.assertRaises(InvariantViolationError):
            claim.is_expired(now=naive)

        # 5. renew with naive now
        with self.assertRaises(InvariantViolationError):
            claim.renew(extension_sec=30, now=naive)

        # 6. renew with naive max_deadline
        with self.assertRaises(InvariantViolationError):
            claim.renew(extension_sec=30, now=aware, max_deadline=naive)

        # 7. validate_can_complete with naive now
        with self.assertRaises(InvariantViolationError):
            claim.validate_can_complete(fencing_token=1, now=naive)

    def test_valid_event_envelope(self):
        envelope = EventEnvelope(
            event_id="11111111-1111-1111-1111-111111111111",
            event_type="audio.verified",
            schema_version="1.0.0",
            tenant_id="22222222-2222-2222-2222-222222222222",
            run_id="33333333-3333-3333-3333-333333333333",
            trace_id="tr-9988",
            occurred_at=datetime.now(timezone.utc)
        )
        self.assertEqual(envelope.event_type, "audio.verified")

    def test_invalid_event_envelope_uuid(self):
        with self.assertRaises(InvariantViolationError):
            EventEnvelope(
                event_id="not-a-uuid",
                event_type="audio.verified",
                schema_version="1.0.0",
                tenant_id="22222222-2222-2222-2222-222222222222",
                run_id="33333333-3333-3333-3333-333333333333",
                trace_id="tr-9988",
                occurred_at=datetime.now(timezone.utc)
            )


if __name__ == "__main__":
    unittest.main()
