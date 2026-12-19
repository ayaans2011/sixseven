import asyncio
from types import SimpleNamespace

import pytest

from routes import ai_builder


class FakeCollection:
    def __init__(self, document=None, count=0):
        self.document = document
        self.count = count
        self.inserted = []

    async def find_one(self, *_args, **_kwargs):
        return self.document

    async def count_documents(self, *_args, **_kwargs):
        return self.count

    async def insert_one(self, document):
        self.inserted.append(document)
        return SimpleNamespace(inserted_id="revision-1")


class FakeDatabase:
    def __init__(self, project, revisions_count=0):
        self.ai_projects = FakeCollection(project)
        self.ai_revisions = FakeCollection(count=revisions_count)


def test_agent_revision_generates_proposal_from_existing_files(monkeypatch):
    project = {
        "_id": "0123456789abcdef01234567",
        "user_id": "user-1",
        "project_type": "multi_file",
        "prompt": "Create a small shop website with product cards.",
        "title": "Shop",
        "files": {"index.html": "<html><body>Shop</body></html>", "styles.css": "body { color: black; }"},
    }
    db = FakeDatabase(project)
    captured = {}

    monkeypatch.setattr(ai_builder, "get_db", lambda: db)
    async def fake_reserve(*_args, **_kwargs): return "test-operation"
    async def fake_refund(*_args, **_kwargs): return None
    monkeypatch.setattr(ai_builder, "_reserve_ai_credits", fake_reserve)
    monkeypatch.setattr(ai_builder, "_refund_ai_credits", fake_refund)

    def fake_generate(prompt, max_output_tokens=None, return_usage=False):
        captured["prompt"] = prompt
        files = {"index.html": "<html><body>Shop with pricing</body></html>"}
        if return_usage:
            return files, {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}, "test-provider", "test-model"
        return files

    monkeypatch.setattr(ai_builder, "generate_project_files", fake_generate)

    async def fake_audit(*_args, **_kwargs):
        return None

    monkeypatch.setattr(ai_builder, "audit_log", fake_audit)

    import routes.ai_credits as ai_credits
    async def fake_record_usage(*_args, **_kwargs): return None
    monkeypatch.setattr(ai_credits, "record_ai_usage", fake_record_usage)

    result = asyncio.run(
        ai_builder.revise_agent_project_files(
            "0123456789abcdef01234567",
            ai_builder.AgentReviseFilesIn(instruction="Add a pricing section and keep the existing navigation."),
            {"id": "user-1", "email": "test@example.test"},
        )
    )

    assert "Follow-up request: Add a pricing section" in captured["prompt"]
    assert "Current project files JSON" in captured["prompt"]
    assert result["status"] == "proposal_ready"
    assert result["file_count"] == 1
    assert db.ai_revisions.inserted[0]["kind"] == "agent_revision"


def test_agent_revision_rejects_when_wallet_is_empty(monkeypatch):
    project = {
        "_id": "0123456789abcdef01234567",
        "user_id": "user-1",
        "project_type": "multi_file",
        "prompt": "Create a small shop website.",
        "files": {"index.html": "<html></html>"},
    }
    db = FakeDatabase(project)
    monkeypatch.setattr(ai_builder, "get_db", lambda: db)
    async def no_credits(*_args, **_kwargs):
        raise ai_builder.HTTPException(status_code=402, detail="You have run out of AI credits.")
    monkeypatch.setattr(ai_builder, "_reserve_ai_credits", no_credits)

    with pytest.raises(ai_builder.HTTPException) as exc:
        asyncio.run(
            ai_builder.revise_agent_project_files(
                "0123456789abcdef01234567",
                ai_builder.AgentReviseFilesIn(instruction="Add a pricing section to this website."),
                {"id": "user-1", "email": "test@example.test"},
            )
        )
    assert exc.value.status_code == 402
