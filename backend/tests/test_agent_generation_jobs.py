import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from bson import ObjectId
import pytest

from routes import ai_builder


class FakeCollection:
    def __init__(self, count=0, document=None):
        self.count = count
        self.document = document
        self.inserted = []

    async def count_documents(self, *_args, **_kwargs):
        return self.count

    async def insert_one(self, document):
        self.inserted.append(document)
        return SimpleNamespace(inserted_id=ObjectId())

    async def find_one(self, query=None, *_args, **_kwargs):
        if not self.document:
            return None
        query = query or {}
        for key in ("user_id", "_id", "project_type"):
            if key in query and self.document.get(key) != query[key]:
                return None
        return self.document


class FakeDatabase:
    def __init__(self, job=None, project=None, project_count=0, job_count=0):
        self.ai_projects = FakeCollection(count=project_count, document=project)
        self.ai_generation_jobs = FakeCollection(count=job_count, document=job)


def test_agent_generation_returns_queued_job_without_calling_provider(monkeypatch):
    db = FakeDatabase()
    monkeypatch.setattr(ai_builder, "get_db", lambda: db)
    async def fake_reserve(*_args, **_kwargs): return "test-operation"
    async def fake_balance(*_args, **_kwargs): return 38_000
    monkeypatch.setattr(ai_builder, "_reserve_ai_credits", fake_reserve)
    monkeypatch.setattr(ai_builder, "get_balance_milli", fake_balance)
    result = asyncio.run(
        ai_builder.generate_agent_project(
            ai_builder.AgentGenerateIn(prompt="Create a responsive student management portal with login and dashboard."),
            {"id": "user-1", "email": "user@example.test"},
        )
    )
    assert result["status"] == "queued"
    assert result["job_id"]
    assert db.ai_generation_jobs.inserted[0]["status"] == "queued"
    assert db.ai_generation_jobs.inserted[0]["user_id"] == "user-1"


def test_agent_generation_job_is_owner_scoped(monkeypatch):
    job_id = ObjectId()
    job = {
        "_id": job_id,
        "user_id": "user-1",
        "status": "running",
        "stage": "generating",
        "message": "Generating files",
    }
    db = FakeDatabase(job=job)
    monkeypatch.setattr(ai_builder, "get_db", lambda: db)
    result = asyncio.run(ai_builder.get_agent_generation_job(str(job_id), {"id": "user-1"}))
    assert result["status"] == "running"
    assert result["stage"] == "generating"

    with pytest.raises(ai_builder.HTTPException) as exc:
        asyncio.run(ai_builder.get_agent_generation_job(str(job_id), {"id": "another-user"}))
    assert exc.value.status_code == 404


def test_agent_generation_job_returns_saved_project_when_completed(monkeypatch):
    job_id = ObjectId()
    project_id = ObjectId()
    job = {
        "_id": job_id,
        "user_id": "user-1",
        "status": "completed",
        "stage": "completed",
        "message": "Ready",
        "project_id": project_id,
    }
    project = {
        "_id": project_id,
        "user_id": "user-1",
        "title": "Student Portal",
        "prompt": "Create a student portal",
        "files": {"index.html": "<html></html>"},
        "created_at": datetime.now(timezone.utc).isoformat(),
        "project_type": "multi_file",
    }
    db = FakeDatabase(job=job, project=project)
    monkeypatch.setattr(ai_builder, "get_db", lambda: db)
    result = asyncio.run(ai_builder.get_agent_generation_job(str(job_id), {"id": "user-1"}))
    assert result["status"] == "completed"
    assert result["project"]["title"] == "Student Portal"
    assert result["project"]["file_count"] == 1

def test_autonomous_repair_job_routes_are_registered():
    from routes.ai_builder import router

    paths = {route.path: route for route in router.routes}
    assert "/api/ai/projects/{project_id}/autonomous-repair" in paths
    assert "/api/ai/autonomous-repair-jobs/{job_id}" in paths
    assert "/api/ai/autonomous-repair-jobs/{job_id}/cancel" in paths
    assert "/api/ai/projects/{project_id}/autonomous-repair-jobs/latest" in paths


def test_autonomous_repair_worker_module_imports():
    from services.autonomous_repair_worker import run_autonomous_repair_worker

    assert callable(run_autonomous_repair_worker)



def test_autonomous_repair_engine_accepts_job_id_for_progress_tracking():
    import inspect
    from routes.ai_builder import _execute_autonomous_repair

    assert "job_id" in inspect.signature(_execute_autonomous_repair).parameters


def test_autonomous_repair_worker_passes_job_id_to_engine():
    from pathlib import Path

    source = Path(__file__).resolve().parents[1].joinpath("services", "autonomous_repair_worker.py").read_text()
    assert "job_id=job_id" in source



def test_autonomous_repair_checks_cancellation_before_committing_files():
    from pathlib import Path

    source = Path(__file__).resolve().parents[1].joinpath("routes", "ai_builder.py").read_text()
    gate = source.index("commit_gate = await db.ai_autonomous_repair_jobs.update_one(")
    save = source.index('await db.ai_projects.update_one(', gate)
    assert gate < save
    assert '"cancel_requested": {"$ne": True}' in source[gate:save]
    assert '"stage": {"$ne": "saving"}' in source


def test_autonomous_repair_refunds_reserved_credits_when_cancelled_after_ai():
    from pathlib import Path

    source = Path(__file__).resolve().parents[1].joinpath("routes", "ai_builder.py").read_text()
    cancellation = source.index('Repair cancelled after the AI response.')
    refund = source.rfind('_refund_ai_credits(user, repair_cost, operation_id, "Autonomous AI repair cancelled")', 0, cancellation)
    assert refund >= 0


def test_failed_generation_job_exposes_safe_error_code_to_owner(monkeypatch):
    job_id = ObjectId()
    job = {
        "_id": job_id,
        "user_id": "user-1",
        "status": "failed",
        "stage": "failed",
        "message": "The AI response reached its output limit.",
        "error_code": "output_limit_reached",
    }
    db = FakeDatabase(job=job)
    monkeypatch.setattr(ai_builder, "get_db", lambda: db)

    result = asyncio.run(ai_builder.get_agent_generation_job(str(job_id), {"id": "user-1"}))

    assert result["status"] == "failed"
    assert result["error_code"] == "output_limit_reached"
