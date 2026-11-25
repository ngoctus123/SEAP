"""Celery application factory for SEAP messaging workers.

Importing this module configures Celery only; it does not open broker or
database connections.
"""
from __future__ import annotations

import os
from typing import Optional

from celery import Celery

from seap.bootstrap.settings import SeapSettings, get_settings


def create_celery_app(settings: Optional[SeapSettings] = None) -> Celery:
    """Create the SEAP Celery application without contacting external services."""
    config = settings if settings is not None else get_settings()
    broker_url = os.getenv("CELERY_BROKER_URL") or config.rabbitmq_url
    result_backend = os.getenv("CELERY_RESULT_BACKEND") or config.redis_url

    celery = Celery(
        "seap",
        broker=broker_url,
        backend=result_backend,
        include=["seap.adapters.messaging.tasks"],
    )
    celery.conf.update(
        task_default_queue="seap_pipeline",
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        enable_utc=True,
        include=["seap.adapters.messaging.tasks"],
    )
    return celery


celery_app = create_celery_app()
app = celery_app
