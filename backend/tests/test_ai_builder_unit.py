import asyncio

import pytest
from fastapi import HTTPException

from routes.ai_builder import AgentRepairIn, GenerateWebsiteIn, ReviseWebsiteIn, UpdateWebsiteIn, MAX_AUTONOMOUS_REPAIR_ATTEMPTS, _extract_html, _generate_html, repair_agent_project, autonomously_repair_agent_project


def test_extract_html_accepts_complete_document():
    html = "<!doctype html><html><head></head><body>hello</body></html>"
    result = _extract_html(html)
    assert "<!doctype html>" in result
    assert "<body>hello</body>" in result
    assert "Content-Security-Policy" in result


def test_extract_html_removes_markdown_fence():
    html = "<!doctype html><html><body>hello</body></html>"
    result = _extract_html(f"```html\n{html}\n```")
    assert "<!doctype html>" in result
    assert "<body>hello</body>" in result
    assert "Content-Security-Policy" in result


def test_extract_html_rejects_non_html_output():
    with pytest.raises(HTTPException) as exc:
        _extract_html("Here is your website.")
    assert exc.value.status_code == 502


def test_generate_html_requires_server_side_api_key(monkeypatch):
    monkeypatch.delenv("AI_API_KEY", raising=False)
    with pytest.raises(HTTPException) as exc:
        _generate_html("Create a small business website")
    assert exc.value.status_code == 503


def test_generate_input_enforces_prompt_minimum():
    with pytest.raises(Exception):
        GenerateWebsiteIn(prompt="too short")


def test_extract_html_inserts_restrictive_content_policy():
    html = "<!doctype html><html><head><title>Demo</title></head><body>hello</body></html>"
    result = _extract_html(html)
    assert "Content-Security-Policy" in result
    assert "default-src" in result
    assert "connect-src" in result



def test_revision_instruction_has_reasonable_length_limits():
    assert ReviseWebsiteIn(instruction="Add a contact section").instruction
    with pytest.raises(Exception):
        ReviseWebsiteIn(instruction="short")


def test_project_editor_rejects_empty_html():
    with pytest.raises(Exception):
        UpdateWebsiteIn(title="Demo", html="")


def test_content_security_policy_is_not_duplicated():
    html = "<!doctype html><html><head></head><body>hello</body></html>"
    first = _extract_html(html)
    second = _extract_html(first)
    assert second.count("Content-Security-Policy") == 1


def test_generate_html_uses_native_gemini_api(monkeypatch):
    from unittest.mock import Mock
    import routes.ai_builder as ai_builder

    monkeypatch.setenv("AI_API_KEY", "test-gemini-key")
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("AI_MODEL", raising=False)
    response = Mock(status_code=200)
    response.json.return_value = {
        "candidates": [{
            "content": {"parts": [{"text": "<!doctype html><html><body>Gemini page</body></html>"}]}
        }]
    }
    request = Mock(return_value=response)
    monkeypatch.setattr(ai_builder.requests, "post", request)

    result = _generate_html("Create a small business website")

    assert "Gemini page" in result
    args, kwargs = request.call_args
    assert args[0] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    assert kwargs["headers"]["x-goog-api-key"] == "test-gemini-key"
    assert "Authorization" not in kwargs["headers"]
    assert kwargs["json"]["contents"][0]["parts"][0]["text"] == "Create a small business website"


def test_generate_html_supports_openai_compatible_provider(monkeypatch):
    from unittest.mock import Mock
    import routes.ai_builder as ai_builder

    monkeypatch.setenv("AI_API_KEY", "test-openai-key")
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("AI_MODEL", "test-model")
    response = Mock(status_code=200)
    response.json.return_value = {
        "choices": [{"message": {"content": "<!doctype html><html><body>OpenAI page</body></html>"}}]
    }
    request = Mock(return_value=response)
    monkeypatch.setattr(ai_builder.requests, "post", request)

    result = _generate_html("Create a small business website")

    assert "OpenAI page" in result
    args, kwargs = request.call_args
    assert args[0] == "https://api.openai.com/v1/chat/completions"
    assert kwargs["headers"]["Authorization"] == "Bearer test-openai-key"


def test_generate_html_supports_groq_provider(monkeypatch):
    from unittest.mock import Mock
    import routes.ai_builder as ai_builder

    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.delenv("AI_API_KEY", raising=False)
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.delenv("AI_MODEL", raising=False)
    response = Mock(status_code=200)
    response.json.return_value = {
        "choices": [{"message": {"content": "<!doctype html><html><body>Groq page</body></html>"}}]
    }
    request = Mock(return_value=response)
    monkeypatch.setattr(ai_builder.requests, "post", request)

    result = _generate_html("Create a small business website")

    assert "Groq page" in result
    args, kwargs = request.call_args
    assert args[0] == "https://api.groq.com/openai/v1/chat/completions"
    assert kwargs["headers"]["Authorization"] == "Bearer test-groq-key"
    assert kwargs["json"]["model"] == "openai/gpt-oss-120b"
    assert kwargs["json"]["max_completion_tokens"] == 8192


def test_groq_requires_its_own_server_side_key(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("AI_API_KEY", raising=False)
    with pytest.raises(HTTPException) as exc:
        _generate_html("Create a small business website")
    assert exc.value.status_code == 503
    assert "GROQ_API_KEY" in exc.value.detail


def test_generate_html_rejects_invalid_gemini_model(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("AI_MODEL", "bad/model")
    with pytest.raises(HTTPException) as exc:
        _generate_html("Create a small business website")
    assert exc.value.status_code == 500


def test_generate_html_handles_gemini_empty_response(monkeypatch):
    from unittest.mock import Mock
    import routes.ai_builder as ai_builder

    monkeypatch.setenv("AI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    response = Mock(status_code=200)
    response.json.return_value = {"candidates": []}
    monkeypatch.setattr(ai_builder.requests, "post", Mock(return_value=response))

    with pytest.raises(HTTPException) as exc:
        _generate_html("Create a small business website")
    assert exc.value.status_code == 502



def test_agent_repair_returns_proposal_without_overwriting_saved_files(monkeypatch):
    from bson import ObjectId
    import routes.ai_builder as ai_builder

    project_id = ObjectId()
    original_files = {"index.html": "<html><body>Original</body></html>"}

    class FakeProjects:
        async def find_one(self, query, projection=None):
            return {"_id": project_id, "files": original_files, "prompt": "Build a demo website"}

        async def update_one(self, *args, **kwargs):
            raise AssertionError("Repair proposals must not overwrite saved project files")

    class FakeRevisions:
        def __init__(self):
            self.inserted = []

        async def count_documents(self, query):
            return 0

        async def insert_one(self, document):
            self.inserted.append(document)

    class FakeDB:
        def __init__(self):
            self.ai_projects = FakeProjects()
            self.ai_revisions = FakeRevisions()

    db = FakeDB()
    async def fake_audit_log(*args, **kwargs):
        return None

    monkeypatch.setattr(ai_builder, "get_db", lambda: db)
    async def fake_reserve(*_args, **_kwargs): return "test-operation"
    async def fake_refund(*_args, **_kwargs): return None
    monkeypatch.setattr(ai_builder, "_reserve_ai_credits", fake_reserve)
    monkeypatch.setattr(ai_builder, "_refund_ai_credits", fake_refund)
    def fake_generate(prompt, max_output_tokens=None, return_usage=False):
        files = {"index.html": "<html><body>Proposed fix</body></html>"}
        if return_usage:
            return files, {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}, "test-provider", "test-model"
        return files

    monkeypatch.setattr(ai_builder, "generate_project_files", fake_generate)
    monkeypatch.setattr(ai_builder, "audit_log", fake_audit_log)

    import routes.ai_credits as ai_credits
    async def fake_record_usage(*_args, **_kwargs): return None
    monkeypatch.setattr(ai_credits, "record_ai_usage", fake_record_usage)

    result = asyncio.run(ai_builder.repair_agent_project(
        str(project_id),
        AgentRepairIn(instruction="Fix the broken page layout", error_message="Layout failed to render"),
        user={"id": "user-1", "email": "user@example.test"},
    ))

    assert result["files"]["index.html"].find("Proposed fix") >= 0
    assert original_files["index.html"].find("Original") >= 0
    assert len(db.ai_revisions.inserted) == 1
    assert db.ai_revisions.inserted[0]["kind"] == "agent_repair"


def test_autonomous_repair_is_bounded_to_three_ai_repairs():
    assert MAX_AUTONOMOUS_REPAIR_ATTEMPTS == 3


def test_autonomous_repair_endpoint_is_registered():
    from routes.ai_builder import router

    matching = [
        route for route in router.routes
        if getattr(route, "path", "") == "/api/ai/projects/{project_id}/autonomous-repair"
    ]
    assert len(matching) == 1
    assert "POST" in matching[0].methods
    assert autonomously_repair_agent_project is matching[0].endpoint
