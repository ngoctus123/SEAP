"""Run the SEAP FastAPI application with explicit development safeguards."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for entry in (str(ROOT), str(SRC)):
    if entry not in sys.path:
        sys.path.insert(0, entry)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the SEAP development API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--admin-dsn", default=os.getenv("SEAP_TEST_ADMIN_URL") or os.getenv("DATABASE_URL"))
    parser.add_argument("--app-dsn", default=os.getenv("SEAP_TEST_APP_URL") or os.getenv("SEAP_DATABASE_URL"))
    parser.add_argument("--schema", default=None)
    parser.add_argument("--storage-root", type=Path, default=Path("data/seap_store"))
    parser.add_argument("--inline-pipeline", action="store_true")
    parser.add_argument("--asr-mode", choices=("live", "dev-fixture"), default="live")
    parser.add_argument("--seed-dev", action="store_true")
    parser.add_argument("--seed-sample", action="store_true")
    return parser


def main() -> int:
    args = _parser().parse_args()
    env = os.getenv("SEAP_ENV", os.getenv("APP_ENV", "development")).lower()
    if env == "production" and (args.asr_mode == "dev-fixture" or args.seed_dev):
        print("Refusing unsafe development options in SEAP_ENV=production", file=sys.stderr)
        return 2

    from seap.bootstrap.settings import SeapSettings
    from seap.bootstrap.container import ServiceContainer
    from seap.adapters.http.app import create_app

    settings_values = {
        "env": env,
        "storage_root": args.storage_root,
        "inline_pipeline_execution": args.inline_pipeline,
    }
    if args.app_dsn:
        settings_values["database_url"] = args.app_dsn
    if args.schema:
        settings_values["pg_search_path"] = args.schema
    settings = SeapSettings(**settings_values)
    app_dsn = args.app_dsn or settings.psycopg2_dsn

    asr_provider = None
    if args.asr_mode == "dev-fixture":
        from seap.bootstrap.dev_seed import DevFixtureASRProvider
        asr_provider = DevFixtureASRProvider()

    if args.seed_dev:
        if not args.admin_dsn or not app_dsn:
            print("--seed-dev requires --admin-dsn and --app-dsn", file=sys.stderr)
            return 2
        from seap.bootstrap.dev_seed import seed_dev_environment
        result = seed_dev_environment(
            admin_dsn=args.admin_dsn, app_dsn=app_dsn,
            search_path=args.schema, storage_root=args.storage_root,
            jwt_issuer=settings.jwt_issuer, seed_sample_submission=args.seed_sample,
        )
        print("SEAP development seed:", result)
    elif args.seed_sample:
        print("--seed-sample requires --seed-dev", file=sys.stderr)
        return 2

    import uvicorn
    container = ServiceContainer(settings=settings, mode="api", asr_provider=asr_provider)
    uvicorn.run(create_app(container=container), host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
