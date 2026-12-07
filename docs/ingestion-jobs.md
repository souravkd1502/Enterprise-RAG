# Ingestion submission and job tracking

After uploading a PDF, use its `document_id` with the same workspace access token:

1. `POST /documents/{document_id}/ingestion` (no request body) returns **202**,
   a job with `status: queued`, and a `Location: /jobs/{job_id}` header.
2. `GET /jobs/{job_id}` returns the persisted job state.

Both endpoints require active tenant membership. Submission is limited to the
document uploader; job lookup is limited to its requester in that tenant.
Foreign and other-user resources return the same **404** as missing resources.
Ineligible documents without a job return **409**; storage failures return a safe **503**.

Submission commits a job and a pending `ingestion.requested` outbox event in one
MongoDB transaction with majority write concern. A replica set or sharded cluster
with transaction support is required; local Compose already uses a replica set.
Standalone MongoDB cannot accept submissions. Required unique indexes are created
at API startup; restart the API after upgrading.

There is one initial ingestion job per tenant/document. Repeated or concurrent
submissions return that job, including after an ambiguous client timeout.
Reindexing, explicit retries of terminal jobs and document versions are future scope.
The submission transaction checks a visible uploaded document and writes a state
guard so concurrent lifecycle changes cannot silently race acceptance.

`queued` currently means durably accepted for future dispatch. RabbitMQ dispatch,
workers, progress updates, parsing, embeddings and indexing are not implemented
in this milestone. Jobs remain queued until that next milestone is added.
Uploads do not automatically submit jobs.

Run unit tests with `.venv/Scripts/python.exe -m unittest discover -s tests/unit`.
Set `TEST_MONGODB_URI` to a disposable local replica-set connection and run
`.venv/Scripts/python.exe -m unittest discover -s tests/integration -p test_ingestion_jobs.py`
for concurrent submission, persistence, isolation and rollback checks. These tests
create and remove only randomly named `rag_test_*` databases.
