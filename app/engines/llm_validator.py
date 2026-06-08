from __future__ import annotations

import json
import logging
import re
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.config import Settings

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Prompt do sistema — imutável
# ─────────────────────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """Você é um especialista em conformidade documental para contratos corporativos brasileiros.
Analise os dados fornecidos e retorne APENAS um JSON válido com três campos:
- "decisao": "aprovado", "reprovado" ou "pendente"
- "justificativa": string explicando a decisão (máximo 300 caracteres)
- "confianca": número de 0.0 a 1.0 representando sua confiança na decisão

Critérios:
- "aprovado": documentos em ordem, situação cadastral regular, sem irregularidades críticas
- "reprovado": irregularidades graves, documentos vencidos, cancelados ou inaptos
- "pendente": informações insuficientes para decisão definitiva — requer análise manual

Responda somente com o JSON, sem texto adicional."""


# ─────────────────────────────────────────────────────────────────────────────
# Schemas internos
# ─────────────────────────────────────────────────────────────────────────────


class LLMContext(BaseModel):
    """Contexto serializado enviado à LLM."""

    score: float
    flags_positivas: list[str]
    flags_negativas: list[str]
    tipo_fornecedor: str
    segmento: str
    nomes_documentos: list[str]
    status_acf_list: list[str]
    observacao_geral: str | None = None


class LLMDecision(BaseModel):
    """Saída estruturada esperada da LLM."""

    decisao: Literal["aprovado", "reprovado", "pendente"]
    justificativa: str = Field(max_length=500)
    confianca: float = Field(ge=0.0, le=1.0)


# ─────────────────────────────────────────────────────────────────────────────
# Validador LLM
# ─────────────────────────────────────────────────────────────────────────────

# Base URLs por provider (OpenAI-compat)
_BASE_URLS: dict[str, str] = {
    "openai":    "https://api.openai.com/v1",
    "groq":      "https://api.groq.com/openai/v1",
    "anthropic": "https://api.anthropic.com/v1",  # usa endpoint compat OpenAI
    "gemini":    "https://generativelanguage.googleapis.com/v1beta/openai",  # compat OpenAI
    # hsmart usa endpoint próprio — não listado aqui, tratado separadamente
}

# Modelos padrão por provider (pode ser sobrescrito via LLM_MODEL)
_DEFAULT_MODELS: dict[str, str] = {
    "openai":    "gpt-4o-mini",
    "groq":      "llama-3.3-70b-versatile",
    "anthropic": "claude-3-5-haiku-20241022",
    "gemini":    "gemini-2.0-flash",
}


class LLMValidator:
    """
    Realiza exatamente UMA chamada à LLM por análise de triagem.

    Instanciado no startup e compartilhado via app.state.llm_validator.
    O httpx.AsyncClient é injetado para reutilizar o pool de conexões global.
    """

    def __init__(self, settings: Settings) -> None:
        self._provider = settings.LLM_PROVIDER
        self._api_key = settings.LLM_API_KEY
        self._model = settings.LLM_MODEL or _DEFAULT_MODELS.get(settings.LLM_PROVIDER, "gpt-4o-mini")
        self._timeout = settings.LLM_TIMEOUT
        self._base_url = _BASE_URLS.get(settings.LLM_PROVIDER, settings.LLM_PROVIDER)
        self._hsmart_url = settings.HSMART_URL

    async def validate_once(
        self,
        ctx: LLMContext,
        client: httpx.AsyncClient,
    ) -> LLMDecision:
        """
        Chama a LLM UMA única vez e retorna decisão estruturada.

        Em caso de qualquer falha (timeout, JSON inválido, erro HTTP),
        retorna uma decisão conservadora sem propagar a exceção.
        """
        try:
            return await self._call(ctx, client)
        except Exception as exc:  # noqa: BLE001
            logger.warning("llm_validator.fallback reason=%s", repr(exc))
            return self._fallback(ctx.score)

    async def _call(self, ctx: LLMContext, client: httpx.AsyncClient) -> LLMDecision:
        if self._provider == "hsmart":
            return await self._call_hsmart(ctx, client)

        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user",   "content": self._build_prompt(ctx)},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
            "max_tokens": 300,
        }

        response = await client.post(
            f"{self._base_url}/chat/completions",
            json=payload,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            timeout=self._timeout,
        )
        response.raise_for_status()

        raw_content = response.json()["choices"][0]["message"]["content"]
        return LLMDecision.model_validate(json.loads(raw_content))

    async def _call_hsmart(self, ctx: LLMContext, client: httpx.AsyncClient) -> LLMDecision:
        """
        Chama o hsmart via POST /query com prompt combinado (system + user).
        O hsmart retorna {"response": str, "cached": bool, ...} onde response
        pode conter JSON puro ou JSON embrulhado em fences markdown.
        """
        question = f"{_SYSTEM_PROMPT}\n\n{self._build_prompt(ctx)}"

        response = await client.post(
            f"{self._hsmart_url}/query",
            json={"question": question},
            headers={"Content-Type": "application/json"},
            timeout=self._timeout,
        )
        response.raise_for_status()

        raw_text = response.json().get("response", "")
        cleaned = self._strip_markdown_fences(raw_text)
        decision = LLMDecision.model_validate(json.loads(cleaned))

        # hsmart pode retornar justificativa vazia — gera texto mínimo informativo
        if not decision.justificativa:
            decision = LLMDecision(
                decisao=decision.decisao,
                confianca=decision.confianca,
                justificativa=(
                    f"hsmart: decisão '{decision.decisao}' "
                    f"(confiança {decision.confianca:.0%})"
                ),
            )
        return decision

    @staticmethod
    def _strip_markdown_fences(text: str) -> str:
        """Remove ```json ... ``` ou ``` ... ``` em torno do JSON, se presentes."""
        text = text.strip()
        match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
        if match:
            return match.group(1).strip()
        return text

    @staticmethod
    def _build_prompt(ctx: LLMContext) -> str:
        docs_resumo = "\n".join(
            f"  - {nome}: {status}"
            for nome, status in zip(ctx.nomes_documentos, ctx.status_acf_list, strict=False)
        )
        flags_pos = ", ".join(ctx.flags_positivas) if ctx.flags_positivas else "nenhuma"
        flags_neg = ", ".join(ctx.flags_negativas) if ctx.flags_negativas else "nenhuma"
        obs = ctx.observacao_geral or "sem observação"

        return (
            f"Contexto de triagem documental:\n"
            f"- Score calculado pelo motor regex: {ctx.score}/100\n"
            f"- Tipo de fornecedor: {ctx.tipo_fornecedor}\n"
            f"- Segmento contratual: {ctx.segmento}\n"
            f"- Indicadores positivos encontrados: {flags_pos}\n"
            f"- Indicadores negativos encontrados: {flags_neg}\n"
            f"- Documentos analisados:\n{docs_resumo}\n"
            f"- Observação geral do analista: {obs}\n\n"
            f"Com base nesses dados, qual sua decisão sobre a triagem documental?"
        )

    @staticmethod
    def _fallback(score: float) -> LLMDecision:
        """Decisão conservadora quando a LLM não está disponível."""
        if score > 50.0:
            decisao: Literal["aprovado", "reprovado", "pendente"] = "pendente"
            justificativa = "Análise automática incompleta — serviço LLM indisponível, requer revisão manual."
        else:
            decisao = "reprovado"
            justificativa = "Score insuficiente e serviço LLM indisponível — requer revisão manual."

        return LLMDecision(decisao=decisao, justificativa=justificativa, confianca=0.0)
