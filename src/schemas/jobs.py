"""Public job state excludes ownership and dispatch details."""
from uuid import UUID
from pydantic import AwareDatetime, BaseModel, ConfigDict
from src.domain.jobs import JobStatus


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    job_id: UUID
    document_id: UUID
    status: JobStatus
    created_at: AwareDatetime
    updated_at: AwareDatetime
