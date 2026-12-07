"""Durable ingestion state, independent of queue delivery."""
from enum import StrEnum
from uuid import UUID
from pydantic import AwareDatetime, BaseModel, ConfigDict


class JobStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class IngestionJob(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    job_id: UUID
    document_id: UUID
    tenant_id: str
    requested_by: str
    status: JobStatus
    created_at: AwareDatetime
    updated_at: AwareDatetime
