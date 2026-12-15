from __future__ import annotations

from pathlib import Path
from uuid import uuid4
from time import perf_counter

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.routes import router
from app.api.v1.phase2_routes import router as phase2_router
from app.api.v1.annotation_routes import router as annotation_router
from app.api.v1.evaluation_routes import router as evaluation_router
from app.api.v1.phase10_routes import router as phase10_router
from app.api.v1.phase11_routes import router as phase11_router
from app.api.v1.phase118_routes import router as phase118_router
from app.api.v1.system_logs_routes import router as system_logs_router
from app.core.errors import handle_http_error
from app.core.logging_config import configure_logging, emit_event, set_trace, reset_trace
from app.core.settings import ROOT, get_platform_config, get_settings

configure_logging(get_settings().log_level)
get_platform_config()
emit_event("application", "api_initialized", stage="startup", status="SUCCEEDED")

app = FastAPI(
    title="IDP C Platform API",
    version="0.7.0",
    description="Local C-platform: dataset management, annotation, evaluation, reports and quality workflows. Real IDP uploads disabled.",
)
app.add_exception_handler(StarletteHTTPException, handle_http_error)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request.state.request_id = str(uuid4())
    token = set_trace(request.state.request_id)
    start = perf_counter()
    path = request.url.path
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        if path != "/api/v1/health" and not path.startswith("/api/v1/system/logs"):
            group = ("data_source" if path.startswith("/api/v1/datasets") else
                     "annotation" if path.startswith(("/api/v1/annotation", "/api/v1/bills",
                                                       "/api/v1/classification", "/api/v1/exceptions")) else
                     "evaluation" if path.startswith(("/api/v1/evaluation", "/api/v1/answer-sets",
                                                       "/api/v1/quality")) else
                     "report" if path.startswith("/api/v1/reports") else
                     "task" if path.startswith(("/api/v1/phase11", "/api/v1/phase118")) else "api")
            emit_event(group, "http_request_finished",
                       level="ERROR" if response.status_code >= 500 else
                             "WARNING" if response.status_code >= 400 else "INFO",
                       http_status=response.status_code,
                       duration_ms=round((perf_counter()-start)*1000),
                       stage=request.method.lower(),
                       operation=getattr(request.scope.get("endpoint"), "__name__", None))
        return response
    except Exception as exc:
        emit_event("error", "http_request_unhandled", level="ERROR",
                   error_code="HTTP_UNHANDLED", stage=request.method.lower(),
                   duration_ms=round((perf_counter()-start)*1000),
                   exception=exc)
        raise
    finally:
        reset_trace(token)


app.include_router(router)
app.include_router(phase2_router)
app.include_router(annotation_router)
app.include_router(evaluation_router)
app.include_router(phase10_router)
app.include_router(phase11_router)
app.include_router(phase118_router)
app.include_router(system_logs_router)

# Production build is served locally from the same FastAPI origin.
# Browser refresh on a Vue Router path must serve index.html, not a static 404.
class FrontendStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or path.strip("/") not in {
                "datasets", "recognition", "annotation", "evaluation", "reports", "quality", "exceptions", "settings", "logs"
            }:
                raise
            return await super().get_response("index.html", scope)


frontend_dist = ROOT / "frontend" / "dist"
if frontend_dist.is_dir():
    app.mount("/", FrontendStaticFiles(directory=frontend_dist, html=True), name="frontend")
