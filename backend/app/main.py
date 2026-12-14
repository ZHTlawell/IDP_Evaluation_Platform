from __future__ import annotations

from pathlib import Path
from uuid import uuid4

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
from app.core.errors import handle_http_error
from app.core.logging_config import configure_logging
from app.core.settings import ROOT, get_platform_config, get_settings

configure_logging(get_settings().log_level)
get_platform_config()

app = FastAPI(
    title="IDP C Platform API",
    version="0.7.0",
    description="Local C-platform: dataset management, annotation, evaluation, reports and quality workflows. Real IDP uploads disabled.",
)
app.add_exception_handler(StarletteHTTPException, handle_http_error)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request.state.request_id = str(uuid4())
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


app.include_router(router)
app.include_router(phase2_router)
app.include_router(annotation_router)
app.include_router(evaluation_router)
app.include_router(phase10_router)
app.include_router(phase11_router)
app.include_router(phase118_router)

# Production build is served locally from the same FastAPI origin.
# Browser refresh on a Vue Router path must serve index.html, not a static 404.
class FrontendStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or path.strip("/") not in {
                "datasets", "recognition", "annotation", "evaluation", "reports", "quality", "exceptions", "settings"
            }:
                raise
            return await super().get_response("index.html", scope)


frontend_dist = ROOT / "frontend" / "dist"
if frontend_dist.is_dir():
    app.mount("/", FrontendStaticFiles(directory=frontend_dist, html=True), name="frontend")
