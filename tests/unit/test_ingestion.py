"""Submission atomicity boundaries, authorization, and HTTP contract."""
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
from pymongo.errors import ConnectionFailure, DuplicateKeyError
from src.api.main import app
from src.api.dependencies import get_ingestion_service, get_tenant_context
from src.core.exceptions import DocumentNotFound, IngestionConflict
from src.core.tenancy import TenantContext
from src.domain.jobs import IngestionJob, JobStatus
from src.infrastructure.mongodb.job_repository import JobRepository
from src.services.ingestion_service import IngestionService


class JobRepositoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.database = MagicMock()
        self.collections = {name: MagicMock() for name in ("jobs", "documents", "outbox")}
        self.database.__getitem__.side_effect = self.collections.__getitem__
        for collection in self.collections.values():
            collection.find_one = AsyncMock(return_value=None)
            collection.insert_one = AsyncMock()
        self.documents = self.collections["documents"]
        self.documents.find_one.return_value = {"status": "pending"}
        self.documents.find_one_and_update = AsyncMock(return_value={"status": "pending"})
        self.session = MagicMock()
        async def transact(callback, **kwargs):
            return await callback(self.session)
        self.session.with_transaction = AsyncMock(side_effect=transact)
        self.database.client.start_session.return_value.__aenter__ = AsyncMock(return_value=self.session)
        self.repository = JobRepository(self.database)
        self.context = TenantContext("tenant-a", "user-a")
        self.document_id = uuid4()

    async def test_job_and_intent_share_transaction_and_identity(self):
        job = await self.repository.submit(self.context, self.document_id)
        stored = self.collections["jobs"].insert_one.await_args
        intent = self.collections["outbox"].insert_one.await_args
        self.assertEqual(stored.args[0]["job_id"], intent.args[0]["job_id"])
        self.assertEqual(intent.args[0]["status"], "pending")
        self.assertEqual(job.requested_by, self.context.user_id)
        self.assertEqual(stored.kwargs["session"], self.session)
        self.assertEqual(intent.kwargs["session"], self.session)
        query = self.documents.find_one.await_args.args[0]
        self.assertEqual(query["tenant_id"], "tenant-a")
        self.assertEqual(query["uploaded_by"], "user-a")

    async def test_duplicate_returns_existing_without_new_intent(self):
        first = await self.repository.submit(self.context, self.document_id)
        self.collections["jobs"].find_one.return_value = first.model_dump()
        second = await self.repository.submit(self.context, self.document_id)
        self.assertEqual(first.job_id, second.job_id)
        self.collections["jobs"].insert_one.assert_awaited_once()
        self.collections["outbox"].insert_one.assert_awaited_once()

    async def test_missing_or_ineligible_document_never_creates_job(self):
        self.documents.find_one.return_value = None
        with self.assertRaises(DocumentNotFound):
            await self.repository.submit(self.context, self.document_id)
        self.documents.find_one.return_value = {"status": "failed"}
        with self.assertRaises(IngestionConflict):
            await self.repository.submit(self.context, self.document_id)
        self.collections["jobs"].insert_one.assert_not_awaited()

    async def test_concurrent_duplicate_recovers_winning_job(self):
        first = await self.repository.submit(self.context, self.document_id)
        self.session.with_transaction.side_effect = DuplicateKeyError("race")
        self.collections["jobs"].find_one.return_value = first.model_dump()
        self.assertEqual(await self.repository.submit(self.context, self.document_id), first)

    async def test_status_scope_and_invalid_identifiers(self):
        job_id = uuid4()
        await self.repository.get(self.context, job_id)
        self.assertEqual(self.collections["jobs"].find_one.await_args.args[0], {
            "tenant_id": "tenant-a", "requested_by": "user-a", "job_id": job_id,
        })
        with self.assertRaises(TypeError):
            await self.repository.submit(self.context, {"$ne": None})


class IngestionHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.context = TenantContext("tenant-a", "user-a")
        self.repository = MagicMock(submit=AsyncMock(), get=AsyncMock())
        self.service = IngestionService(self.repository)
        now = datetime.now(timezone.utc)
        self.job = IngestionJob(job_id=uuid4(), document_id=uuid4(), tenant_id="tenant-a",
            requested_by="user-a", status=JobStatus.QUEUED, created_at=now, updated_at=now)
        self.repository.submit.return_value = self.job
        self.repository.get.return_value = self.job
        self.overrides = dict(app.dependency_overrides)
        app.dependency_overrides[get_tenant_context] = lambda: self.context
        app.dependency_overrides[get_ingestion_service] = lambda: self.service
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    async def asyncTearDown(self):
        await self.http.aclose()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(self.overrides)

    async def test_submission_and_status_contract(self):
        response = await self.http.post(f"/documents/{self.job.document_id}/ingestion")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.headers["location"], f"/jobs/{self.job.job_id}")
        self.assertNotIn("tenant_id", response.json())
        response = await self.http.get(response.headers["location"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "queued")

    async def test_foreign_tenant_and_same_tenant_other_user_hidden(self):
        for context in (TenantContext("tenant-b", "user-a"), TenantContext("tenant-a", "user-b")):
            self.context = context
            response = await self.http.get(f"/jobs/{self.job.job_id}")
            self.assertEqual(response.status_code, 404)

    async def test_safe_storage_failure(self):
        self.repository.submit.side_effect = ConnectionFailure("secret-uri")
        response = await self.http.post(f"/documents/{self.job.document_id}/ingestion")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret", response.text)

    async def test_missing_documents_and_invalid_identifiers(self):
        self.repository.submit.side_effect = DocumentNotFound()
        response = await self.http.post(f"/documents/{uuid4()}/ingestion")
        self.assertEqual(response.status_code, 404)
        self.assertEqual((await self.http.get("/jobs/not-a-uuid")).status_code, 422)

    async def test_authentication_required(self):
        del app.dependency_overrides[get_tenant_context]
        app.state.token_verifier = MagicMock()
        try:
            self.assertEqual((await self.http.get(f"/jobs/{uuid4()}")).status_code, 401)
            self.assertEqual((await self.http.post(f"/documents/{uuid4()}/ingestion")).status_code, 401)
        finally:
            del app.state.token_verifier
