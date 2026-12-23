import asyncio
from types import SimpleNamespace

from bson import ObjectId
from fastapi import HTTPException
import pytest

from routes import ai_builder
from services import daytona_browser_worker


class FakeCollection:
    def __init__(self, document=None, count=0):
        self.document = document
        self.count = count
        self.inserted = []

    async def find_one(self, query=None, *_args, **_kwargs):
        if not self.document:
            return None
        if any(self.document.get(key) != value for key, value in (query or {}).items()):
            return None
        return self.document

    async def count_documents(self, _query):
        return self.count

    async def insert_one(self, document):
        self.inserted.append(document)
        if self.document is None:
            self.document = document
        return SimpleNamespace(inserted_id=document.get("_id", ObjectId()))

    async def update_one(self, query, update, *_args, **_kwargs):
        if self.document and self.document.get("_id") == query.get("_id"):
            self.document.update(update.get("$set", {}))
        return SimpleNamespace(modified_count=1)


class FakeDatabase:
    def __init__(self, project=None, job=None, run_count=0, job_count=0):
        self.ai_projects = FakeCollection(project)
        self.ai_daytona_browser_jobs = FakeCollection(job, job_count)
        self.ai_daytona_browser_runs = FakeCollection(count=run_count)


def test_browser_test_route_queues_job_without_running_daytona(monkeypatch):
    project_id = ObjectId()
    db = FakeDatabase({
        "_id": project_id, "user_id": "user-1", "project_type": "multi_file",
        "preview_sandbox_id": "sandbox-1", "title": "Sample",
    })
    monkeypatch.setattr(ai_builder, "get_db", lambda: db)

    async def reserve(*_args, **_kwargs):
        return "browser-operation"

    monkeypatch.setattr(ai_builder, "_reserve_ai_credits", reserve)

    result = asyncio.run(ai_builder.run_agent_project_browser_test(
        str(project_id), {"id": "user-1"},
    ))

    assert result["status"] == "queued"
    assert result["job_id"] == str(db.ai_daytona_browser_jobs.inserted[0]["_id"])
    assert db.ai_daytona_browser_jobs.inserted[0]["credit_operation_id"] == "browser-operation"
    assert db.ai_daytona_browser_jobs.inserted[0]["credit_cost_milli"] == ai_builder.BROWSER_TEST_COST


def test_browser_test_daily_limit_returns_429_with_reset_headers(monkeypatch):
    project_id = ObjectId()
    db = FakeDatabase({
        "_id": project_id, "user_id": "user-1", "project_type": "multi_file",
        "preview_sandbox_id": "sandbox-1", "title": "Sample",
    }, run_count=ai_builder.MAX_DAYTONA_BROWSER_TESTS_PER_DAY)
    monkeypatch.setattr(ai_builder, "get_db", lambda: db)

    async def unexpected_reserve(*_args, **_kwargs):
        raise AssertionError("Blocked tests must not reserve credits")

    monkeypatch.setattr(ai_builder, "_reserve_ai_credits", unexpected_reserve)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(ai_builder.run_agent_project_browser_test(
            str(project_id), {"id": "user-1"},
        ))

    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"].isdigit()
    assert exc.value.headers["X-RateLimit-Reset"].isdigit()
    assert "Daily browser-test limit reached" in exc.value.detail


def test_browser_test_job_status_is_scoped_to_project_owner(monkeypatch):
    project_id = ObjectId()
    job_id = ObjectId()
    db = FakeDatabase(job={
        "_id": job_id, "project_id": str(project_id), "user_id": "user-1",
        "status": "completed", "report": {"status": "passed", "http_status": 200},
    })
    monkeypatch.setattr(ai_builder, "get_db", lambda: db)

    result = asyncio.run(ai_builder.get_agent_project_browser_test(
        str(project_id), str(job_id), {"id": "user-1"},
    ))
    assert result["status"] == "completed"
    assert result["report"]["status"] == "passed"

    with pytest.raises(HTTPException) as exc:
        asyncio.run(ai_builder.get_agent_project_browser_test(
            str(project_id), str(job_id), {"id": "another-user"},
        ))
    assert exc.value.status_code == 404


def test_browser_test_worker_persists_report(monkeypatch):
    job_id = ObjectId()
    project_id = str(ObjectId())
    db = FakeDatabase(job={"_id": job_id, "status": "queued"})
    report = {"status": "passed", "http_status": 200, "page_errors": []}
    monkeypatch.setattr(daytona_browser_worker, "run_daytona_browser_tests", lambda _sandbox: report)

    async def audit_noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(daytona_browser_worker, "audit_log", audit_noop)

    asyncio.run(daytona_browser_worker.process_claimed_browser_test(db, {
        "_id": job_id, "status": "running", "project_id": project_id,
        "title": "Sample", "sandbox_id": "sandbox-1", "user_id": "user-1",
        "user_email": None,
    }))

    assert db.ai_daytona_browser_jobs.document["status"] == "completed"
    assert db.ai_daytona_browser_jobs.document["report"]["http_status"] == 200
    assert db.ai_daytona_browser_runs.inserted[0]["project_id"] == project_id


def test_browser_test_worker_refunds_and_persists_failure(monkeypatch):
    job_id = ObjectId()
    project_id = str(ObjectId())
    db = FakeDatabase(job={"_id": job_id, "status": "queued"})
    refunded = []

    def fail(_sandbox):
        raise daytona_browser_worker.DaytonaPreviewError("Chromium installation failed.")

    async def refund(*args):
        refunded.append(args)

    monkeypatch.setattr(daytona_browser_worker, "run_daytona_browser_tests", fail)
    monkeypatch.setattr(daytona_browser_worker, "refund_credits", refund)

    asyncio.run(daytona_browser_worker.process_claimed_browser_test(db, {
        "_id": job_id, "status": "running", "project_id": project_id,
        "title": "Sample", "sandbox_id": "sandbox-1", "user_id": "user-1",
        "credit_operation_id": "browser-operation", "credit_cost_milli": 400,
    }))

    assert db.ai_daytona_browser_jobs.document["status"] == "failed"
    assert "Chromium installation failed" in db.ai_daytona_browser_jobs.document["failure_reason"]
    assert refunded == [("user-1", 400, "browser-operation", "Browser test failed")]


def test_browser_test_routes_are_registered():
    paths = {route.path for route in ai_builder.router.routes}
    assert "/api/ai/projects/{project_id}/browser-test" in paths
    assert "/api/ai/projects/{project_id}/browser-test/{job_id}" in paths
    assert callable(daytona_browser_worker.run_daytona_browser_test_worker)
