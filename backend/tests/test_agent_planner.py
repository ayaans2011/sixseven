import json

import pytest
from fastapi import HTTPException

from services.agent_planner import create_agent_plan, validate_agent_plan


def test_validate_agent_plan_accepts_structured_plan():
    payload = {
        "summary": "Build a small task tracker.",
        "assumptions": ["Single-user application"],
        "steps": [
            {
                "title": "Create interface",
                "description": "Build a responsive task list.",
                "files": ["index.html", "styles.css"],
                "validation": "Check mobile and desktop layouts.",
            }
        ],
        "risks": ["Do not expose private task data."],
    }
    result = validate_agent_plan(json.dumps(payload))
    assert result["summary"] == payload["summary"]
    assert result["steps"][0]["id"] == 1
    assert result["steps"][0]["files"] == ["index.html", "styles.css"]


@pytest.mark.parametrize("raw", [
    "not json",
    json.dumps({"summary": "Missing steps", "steps": []}),
    json.dumps({"summary": "Bad step", "steps": [{"title": "", "description": "x"}]}),
])
def test_validate_agent_plan_rejects_invalid_output(raw):
    with pytest.raises(HTTPException):
        validate_agent_plan(raw)


def test_validate_agent_plan_accepts_json_fence():
    payload = {
        "summary": "Build a landing page.",
        "assumptions": [],
        "steps": [{"title": "Build", "description": "Create page", "files": [], "validation": "Review"}],
        "risks": [],
    }
    result = validate_agent_plan("```json\n" + json.dumps(payload) + "\n```")
    assert len(result["steps"]) == 1



def test_create_agent_plan_uses_openrouter_when_aicredits_budget_is_exhausted(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "primary-test-key")
    monkeypatch.setenv("AICREDITS_MODEL", "qwen/qwen3-coder")
    monkeypatch.setenv("AI_ALLOW_OPENROUTER_FALLBACK", "true")
    monkeypatch.setenv("OPENROUTER_API_KEY", "fallback-test-key")
    calls = []

    class FakeResponse:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    plan = {
        "summary": "Build a test site.",
        "assumptions": [],
        "steps": [{"title": "Build", "description": "Create the site", "files": ["index.html"], "validation": "Check it"}],
        "risks": [],
    }

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        if len(calls) == 1:
            return FakeResponse(402, {"error": "budget exhausted"})
        return FakeResponse(200, {"choices": [{"message": {"content": json.dumps(plan)}}]})

    monkeypatch.setattr("services.agent_planner.requests.post", fake_post)
    result = create_agent_plan("Build a test site")

    assert result["summary"] == plan["summary"]
    assert len(calls) == 2
    assert calls[1][0] == "https://openrouter.ai/api/v1/chat/completions"
    assert calls[1][1]["headers"]["Authorization"] == "Bearer fallback-test-key"
    assert calls[1][1]["json"]["model"] == "openrouter/free"



def test_create_agent_plan_uses_openrouter_when_primary_returns_truncated_json(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "primary-test-key")
    monkeypatch.setenv("AICREDITS_MODEL", "qwen/qwen3-coder")
    monkeypatch.setenv("AI_ALLOW_OPENROUTER_FALLBACK", "true")
    monkeypatch.setenv("OPENROUTER_API_KEY", "fallback-test-key")
    calls = []

    class FakeResponse:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    plan = {
        "summary": "Build a recovered test site.",
        "assumptions": [],
        "steps": [{"title": "Build", "description": "Create the site", "files": ["index.html"], "validation": "Check it"}],
        "risks": [],
    }

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        if len(calls) == 1:
            return FakeResponse(200, {"choices": [{"message": {"content": '{"summary":"truncated'}}]})
        return FakeResponse(200, {"choices": [{"message": {"content": json.dumps(plan)}}]})

    monkeypatch.setattr("services.agent_planner.requests.post", fake_post)
    result = create_agent_plan("Build a test site")

    assert result["summary"] == plan["summary"]
    assert len(calls) == 2
    assert calls[1][0] == "https://openrouter.ai/api/v1/chat/completions"
    assert calls[1][1]["json"]["max_tokens"] == 8192


def test_create_agent_plan_retries_malformed_openrouter_fallback_response(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "primary-test-key")
    monkeypatch.setenv("AICREDITS_MODEL", "qwen/qwen3-coder")
    monkeypatch.setenv("AI_ALLOW_OPENROUTER_FALLBACK", "true")
    monkeypatch.setenv("OPENROUTER_API_KEY", "fallback-test-key")
    calls = []

    class FakeResponse:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    plan = {
        "summary": "Build a recovered project plan.",
        "assumptions": [],
        "steps": [{"title": "Build", "description": "Create the site", "files": ["index.html"], "validation": "Check it"}],
        "risks": [],
    }

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        if len(calls) == 1:
            return FakeResponse(402, {"error": "budget exhausted"})
        if len(calls) == 2:
            return FakeResponse(200, {"choices": [{"message": {"content": '{"summary":"truncated'}}]})
        return FakeResponse(200, {"choices": [{"message": {"content": json.dumps(plan)}}]})

    monkeypatch.setattr("services.agent_planner.requests.post", fake_post)
    result = create_agent_plan("Build a test site")

    assert result["summary"] == plan["summary"]
    assert len(calls) == 3
    assert calls[1][1]["json"]["max_tokens"] == 8192
    assert calls[2][0] == "https://openrouter.ai/api/v1/chat/completions"
    assert calls[2][1]["json"]["max_tokens"] == 8192



def test_create_agent_plan_uses_sarvam_as_final_fallback(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "primary-test-key")
    monkeypatch.setenv("AI_ALLOW_OPENROUTER_FALLBACK", "false")
    monkeypatch.setenv("AI_ALLOW_CLOUDFLARE_FALLBACK", "false")
    monkeypatch.setenv("AI_ALLOW_SARVAM_FALLBACK", "true")
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-test-key")

    plan = {
        "summary": "Build a Sarvam-backed test site.",
        "assumptions": [],
        "steps": [{"title": "Build", "description": "Create the site", "files": ["index.html"], "validation": "Check it"}],
        "risks": [],
    }

    class FakeResponse:
        status_code = 402
        headers = {}
        def json(self):
            return {"error": "budget exhausted"}

    class FakeSarvamResponse:
        status_code = 200
        headers = {}
        def json(self):
            return {"choices": [{"message": {"content": json.dumps(plan)}}]}

    monkeypatch.setattr("services.agent_planner.requests.post", lambda *_args, **_kwargs: FakeResponse())
    monkeypatch.setattr(
        "services.agent_planner._request_sarvam_fallback",
        lambda *_args, **_kwargs: (FakeSarvamResponse(), "glm5.3"),
    )

    result = create_agent_plan("Build a test site")
    assert result["summary"] == plan["summary"]
