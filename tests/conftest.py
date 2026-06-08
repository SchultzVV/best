from __future__ import annotations

# ── Env vars ANTES de qualquer import da app ──────────────────────────────────
# get_settings() é chamado em module-level em main.py; precisa ver as vars aqui.
import os

os.environ.setdefault("API_KEY", "test-secret-key")
os.environ.setdefault("LLM_PROVIDER", "gemini")
os.environ.setdefault("LLM_API_KEY", "fake-key-for-tests")
os.environ.setdefault("LLM_MODEL", "gemini-2.0-flash")

# ─────────────────────────────────────────────────────────────────────────────

import pytest
import httpx
from unittest.mock import AsyncMock, patch

from app.main import app, settings
from app.engines.llm_validator import LLMDecision, LLMValidator
from app.engines.regex_engine import RegexEngine
from app.services.triagem_service import TriagemService

TEST_API_KEY = "test-secret-key"
AUTHED = {"X-API-Key": TEST_API_KEY, "Content-Type": "application/json"}


# ── Cliente ASGI (sem subir servidor HTTP real) ───────────────────────────────

@pytest.fixture
async def client() -> httpx.AsyncClient:
    """
    Cliente httpx apontando para o app FastAPI via ASGITransport.

    O ASGITransport não dispara o lifespan, então inicializamos o app.state
    manualmente — padrão para unit tests de FastAPI sem dependências externas.
    """
    regex_engine = RegexEngine()
    llm_validator = LLMValidator(settings)
    inner_http = httpx.AsyncClient(timeout=5.0)
    triagem_service = TriagemService(regex_engine, llm_validator)

    app.state.regex_engine = regex_engine
    app.state.llm_validator = llm_validator
    app.state.http_client = inner_http
    app.state.triagem_service = triagem_service

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac

    await inner_http.aclose()


# ── Fixtures de mock LLM ──────────────────────────────────────────────────────

@pytest.fixture
def llm_aprova():
    """Patcha LLMValidator.validate_once para retornar decisão 'aprovado'."""
    decision = LLMDecision(
        decisao="aprovado",
        justificativa="Parecer Gemini: documentação em conformidade com as exigências contratuais.",
        confianca=0.88,
    )
    with patch.object(LLMValidator, "validate_once", new=AsyncMock(return_value=decision)):
        yield decision


@pytest.fixture
def llm_reprovado():
    """Patcha LLMValidator.validate_once para retornar decisão 'reprovado'."""
    decision = LLMDecision(
        decisao="reprovado",
        justificativa="Parecer Gemini: documento vencido detectado — necessário substituição.",
        confianca=0.91,
    )
    with patch.object(LLMValidator, "validate_once", new=AsyncMock(return_value=decision)):
        yield decision


@pytest.fixture
def llm_pendente():
    """Patcha LLMValidator.validate_once para retornar decisão 'pendente'."""
    decision = LLMDecision(
        decisao="pendente",
        justificativa="Parecer Gemini: informações insuficientes — requer análise manual.",
        confianca=0.55,
    )
    with patch.object(LLMValidator, "validate_once", new=AsyncMock(return_value=decision)):
        yield decision


@pytest.fixture
def llm_falha():
    """
    Patcha LLMValidator._call para lançar exceção — simula timeout/erro HTTP da LLM.
    O método validate_once tem try/except interno e retorna fallback conservador;
    o endpoint nunca deve retornar 500 neste cenário.
    """
    with patch.object(
        LLMValidator,
        "_call",
        new=AsyncMock(side_effect=Exception("LLM timeout")),
    ):
        yield
