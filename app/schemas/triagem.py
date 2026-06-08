from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


# ─────────────────────────────────────────────────────────────────────────────
# Enums
# ─────────────────────────────────────────────────────────────────────────────

StatusACF = Literal["aprovado", "pendente", "nao_aplicavel"]


# ─────────────────────────────────────────────────────────────────────────────
# Input
# ─────────────────────────────────────────────────────────────────────────────


class DocumentoTriagem(BaseModel):
    model_config = ConfigDict(frozen=True)

    tipo_documento_id: str
    nome: str
    # Texto extraído do documento (OCR ou metadata) — pode ser vazio
    texto_extraido: str = ""
    # Observação escrita pelo analista ACF sobre este documento
    observacao_acf: str = ""
    status_acf: StatusACF = "pendente"


class TriagemAnalyzeRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    solicitacao_id: str
    tipo_fornecedor: Literal["nacional", "internacional"]
    segmento: str
    compartilha_dados_pessoais: bool = False
    alocacao_mao_obra: bool = False
    documentos: list[DocumentoTriagem] = Field(min_length=1)
    # Observação geral do analista sobre a solicitação (opcional)
    observacao_geral: str | None = None


# ─────────────────────────────────────────────────────────────────────────────
# Output
# ─────────────────────────────────────────────────────────────────────────────


class DocumentoCritico(BaseModel):
    model_config = ConfigDict(frozen=True)

    tipo_documento_id: str
    nome: str
    motivo: str


class TriagemAnalysisResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    decisao: Literal["aprovado", "reprovado", "pendente"]
    score: float = Field(ge=0.0, le=100.0)
    via_llm: bool
    confianca: float = Field(ge=0.0, le=1.0)
    justificativa: str
    flags_positivas: list[str]
    flags_negativas: list[str]
    documentos_criticos: list[DocumentoCritico]
    recomendacoes: list[str]
    # Compatibilidade com motor-documental.service.ts do backend NestJS
    disponivel: bool = True
