from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import ORJSONResponse

from app.schemas.checklist import ChecklistValidateRequest, ChecklistValidationResult
from app.services.checklist_service import ChecklistService

router = APIRouter(prefix="/checklist", tags=["checklist"])

# Singleton stateless — sem estado mutável
_service = ChecklistService()


@router.post(
    "/validate",
    response_model=ChecklistValidationResult,
    response_class=ORJSONResponse,
    summary="Valida a completude e conformidade do checklist de uma solicitação",
)
async def validate_checklist(
    body: ChecklistValidateRequest,
) -> ORJSONResponse:
    result = _service.validate(body)
    return ORJSONResponse(content=result.model_dump())
