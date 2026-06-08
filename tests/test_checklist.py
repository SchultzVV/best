"""
Testes do endpoint POST /checklist/validate.

Cobre:
  - Happy path: todos os obrigatórios enviados → aprovado
  - Happy path: item com status aprovado (ex: revisado pelo ACF) → completo, sem bloqueador
  - Bloqueador: item obrigatório pendente
  - Bloqueador: nao_aplicavel sem justificativa
  - Score de completude
  - Alerta LGPD (compartilha_dados_pessoais sem item de governança)
  - Alerta mão-de-obra (alocacao_mao_obra sem certidões trabalhistas)
  - Alerta documentos de camada errada (fornecedor internacional com docs nacionais)
  - pode_avancar reflete ausência de bloqueadores

Status válidos (alinhados com StatusChecklistItem do Prisma/NestJS):
  enviado | pendente | nao_aplicavel | aprovado
"""
from __future__ import annotations

import httpx
from tests.conftest import AUTHED

URL = "/checklist/validate"


# ── Helpers ───────────────────────────────────────────────────────────────────

def _item(tipo_id: str, nome: str, obrigatorio: bool, status: str, just: str | None = None) -> dict:
    d: dict = {
        "tipo_documento_id": tipo_id,
        "nome": nome,
        "obrigatorio": obrigatorio,
        "status": status,
    }
    if just is not None:
        d["justificativa_nao_aplicavel"] = just
    return d


def _base_payload(**overrides) -> dict:
    return {
        "solicitacao_id": "sol-test-001",
        "tipo_fornecedor": "nacional",
        "segmento": "tecnologia",
        "compartilha_dados_pessoais": False,
        "alocacao_mao_obra": False,
        "itens": [],
        **overrides,
    }


# ── Happy path ────────────────────────────────────────────────────────────────

async def test_todos_enviados_retorna_aprovado(client: httpx.AsyncClient) -> None:
    payload = _base_payload(itens=[
        _item("d1", "Cartão CNPJ",        obrigatorio=True,  status="enviado"),
        _item("d2", "Contrato Social",     obrigatorio=True,  status="enviado"),
        _item("d3", "Proposta Comercial",  obrigatorio=True,  status="enviado"),
    ])
    resp = await client.post(URL, json=payload, headers=AUTHED)
    assert resp.status_code == 200
    body = resp.json()
    assert body["aprovado"] is True
    assert body["pode_avancar"] is True
    assert body["bloqueadores"] == []
    assert body["score_completude"] == 100.0
    assert body["itens_completos"] == 3


async def test_score_parcial(client: httpx.AsyncClient) -> None:
    payload = _base_payload(itens=[
        _item("d1", "Cartão CNPJ",    obrigatorio=True, status="enviado"),
        _item("d2", "Contrato Social", obrigatorio=True, status="pendente"),
    ])
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    assert body["score_completude"] == 50.0
    assert body["aprovado"] is False


async def test_nao_aplicavel_com_justificativa_aprovado(client: httpx.AsyncClient) -> None:
    payload = _base_payload(itens=[
        _item("d1", "Cartão CNPJ",  obrigatorio=True, status="enviado"),
        _item("d2", "Procuração",   obrigatorio=True, status="nao_aplicavel",
              just="Sócio-administrador assina diretamente"),
    ])
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    assert body["aprovado"] is True
    assert body["bloqueadores"] == []


# ── Bloqueadores ──────────────────────────────────────────────────────────────

async def test_item_obrigatorio_pendente_gera_bloqueador(client: httpx.AsyncClient) -> None:
    payload = _base_payload(itens=[
        _item("d1", "Cartão CNPJ",    obrigatorio=True, status="enviado"),
        _item("d2", "Certidão CEIS",  obrigatorio=True, status="pendente"),
    ])
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    assert body["aprovado"] is False
    assert body["pode_avancar"] is False
    assert len(body["bloqueadores"]) == 1
    assert body["bloqueadores"][0]["motivo"] == "obrigatorio_pendente"
    assert body["bloqueadores"][0]["tipo_documento_id"] == "d2"


async def test_nao_aplicavel_sem_justificativa_gera_bloqueador(client: httpx.AsyncClient) -> None:
    payload = _base_payload(itens=[
        _item("d1", "Cartão CNPJ", obrigatorio=True, status="enviado"),
        _item("d2", "Procuração",  obrigatorio=True, status="nao_aplicavel"),
    ])
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    assert body["aprovado"] is False
    blk = body["bloqueadores"][0]
    assert blk["motivo"] == "nao_aplicavel_sem_justificativa"


async def test_item_aprovado_e_completo(client: httpx.AsyncClient) -> None:
    """status=aprovado (analista ACF revisou e aprovou) deve ser tratado como completo."""
    payload = _base_payload(itens=[
        _item("d1", "Contrato Social", obrigatorio=True, status="aprovado"),
    ])
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    assert body["aprovado"] is True
    assert body["bloqueadores"] == []
    assert body["score_completude"] == 100.0


async def test_multiplos_bloqueadores(client: httpx.AsyncClient) -> None:
    payload = _base_payload(itens=[
        _item("d1", "Cartão CNPJ",    obrigatorio=True,  status="pendente"),
        _item("d2", "Contrato Social", obrigatorio=True,  status="nao_aplicavel"),  # sem justificativa
        _item("d3", "Proposta",        obrigatorio=False, status="pendente"),  # não-obrig não bloqueia
    ])
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    assert len(body["bloqueadores"]) == 2


# ── Alertas ───────────────────────────────────────────────────────────────────

async def test_alerta_lgpd_sem_item_governanca(client: httpx.AsyncClient) -> None:
    payload = _base_payload(
        compartilha_dados_pessoais=True,
        itens=[
            _item("d1", "Cartão CNPJ", obrigatorio=True, status="enviado"),
        ],
    )
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    alertas = [a["tipo"] for a in body["alertas"]]
    assert "dado_pessoal_sem_governanca" in alertas


async def test_sem_alerta_lgpd_com_item_governanca(client: httpx.AsyncClient) -> None:
    payload = _base_payload(
        compartilha_dados_pessoais=True,
        itens=[
            _item("d1", "Cartão CNPJ",         obrigatorio=True, status="enviado"),
            _item("d2", "Termo de LGPD",        obrigatorio=True, status="enviado"),
        ],
    )
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    alertas = [a["tipo"] for a in body["alertas"]]
    assert "dado_pessoal_sem_governanca" not in alertas


async def test_alerta_mao_obra_sem_certidoes(client: httpx.AsyncClient) -> None:
    payload = _base_payload(
        alocacao_mao_obra=True,
        itens=[
            _item("d1", "Proposta Comercial", obrigatorio=True, status="enviado"),
        ],
    )
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    alertas = [a["tipo"] for a in body["alertas"]]
    assert "mao_obra_sem_certidoes_trabalhistas" in alertas


async def test_alerta_camada_errada_internacional(client: httpx.AsyncClient) -> None:
    payload = _base_payload(
        tipo_fornecedor="internacional",
        itens=[
            _item("d1", "Cartão CNPJ", obrigatorio=True, status="enviado"),
        ],
    )
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    alertas = [a["tipo"] for a in body["alertas"]]
    assert "documentos_camada_errada" in alertas


# ── Edge cases ────────────────────────────────────────────────────────────────

async def test_apenas_nao_obrigatorios_score_100(client: httpx.AsyncClient) -> None:
    """Sem obrigatórios, score deve ser 100 e aprovado=True."""
    payload = _base_payload(itens=[
        _item("d1", "Documento opcional", obrigatorio=False, status="pendente"),
    ])
    resp = await client.post(URL, json=payload, headers=AUTHED)
    body = resp.json()
    assert body["score_completude"] == 100.0
    assert body["aprovado"] is True
