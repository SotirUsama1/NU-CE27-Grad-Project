"""FastAPI entry point for the CyberScape orchestrator."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from helpers.config import get_settings
from lifespan import lifespan
from routes import base_router, missions_router, override_router, questions_router, robots_router

logger = logging.getLogger(__name__)

# Paths exempt from X-API-Key header authentication:
# - /health: liveness probe for Docker / Kubernetes / load balancers
# - /docs, /redoc, /openapi.json: interactive OpenAPI documentation
# - /override: emergency terminal endpoint authenticating via body.admin_token
UNAUTHENTICATED_PATHS = {"/health", "/docs", "/redoc", "/openapi.json", "/override"}


# ---------------------------------------------------------------------------
# FastAPI App Factory / Instance
# ---------------------------------------------------------------------------

app = FastAPI(
    title="CyberScape Orchestrator",
    description="Deterministic fast-loop orchestrator for multi-robot warehouse coordination.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def api_key_auth_middleware(request: Request, call_next):
    """Enforce X-API-Key header authentication on protected endpoints."""
    path = request.url.path.rstrip("/") or "/"
    if path in UNAUTHENTICATED_PATHS or path.startswith(("/docs", "/redoc")):
        return await call_next(request)

    api_key = request.headers.get("x-api-key")
    if not api_key or api_key != get_settings().AUTH_API_KEY:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Invalid or missing API key."},
        )
    return await call_next(request)


# ---------------------------------------------------------------------------
# Route Mounting
# ---------------------------------------------------------------------------

app.include_router(missions_router)
app.include_router(robots_router)
app.include_router(override_router)
app.include_router(questions_router)
app.include_router(base_router)
