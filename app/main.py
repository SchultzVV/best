from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import httpx
import uvloop
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse

from app.config import get_settings
from app.engines.llm_validator import LLMValidator
from app.engines.regex_engine import RegexEngine
from app.routers import checklist, triagem
from app.services.triagem_service import TriagemService

# ── Instala uvloop antes de qualquer event loop ser criado ───────────────────
uvloop.install()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)

settings = get_settings()


# ─────────────────────────────────────────────────────────────────────────────
# Lifespan — startup / shutdown
# ─────────────────────────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    logger.info("startup: compilando regex engine...")
    regex_engine = RegexEngine()

    logger.info("startup: criando pool httpx...")
    http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=5.0, read=settings.LLM_TIMEOUT, write=5.0, pool=5.0),
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
    )

    llm_validator = LLMValidator(settings)
    triagem_service = TriagemService(regex_engine, llm_validator)

    app.state.http_client = http_client
    app.state.regex_engine = regex_engine
    app.state.llm_validator = llm_validator
    app.state.triagem_service = triagem_service

    logger.info("startup: API pronta na porta %s", settings.PORT)
    yield

    logger.info("shutdown: fechando pool httpx...")
    await http_client.aclose()


# ─────────────────────────────────────────────────────────────────────────────
# Aplicação
# ─────────────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Motor de Triagem Documental",
    description=(
        "API especializada em validação de checklist e análise de triagem documental "
        "para o MVP de Solicitação de Contratos TOTVS. "
        "Usa motor regex ponderado + chamada LLM para casos de zona cinza."
    ),
    version="1.0.0",
    default_response_class=ORJSONResponse,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)


# ── CORS ─────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_methods=["POST", "GET"],
    allow_headers=["X-API-Key", "Content-Type"],
)


# ── Autenticação por API Key ──────────────────────────────────────────────────
@app.middleware("http")
async def api_key_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
    # Permite healthcheck e docs sem autenticação
    if request.url.path in ("/health", "/docs", "/redoc", "/openapi.json"):
        return await call_next(request)

    api_key = request.headers.get("X-API-Key")
    if not api_key or api_key != settings.API_KEY:
        return ORJSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "X-API-Key inválida ou ausente."},
        )
    return await call_next(request)


# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(checklist.router)
app.include_router(triagem.router)


# ── Healthcheck ───────────────────────────────────────────────────────────────
@app.get("/health", tags=["meta"])
async def health() -> ORJSONResponse:
    return ORJSONResponse({"status": "ok", "service": "motor-triagem"})
