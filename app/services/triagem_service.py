from __future__ import annotations

import httpx

from app.engines.llm_validator import LLMContext, LLMValidator
from app.engines.regex_engine import RegexEngine
from app.schemas.triagem import (
    DocumentoCritico,
    TriagemAnalyzeRequest,
    TriagemAnalysisResult,
)

# Thresholds para decisão sem LLM
_THRESHOLD_APROVACAO = 70.0
_THRESHOLD_REPROVACAO = 30.0


class TriagemService:
    """
    Orquestra o fluxo completo de análise de triagem:
      1. Motor regex → score + flags
      2. Se zona cinza → UMA chamada LLM → decisão final

    Injetado com RegexEngine e LLMValidator via construtor (instâncias do app.state).
    """

    def __init__(self, regex_engine: RegexEngine, llm_validator: LLMValidator) -> None:
        self._regex = regex_engine
        self._llm = llm_validator

    async def analyze(
        self,
        req: TriagemAnalyzeRequest,
        http_client: httpx.AsyncClient,
    ) -> TriagemAnalysisResult:
        # ── 1. Construir texto completo para análise regex ──────────────────
        partes: list[str] = []
        for doc in req.documentos:
            if doc.texto_extraido:
                partes.append(doc.texto_extraido)
            if doc.observacao_acf:
                partes.append(doc.observacao_acf)
        if req.observacao_geral:
            partes.append(req.observacao_geral)

        texto_completo = "\n".join(partes)
        status_acf_list = [doc.status_acf for doc in req.documentos]

        # ── 2. Motor regex ───────────────────────────────────────────────────
        score_result = self._regex.score(texto_completo, status_acf_list)
        score = score_result.score

        # ── 3. Documentos críticos (status_acf pendente com flags negativas) ─
        documentos_criticos = self._build_criticos(req, score_result.flags_negativas)

        # ── 4. Decisão por threshold ou LLM ──────────────────────────────────
        via_llm = False
        recomendacoes: list[str] = []

        if score >= _THRESHOLD_APROVACAO:
            decisao = "aprovado"
            justificativa = (
                f"Score {score}/100 acima do limiar de aprovação. "
                f"Indicadores positivos: {', '.join(score_result.flags_positivas) or 'N/A'}."
            )
            confianca = round(min(1.0, (score - _THRESHOLD_APROVACAO) / 30 + 0.7), 2)

        elif score <= _THRESHOLD_REPROVACAO:
            decisao = "reprovado"
            justificativa = (
                f"Score {score}/100 abaixo do limiar de reprovação. "
                f"Indicadores negativos: {', '.join(score_result.flags_negativas) or 'N/A'}."
            )
            confianca = round(min(1.0, (_THRESHOLD_REPROVACAO - score) / 30 + 0.7), 2)
            recomendacoes = self._build_recomendacoes(score_result.flags_negativas)

        else:
            # Zona cinza → UMA chamada LLM
            via_llm = True
            ctx = LLMContext(
                score=score,
                flags_positivas=score_result.flags_positivas,
                flags_negativas=score_result.flags_negativas,
                tipo_fornecedor=req.tipo_fornecedor,
                segmento=req.segmento,
                nomes_documentos=[doc.nome for doc in req.documentos],
                status_acf_list=status_acf_list,
                observacao_geral=req.observacao_geral,
            )
            llm_decision = await self._llm.validate_once(ctx, http_client)
            decisao = llm_decision.decisao
            justificativa = llm_decision.justificativa
            confianca = llm_decision.confianca
            if decisao == "reprovado":
                recomendacoes = self._build_recomendacoes(score_result.flags_negativas)

        return TriagemAnalysisResult(
            decisao=decisao,  # type: ignore[arg-type]
            score=score,
            via_llm=via_llm,
            confianca=confianca,
            justificativa=justificativa,
            flags_positivas=score_result.flags_positivas,
            flags_negativas=score_result.flags_negativas,
            documentos_criticos=documentos_criticos,
            recomendacoes=recomendacoes,
            disponivel=True,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _build_criticos(
        req: TriagemAnalyzeRequest,
        flags_negativas: list[str],
    ) -> list[DocumentoCritico]:
        """
        Marca como críticos os documentos com status pendente quando há flags negativas
        detectadas no texto completo (melhor aproximação disponível sem NER).
        """
        if not flags_negativas:
            return []
        return [
            DocumentoCritico(
                tipo_documento_id=doc.tipo_documento_id,
                nome=doc.nome,
                motivo="Documento com indicadores negativos detectados no texto ou observação.",
            )
            for doc in req.documentos
            if doc.status_acf == "pendente"
        ]

    @staticmethod
    def _build_recomendacoes(flags_negativas: list[str]) -> list[str]:
        mapa = {
            "documento_vencido": "Solicite versão atualizada do documento vencido.",
            "expirado": "Solicite versão atualizada do documento expirado.",
            "situacao_irregular": "Verifique a regularidade cadastral do fornecedor junto à RFB.",
            "situacao_inapta": "Fornecedor com situação INAPTA na RFB — bloqueio imediato recomendado.",
            "cancelado": "Documento cancelado não tem validade jurídica — substitua imediatamente.",
            "documento_nulo": "Documento nulo identificado — solicite substituto válido.",
            "suspenso": "Situação cadastral suspensa — consulte RFB antes de prosseguir.",
            "em_falencia": "Empresa em processo de falência — escalada imediata para o gestor.",
            "fraude_detectada": "Indicativo de fraude detectado — acione o time de compliance.",
            "divida_ativa": "Fornecedor com dívida ativa — verifique certidão de regularidade fiscal.",
            "ilegivel": "Documento ilegível — solicite nova digitalização em alta resolução.",
        }
        return [
            mapa[flag]
            for flag in flags_negativas
            if flag in mapa
        ]
