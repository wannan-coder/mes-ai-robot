from __future__ import annotations

from fastapi import APIRouter

from agents.support_diagnosis import SupportDiagnosisAgent
from models.support_diagnosis_models import DiagnosisResponse, SupportDiagnosisRequest

router = APIRouter(prefix="/api/support", tags=["support-diagnosis"])


@router.post("/diagnose", response_model=DiagnosisResponse)
async def diagnose(request: SupportDiagnosisRequest) -> DiagnosisResponse:
    return await SupportDiagnosisAgent().diagnose(request)
