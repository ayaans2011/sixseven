import json

import pytest
from fastapi import HTTPException

from services import agent_planner
from services.agent_planner import validate_agent_plan


def _valid_plan():
    return {
        "summary": "Build a small task tracker.",
        "assumptions": ["Single-user application"],
        "steps": [{
            "title": "Create interface",
            "description": "Build a responsive task list.",
            "files": ["index.html", "styles.css"],
            "validation": "Check mobile and desktop layouts.",
        }],
        "risks": ["Do not expose private task data."],
    }


def test_validate_agent_plan_accepts_structured_plan():
    payload = _valid_plan()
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
    payload = _valid_plan()
    result = validate_agent_plan("```json\n" + json.dumps(payload) + "\n```")
    assert len(result["steps"]) == 1


def test_aicredits_planner_uses_aicredits_key_endpoint_and_model(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AI_API_KEY", "wrong-generic-key")
    monkeypatch.setenv("AICREDITS_API_KEY", "test-aicredits-key")
    monkeypatch.setenv("AI_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("AICREDITS_MODEL", "qwen/qwen3-coder")

    captured = {}

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": json.dumps(_valid_plan())}}]}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(agent_planner.requests, "post", fake_post)
    result = agent_planner.create_agent_plan("Build a task tracker with accounts and tasks.")

    assert result["summary"] == "Build a small task tracker."
    assert captured["url"] == "https://api.aicredits.in/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer test-aicredits-key"
    assert captured["json"]["model"] == "qwen/qwen3-coder"


def test_aicredits_planner_defaults_to_qwen_model(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "test-aicredits-key")
    monkeypatch.delenv("AICREDITS_MODEL", raising=False)
    monkeypatch.delenv("AI_MODEL", raising=False)

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": json.dumps(_valid_plan())}}]}

    captured = {}
    def fake_post(url, **kwargs):
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(agent_planner.requests, "post", fake_post)
    agent_planner.create_agent_plan("Build a task tracker with accounts and tasks.")
    assert captured["json"]["model"] == "qwen/qwen3-coder"


def test_aicredits_planner_reports_insufficient_balance(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "test-aicredits-key")

    class FakeResponse:
        status_code = 402

    monkeypatch.setattr(agent_planner.requests, "post", lambda *args, **kwargs: FakeResponse())
    with pytest.raises(HTTPException) as error:
        agent_planner.create_agent_plan("Build a task tracker with accounts and tasks.")
    assert error.value.status_code == 402
