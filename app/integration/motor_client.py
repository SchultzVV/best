"""
MotorTriagemClient — cliente HTTP para integrar o backend/ do MVP com o motor best/.

COMO USAR NO BACKEND (backend/app/main.py):

    from app.integration.motor_client import MotorTriagemClient

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        http_client = httpx.AsyncClient(timeout=httpx.Timeout(15.0))
        app.state.motor_triagem = MotorTriagemClient(
            base_url=settings.MOTOR_TRIAGEM_URL,   # ex: "http://motor-triagem:8001"
            api_key=settings.MOTOR_TRIAGEM_API_KEY,
            http_client=http_client,
        )
        yield
        await http_client.aclose()

VARIÁVEIS DE AMBIENTE necessárias no backend/:
    MOTOR_TRIAGEM_URL=http://motor-triagem:8001
    MOTOR_TRIAGEM_API_KEY=<mesma chave configurada no best/.env>

DEGRADAÇÃO GRACIOSA:
    Ambos os métodos retornam None quando o motor não está disponível.
    O backend/ deve tratar None como "análise indisponível" e prosseguir sem bloquear o fluxo.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class MotorTriagemClient:
    """
    Wrapper assíncrono sobre as rotas do microserviço motor-triagem (best/).

    Instanciado uma vez no startup do backend/ e compartilhado via app.state.
    Reutiliza o httpx.AsyncClient já existente para não criar pool extra.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        http_client: httpx.AsyncClient,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._api_key = api_key
        self._client = http_client

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "X-API-Key": self._api_key,
            "Content-Type": "application/json",
        }

    # ── Checklist ─────────────────────────────────────────────────────────────

    async def validate_checklist(
        self,
        solicitacao_id: str,
        tipo_fornecedor: str,
        segmento: str,
        itens: list[dict[str, Any]],
        compartilha_dados_pessoais: bool = False,
        alocacao_mao_obra: bool = False,
    ) -> dict[str, Any] | None:
        """
        Chama POST /checklist/validate e retorna o resultado estruturado.

        Retorno esperado (quando disponível):
        {
            "aprovado": bool,
            "score_completude": float,        # 0.0 – 100.0
            "total_itens": int,
            "itens_completos": int,
            "bloqueadores": [...],            # lista de itens bloqueadores
            "alertas": [...],                 # alertas LGPD, mão-de-obra, camada
            "pode_avancar": bool
        }

        Retorna None se o motor estiver indisponível — o backend/ deve
        tratar como ausência de análise, não como erro fatal.
        """
        payload: dict[str, Any] = {
            "solicitacao_id": solicitacao_id,
            "tipo_fornecedor": tipo_fornecedor,
            "segmento": segmento,
            "compartilha_dados_pessoais": compartilha_dados_pessoais,
            "alocacao_mao_obra": alocacao_mao_obra,
            "itens": itens,
        }
        return await self._post("/checklist/validate", payload)

    # ── Triagem ───────────────────────────────────────────────────────────────

    async def analyze_triagem(
        self,
        solicitacao_id: str,
        tipo_fornecedor: str,
        segmento: str,
        documentos: list[dict[str, Any]],
        compartilha_dados_pessoais: bool = False,
        alocacao_mao_obra: bool = False,
        observacao_geral: str | None = None,
    ) -> dict[str, Any] | None:
        """
        Chama POST /triagem/analyze e retorna o parecer do motor + Gemini.

        Retorno esperado (quando disponível):
        {
            "decisao": "aprovado" | "reprovado" | "pendente",
            "score": float,                   # 0.0 – 100.0
            "via_llm": bool,                  # True quando Gemini foi consultado
            "confianca": float,               # 0.0 – 1.0
            "justificativa": str,             # Parecer do motor ou do Gemini
            "flags_positivas": [...],
            "flags_negativas": [...],
            "documentos_criticos": [...],
            "recomendacoes": [...]            # ações sugeridas para o analista
        }

        Retorna None se o motor estiver indisponível.
        """
        payload: dict[str, Any] = {
            "solicitacao_id": solicitacao_id,
            "tipo_fornecedor": tipo_fornecedor,
            "segmento": segmento,
            "compartilha_dados_pessoais": compartilha_dados_pessoais,
            "alocacao_mao_obra": alocacao_mao_obra,
            "documentos": documentos,
        }
        if observacao_geral is not None:
            payload["observacao_geral"] = observacao_geral
        return await self._post("/triagem/analyze", payload)

    # ── Interno ───────────────────────────────────────────────────────────────

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        try:
            resp = await self._client.post(
                f"{self._base}{path}",
                json=payload,
                headers=self._headers,
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as exc:
            logger.warning(
                "motor_triagem.http_error path=%s status=%s",
                path,
                exc.response.status_code,
            )
            return None
        except Exception as exc:
            logger.warning("motor_triagem.unavailable path=%s reason=%s", path, repr(exc))
            return None
