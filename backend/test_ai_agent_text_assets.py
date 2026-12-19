import json

import pytest
from fastapi import HTTPException

from services import ai_agent


def test_project_validator_accepts_text_svg_and_rejects_raster_images():
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>'
    files = ai_agent.validate_project_files(json.dumps({
        "files": {"index.html": "<html></html>", "images/hero.svg": svg}
    }))
    assert "images/hero.svg" in files

    with pytest.raises(HTTPException, match="generated file type is not allowed"):
        ai_agent.validate_project_files(json.dumps({
            "files": {"index.html": "<html></html>", "images/hero-bg.jpg": "not-real-binary-data"}
        }))


def test_generation_prompts_require_text_only_visual_assets(monkeypatch):
    prompts = []

    def fake_request(prompt, max_output_tokens=None, return_usage=False):
        prompts.append(prompt)
        if '"one-sentence purpose"' in prompt:
            result = json.dumps({"files": {
                "index.html": "Main page",
                "images/hero.svg": "Text-based SVG hero illustration"
            }})
        elif "\nFILE: index.html\n" in prompt:
            result = json.dumps({"files": {"index.html": "<html><body><img src='images/hero.svg'></body></html>"}})
        else:
            result = json.dumps({"files": {"images/hero.svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>'}})
        usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
        return (result, usage, "test-provider", "test-model") if return_usage else result

    monkeypatch.setattr(ai_agent, "_request_project_json", fake_request)
    files = ai_agent.generate_project_files("Create a simple responsive school website")

    assert "index.html" in files
    assert "images/hero.svg" in files
    assert any("Never create raster/binary assets" in prompt for prompt in prompts)
    assert any("Do not list binary/raster images or fonts" in prompt for prompt in prompts)
    assert all("binary" in prompt.lower() or "text source" in prompt.lower() for prompt in prompts[1:])
