"""Publication intents committed atomically with jobs; dispatch is future work."""
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.database import AsyncDatabase
from src.domain.jobs import IngestionJob


class OutboxRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self._collection = database["outbox"]

    async def insert(self, job: IngestionJob, *, session: AsyncClientSession) -> None:
        await self._collection.insert_one({
            "event_id": job.job_id, "event_type": "ingestion.requested",
            "schema_version": 1, "tenant_id": job.tenant_id,
            "job_id": job.job_id, "document_id": job.document_id,
            "status": "pending", "created_at": job.created_at,
        }, session=session)
