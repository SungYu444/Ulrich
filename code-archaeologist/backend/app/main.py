"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import health
from app.config import Settings, get_settings
from app.errors import install_error_handlers
from app.logging_setup import configure_logging, get_logger
from app.middleware import ApiKeyMiddleware, BodySizeLimitMiddleware, RequestContextMiddleware
from app.security.redaction import redact_tree

log = get_logger(__name__)


class RedactingJSONResponse(JSONResponse):
    """Last-line defence: every string in every API payload passes secret redaction before leaving."""

    def render(self, content: object) -> bytes:
        return super().render(redact_tree(content))


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        worker = None
        if settings.run_worker_in_process:
            from app.worker import BackgroundWorker

            worker = BackgroundWorker(settings)
            worker.start()
        log.info("startup", deployment_mode=settings.deployment_mode, llm_provider=settings.llm_provider,
                 embedding_provider=settings.embedding_provider, worker_in_process=bool(worker))
        try:
            yield
        finally:
            if worker:
                worker.stop()

    app = FastAPI(title="Developer Knowledge Archaeologist", version="0.1.0", lifespan=lifespan,
                  default_response_class=RedactingJSONResponse)
    install_error_handlers(app)
    app.add_middleware(ApiKeyMiddleware, settings=settings)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type"])
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)

    app.include_router(health.router)
    from app.api import router as api_router

    app.include_router(api_router.router, prefix="/api")
    return app
