"""Atomic owner-scoped submission on transaction-capable MongoDB."""
from datetime import datetime, timezone
from uuid import UUID, uuid4
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern
from src.core.exceptions import DocumentNotFound, IngestionConflict
from src.core.tenancy import TenantContext
from src.domain.jobs import IngestionJob, JobStatus
from src.infrastructure.mongodb.outbox_repository import OutboxRepository


def _scope(context: TenantContext, identifier: UUID) -> dict:
    if not isinstance(context, TenantContext) or not isinstance(identifier, UUID):
        raise TypeError("Verified context and UUID required")
    return {"tenant_id": context.tenant_id, "requested_by": context.user_id}


def _job(record: dict | None) -> IngestionJob | None:
    return None if record is None else IngestionJob.model_validate({
        key: value for key, value in record.items() if key != "_id"
    })


class JobRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self.database = database
        self.jobs = database["jobs"]
        self.documents = database["documents"]
        self.outbox = OutboxRepository(database)

    async def get(self, context: TenantContext, job_id: UUID) -> IngestionJob | None:
        return _job(await self.jobs.find_one({**_scope(context, job_id), "job_id": job_id}))

    async def submit(self, context: TenantContext, document_id: UUID) -> IngestionJob:
        scope = {**_scope(context, document_id), "document_id": document_id}
        document_scope = {
            "tenant_id": context.tenant_id, "uploaded_by": context.user_id,
            "document_id": document_id,
            "status": {"$nin": ["uploading", "deleting", "deleted"]},
        }
        now = datetime.now(timezone.utc)
        # BSON dates have millisecond precision; keep initial/replayed responses identical.
        now = now.replace(microsecond=(now.microsecond // 1000) * 1000)
        job = IngestionJob(
            job_id=uuid4(), document_id=document_id, tenant_id=context.tenant_id,
            requested_by=context.user_id, status=JobStatus.QUEUED,
            created_at=now, updated_at=now,
        )

        async def create(session):
            document = await self.documents.find_one(document_scope, session=session)
            if document is None:
                raise DocumentNotFound()
            existing = await self.jobs.find_one(scope, session=session)
            if existing is not None:
                return _job(existing)
            if document["status"] != "pending":
                raise IngestionConflict()
            # Write guard conflicts with concurrent deletion/state changes.
            guarded = await self.documents.find_one_and_update(
                {**document_scope, "status": "pending"},
                {"$set": {"updated_at": now}},
                return_document=ReturnDocument.AFTER, session=session,
            )
            if guarded is None:
                raise IngestionConflict()
            await self.jobs.insert_one(job.model_dump(), session=session)
            await self.outbox.insert(job, session=session)
            return job

        try:
            async with self.database.client.start_session() as session:
                return await session.with_transaction(
                    create, read_concern=ReadConcern("snapshot"),
                    write_concern=WriteConcern("majority"),
                )
        except DuplicateKeyError:
            # Concurrent first submissions may race on the unique document key.
            if await self.documents.find_one(document_scope) is not None:
                existing = await self.jobs.find_one(scope)
                if existing is not None:
                    return _job(existing)
            raise
