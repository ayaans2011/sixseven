import asyncio
from types import SimpleNamespace

from bson import ObjectId

from services import agent_generation_worker as worker


class FakeCollection:
    def __init__(self, document=None):
        self.document = document
        self.inserted = []
        self.updates = []

    async def find_one(self, query):
        if not self.document:
            return None
        if all(self.document.get(key) == value for key, value in query.items()):
            return self.document
        return None

    async def update_one(self, query, update):
        self.updates.append((query, update))
        if self.document and self.document.get("_id") == query.get("_id"):
            self.document.update(update.get("$set", {}))
        return SimpleNamespace(modified_count=1)

    async def insert_one(self, document):
        saved = dict(document)
        saved["_id"] = ObjectId()
        self.inserted.append(saved)
        return SimpleNamespace(inserted_id=saved["_id"])


class FakeDatabase:
    def __init__(self, project=None):
        self.ai_projects = FakeCollection(project)
        self.ai_generation_jobs = FakeCollection()


def make_job(**overrides):
    job = {
        "_id": ObjectId(),
        "user_id": "user-1",
        "prompt": "Build a small multi-page school portal",
        "title": "School Portal",
        "status": "running",
        "credit_operation_id": "reserve-1",
        "credit_cost_milli": 1200,
    }
    job.update(overrides)
    return job


def test_successful_generation_saves_complete_project_and_marks_job_completed(monkeypatch):
    db = FakeDatabase()
    job = make_job()
    usage_calls = []
    monkeypatch.setattr(
        worker, "generate_project_files",
        lambda *_args: ({"index.html": "<h1>Home</h1>", "about.html": "<h1>About</h1>"}, {"total_tokens": 42}, "mock", "test-model"),
    )
    async def record_usage(**kwargs):
        usage_calls.append(kwargs)
    monkeypatch.setattr("routes.ai_credits.record_ai_usage", record_usage)

    result = asyncio.run(worker.process_claimed_generation_job(db, job))

    assert result == "completed"
    assert len(db.ai_projects.inserted) == 1
    saved = db.ai_projects.inserted[0]
    assert saved["generation_job_id"] == job["_id"]
    assert set(saved["files"]) == {"index.html", "about.html"}
    final_update = db.ai_generation_jobs.updates[-1][1]["$set"]
    assert final_update["status"] == "completed"
    assert final_update["file_count"] == 2
    assert len(usage_calls) == 1


def test_existing_saved_project_completes_job_without_regenerating(monkeypatch):
    job = make_job()
    project = {
        "_id": ObjectId(),
        "user_id": job["user_id"],
        "generation_job_id": job["_id"],
        "files": {"index.html": "<h1>Already saved</h1>"},
    }
    db = FakeDatabase(project)
    def unexpected_generation(*_args):
        raise AssertionError("provider must not be called for an already-saved project")
    monkeypatch.setattr(worker, "generate_project_files", unexpected_generation)

    result = asyncio.run(worker.process_claimed_generation_job(db, job))

    assert result == "completed"
    assert not db.ai_projects.inserted
    final_update = db.ai_generation_jobs.updates[-1][1]["$set"]
    assert final_update["project_id"] == project["_id"]
    assert final_update["file_count"] == 1


def test_provider_failure_marks_job_failed_and_refunds_reserved_credits(monkeypatch):
    db = FakeDatabase()
    job = make_job()
    refunds = []
    def fail_generation(*_args):
        raise RuntimeError("provider temporarily unavailable")
    monkeypatch.setattr(worker, "generate_project_files", fail_generation)
    async def refund(*args):
        refunds.append(args)
    monkeypatch.setattr(worker, "refund_credits", refund)

    result = asyncio.run(worker.process_claimed_generation_job(db, job))

    assert result == "failed"
    assert refunds == [("user-1", 1200, "reserve-1", "Multi-file generation failed")]
    failed_update = db.ai_generation_jobs.updates[-1][1]["$set"]
    assert failed_update["status"] == "failed"
    assert failed_update["message"] == "The AI could not finish this project. Please try again."
    assert len(db.ai_projects.inserted) == 0


def test_provider_failure_persists_safe_diagnostic_code_and_refunds(monkeypatch):
    from fastapi import HTTPException

    db = FakeDatabase()
    job = make_job()
    refunds = []

    def fail_generation(*_args):
        raise HTTPException(
            status_code=429,
            detail="The AI provider is temporarily rate-limited. Please wait before retrying.",
        )

    monkeypatch.setattr(worker, "generate_project_files", fail_generation)

    async def refund(*args):
        refunds.append(args)

    monkeypatch.setattr(worker, "refund_credits", refund)
    result = asyncio.run(worker.process_claimed_generation_job(db, job))

    assert result == "failed"
    failed_update = db.ai_generation_jobs.updates[-1][1]["$set"]
    assert failed_update["error_code"] == "provider_rate_limited"
    assert failed_update["status"] == "failed"
    assert refunds



def test_generation_worker_persists_checkpoint_after_each_file(monkeypatch):
    db = FakeDatabase()
    job = make_job()
    async def record_usage(**kwargs):
        return None
    def generate(_prompt, _budget, _usage, existing_files, on_file_complete):
        on_file_complete("index.html", "<html>home</html>", {"index.html": "<html>home</html>"})
        on_file_complete("about.html", "<html>about</html>", {
            "index.html": "<html>home</html>", "about.html": "<html>about</html>"
        })
        return ({"index.html": "<html>home</html>", "about.html": "<html>about</html>"}, {"total_tokens": 2}, "mock", "test")
    monkeypatch.setattr(worker, "generate_project_files", generate)
    monkeypatch.setattr("routes.ai_credits.record_ai_usage", record_usage)
    result = asyncio.run(worker.process_claimed_generation_job(db, job))
    assert result == "completed"
    checkpoint_updates = [
        update["$set"] for _, update in db.ai_generation_jobs.updates
        if update.get("$set", {}).get("checkpoint_files")
    ]
    assert len(checkpoint_updates) == 2
    assert checkpoint_updates[-1]["completed_files"] == 2



def test_generation_worker_refreshes_lease_during_slow_provider_call(monkeypatch):
    import time

    db = FakeDatabase()
    job = make_job()
    monkeypatch.setattr(worker, "HEARTBEAT_SECONDS", 0.01)

    def slow_generation(*_args):
        time.sleep(0.06)
        return (
            {"index.html": "<html>done</html>"},
            {"total_tokens": 2},
            "mock",
            "test",
        )

    async def record_usage(**kwargs):
        return None

    monkeypatch.setattr(worker, "generate_project_files", slow_generation)
    monkeypatch.setattr("routes.ai_credits.record_ai_usage", record_usage)

    result = asyncio.run(worker.process_claimed_generation_job(db, job))

    assert result == "completed"
    heartbeats = [
        update["$set"]
        for _, update in db.ai_generation_jobs.updates
        if update.get("$set", {}).get("worker_heartbeat_at")
    ]
    assert heartbeats
    assert all("updated_at" in heartbeat for heartbeat in heartbeats)
