"""
Domain Entities and Value Objects for SEAP Platform.
Enforces validation and business invariants on creation.
"""

from dataclasses import dataclass
from typing import Optional
from datetime import datetime, timezone, timedelta
import re
import uuid

from seap.domain.enums import TimingSource
from seap.domain.exceptions import InvariantViolationError, StaleFencingTokenError

HEX64_REGEX = re.compile(r"^[0-9a-fA-F]{64}$")

MIN_LEASE_DURATION_SEC = 5
MAX_LEASE_DURATION_SEC = 600  # 10 minutes max per single lease extension
MAX_TOTAL_STAGE_DEADLINE_SEC = 1800  # 30 minutes total attempt timeout


@dataclass(frozen=True)
class WordSpan:
    """
    Immutable word-level timestamp alignment value object.
    Invariant: 0 <= start_ms < end_ms.
    """
    word_id: str
    transcript_revision: int
    start_ms: int
    end_ms: int
    text: str
    timing_source: TimingSource
    confidence: Optional[float] = None

    def __post_init__(self):
        if not self.text or not self.text.strip():
            raise InvariantViolationError("WordSpan.text", "Word text cannot be empty or whitespace only")
        if self.start_ms < 0:
            raise InvariantViolationError("WordSpan.start_ms", f"start_ms cannot be negative (got {self.start_ms})")
        if self.start_ms >= self.end_ms:
            raise InvariantViolationError(
                "WordSpan.timing",
                f"start_ms ({self.start_ms}) must be strictly less than end_ms ({self.end_ms})"
            )
        if self.confidence is not None:
            if not (0.0 <= self.confidence <= 1.0):
                raise InvariantViolationError(
                    "WordSpan.confidence",
                    f"confidence must be between 0.0 and 1.0 (got {self.confidence})"
                )

    def validate_bounds(self, asset_duration_ms: int) -> None:
        """Validate word boundaries against enclosing audio asset duration."""
        if self.end_ms > asset_duration_ms:
            raise InvariantViolationError(
                "WordSpan.bounds",
                f"end_ms ({self.end_ms} ms) exceeds audio asset duration ({asset_duration_ms} ms)"
            )


@dataclass(frozen=True)
class AudioMetadata:
    """
    Verified audio file properties and content hash.
    """
    sha256: str
    byte_size: int
    duration_ms: int
    sample_rate: int = 16000
    channels: int = 1

    def __post_init__(self):
        if not HEX64_REGEX.match(self.sha256):
            raise InvariantViolationError(
                "AudioMetadata.sha256",
                f"sha256 must be a 64-character hexadecimal string (got length {len(self.sha256)})"
            )
        if self.byte_size <= 0:
            raise InvariantViolationError("AudioMetadata.byte_size", f"byte_size must be positive (got {self.byte_size})")
        if self.duration_ms <= 0:
            raise InvariantViolationError("AudioMetadata.duration_ms", f"duration_ms must be positive (got {self.duration_ms})")
        if self.sample_rate <= 0:
            raise InvariantViolationError("AudioMetadata.sample_rate", f"sample_rate must be positive (got {self.sample_rate})")
        if self.channels <= 0:
            raise InvariantViolationError("AudioMetadata.channels", f"channels must be positive (got {self.channels})")


def ensure_utc_datetime(dt: Optional[datetime], field_name: str, allow_none: bool = False) -> datetime:
    """
    Validate that datetime is timezone-aware and normalize to UTC.
    Rejects naive datetimes with InvariantViolationError.
    If dt is None and allow_none is True, returns current UTC time.
    """
    if dt is None:
        if allow_none:
            return datetime.now(timezone.utc)
        raise InvariantViolationError(field_name, f"{field_name} cannot be None")
    if not isinstance(dt, datetime):
        raise InvariantViolationError(field_name, f"Expected datetime instance, got {type(dt).__name__}")
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise InvariantViolationError(field_name, f"{field_name} must be timezone-aware (UTC)")
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class StageClaim:
    """
    Worker lease claim with monotonic fencing token to prevent split-brain completion.
    Boundary lease rules:
      - fencing_token > 0
      - lease_until must be timezone-aware (UTC) and strictly after claimed_at
      - MIN_LEASE_DURATION_SEC <= individual lease duration <= MAX_LEASE_DURATION_SEC
      - Overall attempt duration <= MAX_TOTAL_STAGE_DEADLINE_SEC (1800s)
      - Renewal cannot shorten lease or be executed at/after expiration
    """
    stage_id: str
    tenant_id: str
    worker_id: str
    fencing_token: int
    lease_until: datetime
    claimed_at: Optional[datetime] = None
    attempt_started_at: Optional[datetime] = None

    def __post_init__(self):
        if self.fencing_token <= 0:
            raise InvariantViolationError(
                "StageClaim.fencing_token",
                f"fencing_token must be positive integer (got {self.fencing_token})"
            )
        if not self.worker_id or not self.worker_id.strip():
            raise InvariantViolationError("StageClaim.worker_id", "worker_id cannot be empty")
        
        # Validate and normalize timezone-aware datetimes to UTC
        norm_lease_until = ensure_utc_datetime(self.lease_until, "StageClaim.lease_until", allow_none=False)
        object.__setattr__(self, "lease_until", norm_lease_until)

        # claimed_at defaults to current UTC time if not passed
        norm_claimed_at = ensure_utc_datetime(self.claimed_at, "StageClaim.claimed_at", allow_none=True)
        object.__setattr__(self, "claimed_at", norm_claimed_at)

        # attempt_started_at defaults to claimed_at if not passed
        norm_attempt_started = ensure_utc_datetime(
            self.attempt_started_at or norm_claimed_at,
            "StageClaim.attempt_started_at",
            allow_none=False
        )
        object.__setattr__(self, "attempt_started_at", norm_attempt_started)

        if norm_claimed_at < norm_attempt_started:
            raise InvariantViolationError(
                "StageClaim.claimed_at",
                f"claimed_at ({norm_claimed_at}) cannot be earlier than attempt_started_at ({norm_attempt_started})"
            )

        if norm_lease_until <= norm_claimed_at:
            raise InvariantViolationError(
                "StageClaim.lease_boundary",
                f"lease_until ({norm_lease_until}) must be strictly after claimed_at ({norm_claimed_at})"
            )
        
        duration_sec = (norm_lease_until - norm_claimed_at).total_seconds()
        if duration_sec < MIN_LEASE_DURATION_SEC:
            raise InvariantViolationError(
                "StageClaim.lease_boundary",
                f"Lease duration ({duration_sec}s) is below minimum allowed ({MIN_LEASE_DURATION_SEC}s)"
            )
        if duration_sec > MAX_LEASE_DURATION_SEC:
            raise InvariantViolationError(
                "StageClaim.lease_boundary",
                f"Lease duration ({duration_sec}s) exceeds maximum allowed ({MAX_LEASE_DURATION_SEC}s)"
            )

        total_attempt_sec = (norm_lease_until - norm_attempt_started).total_seconds()
        if total_attempt_sec > MAX_TOTAL_STAGE_DEADLINE_SEC:
            raise InvariantViolationError(
                "StageClaim.max_deadline",
                f"Total attempt duration ({total_attempt_sec}s) exceeds maximum allowed ({MAX_TOTAL_STAGE_DEADLINE_SEC}s)"
            )

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        current_time = ensure_utc_datetime(now, "now", allow_none=True)
        return current_time >= self.lease_until

    def renew(
        self,
        extension_sec: int,
        now: Optional[datetime] = None,
        max_deadline: Optional[datetime] = None
    ) -> "StageClaim":
        """
        Renew lease by extending lease_until from now.
        - Must be called strictly before expiration (now < lease_until).
        - extension_sec must be between MIN_LEASE_DURATION_SEC and MAX_LEASE_DURATION_SEC.
        - Renewal cannot shorten the active lease (new_lease_until > self.lease_until).
        - Total attempt deadline cannot exceed MAX_TOTAL_STAGE_DEADLINE_SEC (1800s).
        """
        current_time = ensure_utc_datetime(now, "now", allow_none=True)
        if self.is_expired(current_time):
            raise InvariantViolationError(
                "StageClaim.renew",
                "Cannot renew an expired lease; stage lease already lost to watchdog"
            )
        if extension_sec < MIN_LEASE_DURATION_SEC or extension_sec > MAX_LEASE_DURATION_SEC:
            raise InvariantViolationError(
                "StageClaim.renew_boundary",
                f"Extension duration ({extension_sec}s) must be between {MIN_LEASE_DURATION_SEC}s and {MAX_LEASE_DURATION_SEC}s"
            )
        new_lease_until = current_time + timedelta(seconds=extension_sec)
        
        # Renewal must not shorten or fail to extend the active lease
        if new_lease_until <= self.lease_until:
            raise InvariantViolationError(
                "StageClaim.renew_shorten",
                f"Renewal would not extend lease (new_lease_until: {new_lease_until} <= current: {self.lease_until})"
            )

        effective_max_deadline = self.attempt_started_at + timedelta(seconds=MAX_TOTAL_STAGE_DEADLINE_SEC)
        if max_deadline is not None:
            norm_max_deadline = ensure_utc_datetime(max_deadline, "max_deadline", allow_none=False)
            effective_max_deadline = min(effective_max_deadline, norm_max_deadline)

        if new_lease_until > effective_max_deadline:
            raise InvariantViolationError(
                "StageClaim.max_deadline",
                f"Renewed lease ({new_lease_until}) would exceed stage max deadline ({effective_max_deadline})"
            )

        return StageClaim(
            stage_id=self.stage_id,
            tenant_id=self.tenant_id,
            worker_id=self.worker_id,
            fencing_token=self.fencing_token,
            lease_until=new_lease_until,
            claimed_at=current_time,
            attempt_started_at=self.attempt_started_at
        )

    def validate_can_complete(self, fencing_token: int, now: Optional[datetime] = None) -> None:
        """Verify that stage execution can be committed with this claim."""
        if fencing_token != self.fencing_token:
            raise StaleFencingTokenError(self.fencing_token, fencing_token)
        current_time = ensure_utc_datetime(now, "now", allow_none=True)
        if self.is_expired(current_time):
            raise InvariantViolationError(
                "StageClaim.complete",
                f"Stage claim lease expired at {self.lease_until.isoformat()} (current: {current_time.isoformat()}); completion rejected"
            )


@dataclass(frozen=True)
class EventEnvelope:
    """
    Standard message envelope for domain events (Outbox/Inbox).
    Invariant: Envelope must NOT contain signed URLs, secrets, or raw audio bytes.
    """
    event_id: str
    event_type: str
    schema_version: str
    tenant_id: str
    run_id: str
    trace_id: str
    occurred_at: datetime
    input_artifact_id: Optional[str] = None

    def __post_init__(self):
        # Validate UUIDs
        for field_name, val in [
            ("event_id", self.event_id),
            ("tenant_id", self.tenant_id),
            ("run_id", self.run_id)
        ]:
            try:
                uuid.UUID(str(val))
            except ValueError:
                raise InvariantViolationError(
                    f"EventEnvelope.{field_name}",
                    f"Must be a valid UUID string (got '{val}')"
                )
        if not self.event_type:
            raise InvariantViolationError("EventEnvelope.event_type", "event_type cannot be empty")
        if not self.schema_version:
            raise InvariantViolationError("EventEnvelope.schema_version", "schema_version cannot be empty")
