"""Opt-in transaction tests against disposable MongoDB test databases."""
import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4
from pymongo import AsyncMongoClient
from pymongo.errors import OperationFailure
from src.core.exceptions import DocumentNotFound
from src.core.tenancy import TenantContext
from src.domain.documents import DocumentMetadata
from src.infrastructure.mongodb.document_repository import DocumentRepository
from src.infrastructure.mongodb.job_repository import JobRepository
from src.infrastructure.mongodb.indexes import ensure_document_indexes, ensure_job_indexes


@unittest.skipUnless(os.environ.get("TEST_MONGODB_URI"), "Set TEST_MONGODB_URI for live transaction tests")
class IngestionJobIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncMongoClient(os.environ["TEST_MONGODB_URI"],
            uuidRepresentation="standard", tz_aware=True, timeoutMS=10000)
        self.addAsyncCleanup(self.client.close)
        name = "rag_test_" + uuid4().hex
        self.database = self.client[name]
        self.addAsyncCleanup(self.client.drop_database, name)
        await ensure_document_indexes(self.database)
        await ensure_job_indexes(self.database)
        self.context = TenantContext("tenant-a", "user-a")
        self.document = await DocumentRepository(self.database).create(self.context,
            DocumentMetadata(filename="test.pdf", media_type="application/pdf", size_bytes=20))
        self.repository = JobRepository(self.database)

    async def test_concurrent_submission_restart_and_isolation(self):
        jobs = await asyncio.gather(*[
            self.repository.submit(self.context, self.document.document_id) for _ in range(5)
        ])
        self.assertEqual(len({job.job_id for job in jobs}), 1)
        self.assertEqual(await self.database.jobs.count_documents({}), 1)
        self.assertEqual(await self.database.outbox.count_documents({}), 1)
        fresh = JobRepository(self.database)
        self.assertEqual(await fresh.get(self.context, jobs[0].job_id), jobs[0])
        for context in (TenantContext("tenant-b", "user-a"), TenantContext("tenant-a", "user-b")):
            self.assertIsNone(await fresh.get(context, jobs[0].job_id))
            with self.assertRaises(DocumentNotFound):
                await fresh.submit(context, self.document.document_id)

    async def test_outbox_failure_rolls_back_job_and_allows_retry(self):
        with patch.object(self.repository.outbox, "insert", new=AsyncMock(side_effect=OperationFailure("injected"))):
            with self.assertRaises(OperationFailure):
                await self.repository.submit(self.context, self.document.document_id)
        self.assertEqual(await self.database.jobs.count_documents({}), 0)
        self.assertEqual(await self.database.outbox.count_documents({}), 0)
        await self.repository.submit(self.context, self.document.document_id)
        self.assertEqual(await self.database.jobs.count_documents({}), 1)
        self.assertEqual(await self.database.outbox.count_documents({}), 1)
