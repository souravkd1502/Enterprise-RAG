"""Authenticated ingestion submission and owner-scoped status."""
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Depends, Response
from src.api.dependencies import get_ingestion_service, get_tenant_context
from src.core.tenancy import TenantContext
from src.schemas.jobs import JobResponse
from src.services.ingestion_service import IngestionService

router = APIRouter(tags=["ingestion"])
Tenant = Annotated[TenantContext, Depends(get_tenant_context)]
Service = Annotated[IngestionService, Depends(get_ingestion_service)]


@router.post("/documents/{document_id}/ingestion", response_model=JobResponse, status_code=202)
async def submit_ingestion(document_id: UUID, context: Tenant, service: Service, response: Response):
    """Persist dispatch intent; repeat submissions return the existing job."""
    job = await service.submit(context, document_id)
    response.headers["Location"] = f"/jobs/{job.job_id}"
    response.headers["Cache-Control"] = "no-store"
    return job


@router.get("/jobs/{job_id}", response_model=JobResponse)
async def get_job(job_id: UUID, context: Tenant, service: Service, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.get(context, job_id)
