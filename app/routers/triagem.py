from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import ORJSONResponse

from app.schemas.triagem import TriagemAnalyzeRequest, TriagemAnalysisResult
from app.services.triagem_service import TriagemService

router = APIRouter(prefix="/triagem", tags=["triagem"])


@router.post(
    "/analyze",
    response_model=TriagemAnalysisResult,
    response_class=ORJSONResponse,
    summary="Analisa qualidade documental via regex ponderado + LLM (zona cinza)",
)
async def analyze_triagem(
    body: TriagemAnalyzeRequest,
    request: Request,
) -> ORJSONResponse:
    service: TriagemService = request.app.state.triagem_service
    http_client = request.app.state.http_client

    result = await service.analyze(body, http_client)
    return ORJSONResponse(content=result.model_dump())
