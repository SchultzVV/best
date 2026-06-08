from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


# ─────────────────────────────────────────────────────────────────────────────
# Enums
# ─────────────────────────────────────────────────────────────────────────────

ItemStatus = Literal["enviado", "pendente", "nao_aplicavel", "aprovado"]


# ─────────────────────────────────────────────────────────────────────────────
# Input
# ─────────────────────────────────────────────────────────────────────────────


class ChecklistItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    tipo_documento_id: str
    nome: str
    obrigatorio: bool
    status: ItemStatus
    justificativa_nao_aplicavel: str | None = None


class ChecklistValidateRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    solicitacao_id: str
    tipo_fornecedor: Literal["nacional", "internacional"]
    segmento: str
    compartilha_dados_pessoais: bool = False
    alocacao_mao_obra: bool = False
    itens: list[ChecklistItem] = Field(min_length=1)


# ─────────────────────────────────────────────────────────────────────────────
# Output
# ─────────────────────────────────────────────────────────────────────────────


class Bloqueador(BaseModel):
    model_config = ConfigDict(frozen=True)

    tipo_documento_id: str
    nome: str
    motivo: Literal["obrigatorio_pendente", "nao_aplicavel_sem_justificativa"]


class Alerta(BaseModel):
    model_config = ConfigDict(frozen=True)

    tipo: str
    mensagem: str


class ChecklistValidationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    aprovado: bool
    score_completude: float = Field(ge=0.0, le=100.0)
    total_itens: int
    itens_completos: int
    bloqueadores: list[Bloqueador]
    alertas: list[Alerta]
    pode_avancar: bool
