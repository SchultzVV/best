"""
Testes do endpoint POST /triagem/analyze.

Cobre:
  - Score alto (≥ 70): aprovado via regex puro, via_llm=False
  - Score baixo (≤ 30): reprovado via regex puro, via_llm=False
  - Bloqueio crítico: flag grave força score ≤ 25 → reprovado
  - Zona cinza + LLM aprova (mock Gemini)
  - Zona cinza + LLM reprova (mock Gemini)
  - Zona cinza + LLM pendente (mock Gemini)
  - LLM indisponível: fallback conservador (pendente/reprovado, confianca=0)
  - documentos_criticos gerados quando flags negativas + docs pendentes
  - recomendacoes geradas para flags conhecidas
  - Payload do arquivo tests/payload_triagem.json (smoke test)
"""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from tests.conftest import AUTHED

URL = "/triagem/analyze"
_PAYLOADS_DIR = Path(__file__).parent


# ── Helpers ───────────────────────────────────────────────────────────────────

def _doc(
    tipo_id: str,
    nome: str,
    texto: str = "",
    obs: str = "",
    status_acf: str = "aprovado",
) -> dict:
    return {
        "tipo_documento_id": tipo_id,
        "nome": nome,
        "texto_extraido": texto,
        "observacao_acf": obs,
        "status_acf": status_acf,
    }


def _payload(documentos: list[dict], **kwargs) -> dict:
    return {
        "solicitacao_id": "sol-triagem-test",
        "tipo_fornecedor": "nacional",
        "segmento": "tecnologia",
        "compartilha_dados_pessoais": False,
        "alocacao_mao_obra": False,
        "observacao_geral": None,
        "documentos": documentos,
        **kwargs,
    }


# ── Score alto → aprovado por regex (sem LLM) ─────────────────────────────────

async def test_score_alto_aprova_sem_llm(client: httpx.AsyncClient) -> None:
    """
    Score base 50 + cnpj(10) + contrato_social(10) + certidao(8) + situacao_ativa(8)
    + situacao_regular(7) + documento_vigente(6) + fgts(7) = +56 → 106 → clamp 100
    + 3 aprovados × 3.0 = +9 → total clamped at 100
    Resultado: score = 100.0 ≥ 70 → aprovado, via_llm=False
    """
    texto = (
        "CNPJ: 12.345.678/0001-90. Situação cadastral: ATIVA. Regular perante a Receita Federal. "
        "Contrato Social registrado. Certidão válida e vigente. FGTS em dia."
    )
    docs = [
        _doc("d1", "Cartão CNPJ",       texto=texto, status_acf="aprovado"),
        _doc("d2", "Contrato Social",    texto=texto, status_acf="aprovado"),
        _doc("d3", "Certidão Federal",   texto=texto, status_acf="aprovado"),
    ]
    resp = await client.post(URL, json=_payload(docs), headers=AUTHED)
    assert resp.status_code == 200
    body = resp.json()
    assert body["decisao"] == "aprovado"
    assert body["via_llm"] is False
    assert body["score"] >= 70.0
    assert body["confianca"] > 0.0
    assert "cnpj_presente" in body["flags_positivas"]
    assert body["documentos_criticos"] == []


# ── Score baixo → reprovado por regex (sem LLM) ───────────────────────────────

async def test_bloqueio_critico_reprova_sem_llm(client: httpx.AsyncClient) -> None:
    """
    'empresa em falência' → flag em_falencia (penalidade -30, crítico=True)
    Bloqueio crítico força score ≤ 25 → score na zona de reprovação (≤ 30).
    Resultado: reprovado, via_llm=False
    """
    texto = "A empresa encontra-se em falência declarada pelo juízo competente."
    docs = [_doc("d1", "Certidão Falência", texto=texto, status_acf="pendente")]
    resp = await client.post(URL, json=_payload(docs), headers=AUTHED)
    assert resp.status_code == 200
    body = resp.json()
    assert body["decisao"] == "reprovado"
    assert body["via_llm"] is False
    assert body["score"] <= 30.0
    assert "em_falencia" in body["flags_negativas"]


async def test_inapta_reprova_sem_llm(client: httpx.AsyncClient) -> None:
    """
    'situação inapta' → flag crítica → bloqueio → score ≤ 25 → reprovado.
    """
    texto = "Situação cadastral: INAPTA na Receita Federal do Brasil."
    docs = [_doc("d1", "Cartão CNPJ", texto=texto, status_acf="pendente")]
    resp = await client.post(URL, json=_payload(docs), headers=AUTHED)
    body = resp.json()
    assert body["decisao"] == "reprovado"
    assert body["score"] <= 30.0


async def test_reprovado_gera_recomendacoes(client: httpx.AsyncClient) -> None:
    """Flags negativas conhecidas devem gerar recomendações acionáveis."""
    texto = "Documento vencido. Situação irregular junto à Receita."
    docs = [_doc("d1", "Certidão", texto=texto, status_acf="pendente")]
    resp = await client.post(URL, json=_payload(docs), headers=AUTHED)
    body = resp.json()
    assert body["decisao"] == "reprovado"
    assert len(body["recomendacoes"]) > 0


# ── Documentos críticos ───────────────────────────────────────────────────────

async def test_documentos_criticos_quando_flags_negativas_e_pendentes(
    client: httpx.AsyncClient,
) -> None:
    """
    Docs com status_acf='pendente' + flags negativas → devem aparecer em documentos_criticos.
    """
    texto_neg = "Documento vencido e cancelado."
    docs = [
        _doc("d1", "Certidão Vencida",  texto=texto_neg, status_acf="pendente"),
        _doc("d2", "Contrato Social",   texto="contrato social registrado ativo", status_acf="aprovado"),
    ]
    resp = await client.post(URL, json=_payload(docs), headers=AUTHED)
    body = resp.json()
    ids_criticos = [d["tipo_documento_id"] for d in body["documentos_criticos"]]
    assert "d1" in ids_criticos
    assert "d2" not in ids_criticos  # aprovado não é crítico


# ── Zona cinza → LLM (mocked Gemini) ─────────────────────────────────────────

async def test_zona_cinza_llm_aprova(
    client: httpx.AsyncClient,
    llm_aprova,
) -> None:
    """
    Score zona cinza (30 < score < 70) → LLM chamado.
    Mock retorna 'aprovado' → resultado final aprovado com via_llm=True.
    A justificativa deve conter o parecer do Gemini.
    """
    # cnpj +10 (score 60) + vencido -15 (score 45) → zona cinza
    texto = "CNPJ: 12.345.678/0001-90. Documento vencido."
    docs = [_doc("d1", "Cartão CNPJ", texto=texto, status_acf="pendente")]
    resp = await client.post(URL, json=_payload(docs), headers=AUTHED)
    assert resp.status_code == 200
    body = resp.json()
    assert body["via_llm"] is True
    assert body["decisao"] == "aprovado"
    assert body["confianca"] == 0.88
    assert "Gemini" in body["justificativa"]


async def test_zona_cinza_llm_reprova(
    client: httpx.AsyncClient,
    llm_reprovado,
) -> None:
    texto = "CNPJ presente. Documento vencido."
    docs = [_doc("d1", "Certidão", texto=texto, status_acf="pendente")]
    resp = await client.post(URL, json=_payload(docs), headers=AUTHED)
    body = resp.json()
    assert body["via_llm"] is True
    assert body["decisao"] == "reprovado"
    assert body["confianca"] == 0.91
    assert "Gemini" in body["justificativa"]


async def test_zona_cinza_llm_pendente(
    client: httpx.AsyncClient,
    llm_pendente,
) -> None:
    texto = "CNPJ presente. Documento vencido."
    docs = [_doc("d1", "Certidão", texto=texto, status_acf="pendente")]
    resp = await client.post(URL, json=_payload(docs), headers=AUTHED)
    body = resp.json()
    assert body["via_llm"] is True
    assert body["decisao"] == "pendente"


# ── LLM indisponível → fallback ───────────────────────────────────────────────

async def test_zona_cinza_llm_falha_usa_fallback(
    client: httpx.AsyncClient,
    llm_falha,
) -> None:
    """
    Quando LLM lança exceção, o validator retorna decisão conservadora
    com confianca=0.0 — nunca propaga a exceção para o cliente.
    """
    texto = "CNPJ presente. Documento vencido."
    docs = [_doc("d1", "Certidão", texto=texto, status_acf="pendente")]
    resp = await client.post(URL, json=_payload(docs), headers=AUTHED)
    assert resp.status_code == 200  # nunca 500
    body = resp.json()
    assert body["via_llm"] is True
    assert body["confianca"] == 0.0
    assert body["decisao"] in ("pendente", "reprovado")


# ── Smoke test com payload de arquivo ────────────────────────────────────────

async def test_payload_arquivo_triagem(client: httpx.AsyncClient) -> None:
    """
    Usa o payload de tests/payload_triagem.json.
    Todos os docs têm status_acf='aprovado' e textos ricos → score alto → aprovado sem LLM.
    """
    payload = json.loads((_PAYLOADS_DIR / "payload_triagem.json").read_text())
    resp = await client.post(URL, json=payload, headers=AUTHED)
    assert resp.status_code == 200
    body = resp.json()
    assert body["decisao"] == "aprovado"
    assert body["via_llm"] is False
    assert body["score"] >= 70.0


async def test_resultado_contem_disponivel_true(client: httpx.AsyncClient) -> None:
    """
    Compatibilidade com motor-documental.service.ts do backend NestJS:
    o campo disponivel=True deve sempre estar presente na resposta.
    """
    texto = "CNPJ: 12.345.678/0001-90. Situação cadastral: ATIVA."
    docs = [_doc("d1", "Cartão CNPJ", texto=texto, status_acf="aprovado")]
    resp = await client.post(URL, json=_payload(docs), headers=AUTHED)
    assert resp.status_code == 200
    body = resp.json()
    assert body["disponivel"] is True
