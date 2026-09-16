from logging.config import fileConfig
import os
import sys

from sqlalchemy import engine_from_config
from sqlalchemy import pool

from alembic import context

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = None


def get_url():
    return os.getenv(
        "DATABASE_URL",
        config.get_main_option("sqlalchemy.url", "postgresql+psycopg2://seap_admin:seap_secure_dev_password_only@localhost:5432/seap")
    )


def run_migrations_offline() -> None:
    url = get_url()
    context_kwargs = {
        "url": url,
        "target_metadata": target_metadata,
        "literal_binds": True,
        "dialect_opts": {"paramstyle": "named"},
    }
    schema_name = os.getenv("ALEMBIC_VERSION_TABLE_SCHEMA")
    if schema_name:
        context_kwargs["version_table_schema"] = schema_name
    context.configure(**context_kwargs)

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section)
    configuration["sqlalchemy.url"] = get_url()

    schema_name = os.getenv("ALEMBIC_VERSION_TABLE_SCHEMA")
    connect_args = {}
    if schema_name:
        # Pass search_path via DBAPI connection options so connection starts cleanly without premature SQL
        connect_args["options"] = f"-c search_path={schema_name},public"

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    with connectable.connect() as connection:
        context_kwargs = {
            "connection": connection,
            "target_metadata": target_metadata,
        }
        if schema_name:
            context_kwargs["version_table_schema"] = schema_name

        # Explicit transaction boundary guard:
        # Ensure connection does not have an open uncommitted transaction before Alembic starts
        if connection.in_transaction():
            connection.commit()

        context.configure(**context_kwargs)

        with context.begin_transaction():
            context.run_migrations()

        # Explicit transaction management:
        # If Alembic or SQLAlchemy left an active transaction open, commit it explicitly
        # before the connection is closed to prevent silent rollback
        if connection.in_transaction():
            connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
