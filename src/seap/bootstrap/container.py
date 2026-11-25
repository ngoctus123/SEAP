"""Lazy application composition root for API and worker processes."""
from __future__ import annotations

from functools import cached_property
from typing import Any, Callable, Optional

from seap.bootstrap.settings import SeapSettings, get_settings


class ServiceContainer:
    """Application services and adapters, instantiated only when first accessed."""

    def __init__(
        self,
        settings: SeapSettings,
        mode: str,
        asr_provider: Optional[Any] = None,
    ) -> None:
        self.settings = settings
        self.mode = mode
        self._asr_provider = asr_provider

    @cached_property
    def db(self):
        from seap.adapters.persistence.db import SyncConnectionProvider

        return SyncConnectionProvider(
            dsn=self.settings.psycopg2_dsn,
            search_path=self.settings.pg_search_path,
        )

    @cached_property
    def storage(self):
        from seap.adapters.storage.local_s3_store import LocalS3Store

        return LocalS3Store(self.settings.storage_root)

    @cached_property
    def jwt_verifier(self):
        from seap.auth.jwt_verifier import JWTVerifier

        cfg = self.settings.build_issuer_config()
        return JWTVerifier({cfg.issuer: cfg})

    @cached_property
    def identity_resolver(self):
        from seap.auth.identity_resolver import IdentityResolver

        return IdentityResolver()

    @cached_property
    def auth_service(self):
        from seap.auth.authorization_service import SubmissionAuthorizationService

        return SubmissionAuthorizationService(identity_resolver=self.identity_resolver)

    @cached_property
    def review_use_case(self):
        from seap.application.use_cases.review_proposal import ReviewProposalUseCase

        return ReviewProposalUseCase(
            auth_service=self.auth_service,
            identity_resolver=self.identity_resolver,
        )

    @cached_property
    def feedback_use_case(self):
        from seap.application.use_cases.create_feedback_annotation import (
            CreateFeedbackAnnotationUseCase,
        )

        return CreateFeedbackAnnotationUseCase(
            auth_service=self.auth_service,
            identity_resolver=self.identity_resolver,
        )

    @cached_property
    def rubric_mapper(self):
        from seap.rubric_mapper import EvidenceRubricMapper

        return EvidenceRubricMapper()

    @cached_property
    def asr_provider_factory(self) -> Optional[Callable[[], Any]]:
        if self._asr_provider is None:
            return None
        if callable(self._asr_provider):
            return self._asr_provider
        return lambda: self._asr_provider

    @staticmethod
    def _classify_asr_provider(provider: Any) -> Optional[str]:
        explicit_mode = getattr(provider, "asr_mode", None)
        if explicit_mode in ("dev-fixture", "live", "unconfigured"):
            return explicit_mode
        if getattr(provider, "is_simulation", False):
            return "dev-fixture"
        cls_name = provider.__name__ if isinstance(provider, type) else type(provider).__name__
        if cls_name == "DevFixtureASRProvider":
            return "dev-fixture"
        return None

    def _fallback_asr_mode(self) -> str:
        api_key = getattr(self.settings, "groq_api_key", None)
        has_key = bool(api_key.strip() if isinstance(api_key, str) else api_key)
        return "live" if has_key else "unconfigured"

    @property
    def asr_mode(self) -> str:
        """Return safe, non-secret ASR mode metadata ('dev-fixture', 'live', or 'unconfigured')."""
        provider = self._asr_provider
        if provider is None:
            return self._fallback_asr_mode()

        direct_mode = self._classify_asr_provider(provider)
        if direct_mode is not None:
            return direct_mode

        if callable(provider) and not hasattr(provider, "transcribe"):
            try:
                resolved = provider()
            except Exception:
                return self._fallback_asr_mode()
            if resolved is None:
                return self._fallback_asr_mode()
            resolved_mode = self._classify_asr_provider(resolved)
            if resolved_mode is not None:
                return resolved_mode

        return "live"

    # Repositories and messaging integrations are deliberately deferred: their
    # modules may be introduced in later implementation tasks.
    @cached_property
    def submission_repo(self):
        from seap.adapters.persistence.repositories.submission_repo import SubmissionRepository

        return SubmissionRepository()

    @cached_property
    def pipeline_repo(self):
        from seap.adapters.persistence.repositories.pipeline_repo import PipelineRepository

        return PipelineRepository()

    @cached_property
    def rubric_repo(self):
        from seap.adapters.persistence.repositories.rubric_repo import RubricRepository

        return RubricRepository()

    @cached_property
    def evidence_repo(self):
        from seap.adapters.persistence.repositories.evidence_repo import EvidenceRepository

        return EvidenceRepository()

    @cached_property
    def review_repo(self):
        from seap.adapters.persistence.repositories.review_repo import ReviewRepository

        return ReviewRepository()

    @cached_property
    def report_repo(self):
        from seap.adapters.persistence.repositories.report_repo import ReportRepository

        return ReportRepository()

    @cached_property
    def outbox_repo(self):
        from seap.adapters.persistence.repositories.outbox_repo import OutboxRepository

        return OutboxRepository()

    @cached_property
    def inbox_repo(self):
        from seap.adapters.persistence.repositories.inbox_repo import InboxRepository

        return InboxRepository()

    @cached_property
    def outbox_dispatcher(self):
        from seap.adapters.messaging.outbox_dispatcher import OutboxDispatcher

        return OutboxDispatcher(db=self.db, outbox_repo=self.outbox_repo)

    @cached_property
    def pipeline_executor(self):
        from seap.adapters.messaging.pipeline_executor import PipelineExecutor

        return PipelineExecutor(
            settings=self.settings,
            db=self.db,
            storage=self.storage,
            submission_repo=self.submission_repo,
            pipeline_repo=self.pipeline_repo,
            rubric_repo=self.rubric_repo,
            evidence_repo=self.evidence_repo,
            outbox_repo=self.outbox_repo,
            rubric_mapper=self.rubric_mapper,
            asr_provider_factory=self.asr_provider_factory,
        )

    @cached_property
    def dlq_replay_service(self):
        from seap.adapters.messaging.dlq import DLQReplayService

        return DLQReplayService(
            db=self.db,
            auth_service=self.auth_service,
            identity_resolver=self.identity_resolver,
            pipeline_repo=self.pipeline_repo,
            outbox_repo=self.outbox_repo,
            review_repo=self.review_repo,
        )


def build_api_container(
    settings: Optional[SeapSettings] = None,
    asr_provider: Optional[Any] = None,
) -> ServiceContainer:
    """Build an API composition root without opening external connections."""
    return ServiceContainer(settings=settings or get_settings(), mode="api", asr_provider=asr_provider)


def build_worker_container(
    settings: Optional[SeapSettings] = None,
    asr_provider: Optional[Any] = None,
) -> ServiceContainer:
    """Build a worker composition root without opening external connections."""
    return ServiceContainer(settings=settings or get_settings(), mode="worker", asr_provider=asr_provider)
