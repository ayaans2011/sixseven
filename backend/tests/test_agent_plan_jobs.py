import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from bson import ObjectId
from fastapi import HTTPException
import pytest

from routes import ai_builder
from services import agent_plan_worker


class FakeCollection:
    def __init__(self, document=None):
        self.document = document
        self.inserted = []
        self.updates = []

    async def insert_one(self, document):
        self.inserted.append(document)
        return SimpleNamespace(inserted_id=ObjectId())

    async def find_one(self, query=None, *_args, **_kwargs):
        if not self.document:
            return None
        query = query or {}
        for key in ("_id", "user_id", "status"):
            if key in query and self.document.get(key) != query[key]:
                return None
        return self.document

    async def update_one(self, query, update, *_args, **_kwargs):
        self.updates.append((query, update))
        if self.document and self.document.get("_id") == query.get("_id"):
            self.document.update(update.get("$set", {}))
        return SimpleNamespace(modified_count=1)


class FakeDatabase:
    def __init__(self, job=None):
        self.ai_plan_jobs = FakeCollection(job)


def test_plan_route_queues_without_calling_provider(monkeypatch):
    db = FakeDatabase()
    monkeypatch.setattr(ai_builder, "get_db", lambda: db)

    async def reserve(*_args, **_kwargs):
        return "plan-operation"

    async def balance(*_args, **_kwargs):
        return 42_000

    monkeypatch.setattr(ai_builder, "_reserve_ai_credits", reserve)
    monkeypatch.setattr(ai_builder, "get_balance_milli", balance)

    result = asyncio.run(ai_builder.plan_agent_project(
        ai_builder.AgentPlanIn(prompt="Create a responsive student portal with course management."),
        {"id": "user-1"},
    ))

    assert result["status"] == "queued"
    assert result["job_id"]
    assert db.ai_plan_jobs.inserted[0]["status"] == "queued"
    assert db.ai_plan_jobs.inserted[0]["credit_operation_id"] == "plan-operation"


def test_plan_job_status_is_owner_scoped(monkeypatch):
    job_id = ObjectId()
    db = FakeDatabase({
        "_id": job_id, "user_id": "user-1", "status": "completed",
        "stage": "completed", "message": "Ready",
        "plan": {"summary": "A plan", "steps": []},
    })
    monkeypatch.setattr(ai_builder, "get_db", lambda: db)

    result = asyncio.run(ai_builder.get_agent_plan_job(str(job_id), {"id": "user-1"}))
    assert result["status"] == "completed"
    assert result["plan"]["summary"] == "A plan"

    with pytest.raises(HTTPException) as exc:
        asyncio.run(ai_builder.get_agent_plan_job(str(job_id), {"id": "other-user"}))
    assert exc.value.status_code == 404


def test_plan_worker_completes_job_in_background(monkeypatch):
    job_id = ObjectId()
    job = {"_id": job_id, "user_id": "user-1", "prompt": "Build a student portal"}
    db = FakeDatabase(job)
    plan = {"summary": "Build a portal", "steps": [{"title": "UI"}]}

    monkeypatch.setattr(agent_plan_worker, "create_agent_plan", lambda _prompt: plan)
    async def audit_noop(*_args, **_kwargs): return None
    monkeypatch.setattr("security.audit_log", audit_noop)

    result = asyncio.run(agent_plan_worker.process_claimed_plan_job(db, job))

    assert result == "completed"
    assert job["status"] == "completed"
    assert job["plan"] == plan
    assert job["stage"] == "completed"


def test_plan_worker_refunds_credits_on_provider_failure(monkeypatch):
    job_id = ObjectId()
    job = {
        "_id": job_id, "user_id": "user-1", "prompt": "Build a student portal",
        "credit_operation_id": "plan-operation", "credit_cost_milli": 1000,
    }
    db = FakeDatabase(job)
    refunded = []

    def fail(_prompt):
        raise HTTPException(status_code=504, detail="AI planning timed out.")

    async def refund(*args):
        refunded.append(args)

    monkeypatch.setattr(agent_plan_worker, "create_agent_plan", fail)
    monkeypatch.setattr(agent_plan_worker, "refund_credits", refund)

    result = asyncio.run(agent_plan_worker.process_claimed_plan_job(db, job))

    assert result == "failed"
    assert job["status"] == "failed"
    assert job["error_code"] == "planning_timeout"
    assert refunded == [("user-1", 1000, "plan-operation", "AI project planning failed")]


def test_async_planning_routes_and_worker_are_registered():
    from routes.ai_builder import router

    paths = {route.path for route in router.routes}
    assert "/api/ai/agent/plan" in paths
    assert "/api/ai/agent/plan/{job_id}" in paths
    assert callable(agent_plan_worker.run_agent_plan_worker)
