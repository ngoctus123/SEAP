"""FastAPI application composition root; importing this module opens no DB connections."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from seap.adapters.http.error_handlers import (
    TraceContextMiddleware,
    register_exception_handlers,
)
from seap.adapters.http.routers import (
    auth,
    evidence,
    feedback,
    health,
    pipeline,
    reports,
    reviews,
    submissions,
)
from seap.bootstrap.container import ServiceContainer, build_api_container
from seap.bootstrap.settings import SeapSettings

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _serve_ui_page(filename: str) -> FileResponse:
    target = STATIC_DIR / filename
    if not target.is_file():
        raise HTTPException(status_code=404, detail="UI page not found")
    return FileResponse(
        target,
        media_type="text/html; charset=utf-8",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def create_app(
    container: ServiceContainer | None = None,
    settings: SeapSettings | None = None,
) -> FastAPI:
    service_container = container or build_api_container(settings=settings)
    app = FastAPI(title="SEAP API")
    app.state.container = service_container
    app.add_middleware(TraceContextMiddleware)
    register_exception_handlers(app)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def root_redirect():
        return RedirectResponse(url="/login", status_code=307)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        icon_path = STATIC_DIR / "favicon.svg"
        if icon_path.is_file():
            return FileResponse(icon_path, media_type="image/svg+xml")
        return Response(status_code=204)

    def _make_ui_handler(page_file: str):
        def _handler():
            return _serve_ui_page(page_file)

        return _handler

    for route_path, page_file in (
        ("/login", "login.html"),
        ("/login.html", "login.html"),
        ("/student", "student.html"),
        ("/student.html", "student.html"),
        ("/reviewer", "reviewer.html"),
        ("/reviewer.html", "reviewer.html"),
        ("/report", "report.html"),
        ("/report.html", "report.html"),
    ):
        app.add_api_route(
            route_path,
            _make_ui_handler(page_file),
            methods=["GET"],
            include_in_schema=False,
        )

    for route_module in (
        health,
        auth,
        submissions,
        pipeline,
        evidence,
        reviews,
        reports,
        feedback,
    ):
        app.include_router(route_module.router)

    return app


app = create_app()
