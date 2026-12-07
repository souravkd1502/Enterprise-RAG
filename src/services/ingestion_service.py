"""Owner-only submission and status with safe storage failures."""
import logging
from uuid import UUID
from pymongo.errors import PyMongoError
from src.core.exceptions import IngestionUnavailable, JobNotFound
from src.core.tenancy import TenantContext
from src.domain.jobs import IngestionJob
from src.infrastructure.mongodb.job_repository import JobRepository

logger = logging.getLogger(__name__)


class IngestionService:
    def __init__(self, repository: JobRepository) -> None:
        self._repository = repository

    async def submit(self, context: TenantContext, document_id: UUID) -> IngestionJob:
        try:
            return await self._repository.submit(context, document_id)
        except PyMongoError:
            logger.error("Ingestion submission storage failed")
            raise IngestionUnavailable() from None

    async def get(self, context: TenantContext, job_id: UUID) -> IngestionJob:
        try:
            job = await self._repository.get(context, job_id)
        except PyMongoError:
            logger.error("Ingestion status storage failed")
            raise IngestionUnavailable() from None
        if job is None or job.tenant_id != context.tenant_id or job.requested_by != context.user_id:
            raise JobNotFound()
        return job
