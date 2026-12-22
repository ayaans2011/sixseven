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



def test_create_agent_plan_uses_velona_as_final_fallback(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "primary-test-key")
    monkeypatch.setenv("AI_ALLOW_VELONA_FALLBACK", "true")
    monkeypatch.setenv("VELONA_API_KEY", "velona-test-key")

    plan = {
        "summary": "Build a Velona-backed test site.",
        "assumptions": [],
        "steps": [{"title": "Build", "description": "Create the site", "files": ["index.html"], "validation": "Check it"}],
        "risks": [],
    }

    class FakeResponse:
        status_code = 402
        headers = {}
        def json(self):
            return {"error": "budget exhausted"}

    class FakeVelonaResponse:
        status_code = 200
        headers = {}
        def json(self):
            return {"choices": [{"message": {"content": json.dumps(plan)}}]}

    monkeypatch.setattr("services.agent_planner.requests.post", lambda *_args, **_kwargs: FakeResponse())
    monkeypatch.setattr(
        "services.agent_planner._request_velona_fallback",
        lambda *_args, **_kwargs: (FakeVelonaResponse(), "deepseek/deepseek-v4-flash"),
    )

    result = create_agent_plan("Build a test site")
    assert result["summary"] == plan["summary"]
