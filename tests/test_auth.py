"""
Testes de autenticação — middleware X-API-Key.
"""
from __future__ import annotations

import httpx
import pytest


# ── /health — sem autenticação ────────────────────────────────────────────────

async def test_health_sem_auth(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# ── Rotas protegidas — 401 ────────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["/checklist/validate", "/triagem/analyze"])
async def test_sem_api_key_retorna_401(client: httpx.AsyncClient, path: str) -> None:
    resp = await client.post(path, json={})
    assert resp.status_code == 401
    assert "X-API-Key" in resp.json()["detail"]


@pytest.mark.parametrize("path", ["/checklist/validate", "/triagem/analyze"])
async def test_api_key_errada_retorna_401(client: httpx.AsyncClient, path: str) -> None:
    resp = await client.post(
        path,
        json={},
        headers={"X-API-Key": "chave-errada"},
    )
    assert resp.status_code == 401


async def test_api_key_correta_nao_retorna_401(client: httpx.AsyncClient) -> None:
    """Com key correta e body inválido espera 422 (validação), não 401."""
    from tests.conftest import AUTHED

    resp = await client.post("/checklist/validate", json={}, headers=AUTHED)
    assert resp.status_code == 422  # body inválido, mas autenticado


# ── /docs e /redoc — públicos ─────────────────────────────────────────────────

async def test_docs_sem_auth(client: httpx.AsyncClient) -> None:
    resp = await client.get("/docs")
    assert resp.status_code == 200


async def test_redoc_sem_auth(client: httpx.AsyncClient) -> None:
    resp = await client.get("/redoc")
    assert resp.status_code == 200
