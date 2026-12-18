import base64
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from services.visual_inspector import _parse_report, analyze_screenshot


def test_parse_report_normalizes_valid_findings():
    report = _parse_report(
        '{"score":82,"summary":"Clear layout","findings":['
        '{"title":"Heading contrast","detail":"Text is faint","severity":"medium",'
        '"recommendation":"Increase contrast"}]}'
    )
    assert report["score"] == 82
    assert report["findings"][0]["severity"] == "medium"
    assert "not an automated browser" in report["limitations"]


@pytest.mark.parametrize("raw", [
    "not json",
    '{"score":101,"summary":"Bad score","findings":[]}',
    '{"score":80,"summary":"","findings":[]}',
    '{"score":80,"summary":"Missing findings"}',
])
def test_parse_report_rejects_invalid_payloads(raw):
    with pytest.raises(HTTPException):
        _parse_report(raw)


def test_analyze_screenshot_rejects_invalid_mime_type():
    with pytest.raises(HTTPException) as exc:
        analyze_screenshot(b"image", "image/gif", "website", "desktop")
    assert exc.value.status_code == 415


def test_analyze_screenshot_rejects_invalid_png_header():
    with pytest.raises(HTTPException) as exc:
        analyze_screenshot(b"not png", "image/png", "website", "desktop")
    assert exc.value.status_code == 415


def test_analyze_screenshot_uses_gemini_image_input(monkeypatch):
    png = b"\x89PNG\r\n\x1a\n" + b"safe-test-image"
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.delenv("AI_MODEL", raising=False)
    captured = {}

    def fake_post(url, **kwargs):
        captured["payload"] = kwargs["json"]
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"candidates": [{"content": {"parts": [{"text": (
                '{"score":90,"summary":"Strong visual hierarchy","findings":[]}'
            )}]}}]},
        )

    import services.visual_inspector as inspector
    monkeypatch.setattr(inspector.requests, "post", fake_post)
    report = analyze_screenshot(png, "image/png", "Create a website", "mobile")
    parts = captured["payload"]["contents"][0]["parts"]
    assert parts[1]["inline_data"]["mime_type"] == "image/png"
    assert base64.b64decode(parts[1]["inline_data"]["data"]) == png
    assert report["score"] == 90


def test_analyze_screenshot_does_not_change_provider_configuration(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "groq")
    with pytest.raises(HTTPException) as exc:
        analyze_screenshot(b"\x89PNG\r\n\x1a\nvalid", "image/png", "site", "desktop")
    assert exc.value.status_code == 503
    assert "Gemini provider" in exc.value.detail


from services.visual_inspector import combine_viewport_reports


def test_combine_viewport_reports_averages_only_inspected_viewports():
    result = combine_viewport_reports([
        {"viewport": "desktop", "report": {"score": 90, "summary": "Strong desktop", "findings": [
            {"title": "Hero spacing", "detail": "Wide gap", "severity": "low", "recommendation": "Tighten spacing"}
        ]}},
        {"viewport": "mobile", "report": {"score": 70, "summary": "Mobile overflow", "findings": []}},
    ])
    assert result["score"] == 80
    assert result["viewports_inspected"] == ["desktop", "mobile"]
    assert result["findings"][0]["title"] == "[desktop] Hero spacing"
    assert "does not run browser interaction" in result["limitations"]


@pytest.mark.parametrize("reports", [[], [{}], [{"viewport": "desktop", "report": {"score": True, "summary": "bad", "findings": []}}]])
def test_combine_viewport_reports_rejects_incomplete_or_invalid_results(reports):
    with pytest.raises(ValueError):
        combine_viewport_reports(reports)


def test_combine_viewport_reports_rejects_more_than_three_viewports():
    item = {"viewport": "desktop", "report": {"score": 80, "summary": "ok", "findings": []}}
    with pytest.raises(ValueError):
        combine_viewport_reports([item, item, item, item])


from pydantic import ValidationError
from routes.ai_builder import VisualInspectBatchIn, VisualInspectIn


def test_visual_inspect_batch_accepts_one_to_three_images():
    item = VisualInspectIn(
        screenshot_base64="c2NyZWVuc2hvdA==",
        mime_type="image/png",
        viewport="desktop",
    )
    assert len(VisualInspectBatchIn(screenshots=[item]).screenshots) == 1
    assert len(VisualInspectBatchIn(screenshots=[item, item, item]).screenshots) == 3


def test_visual_inspect_batch_rejects_more_than_three_images():
    item = VisualInspectIn(
        screenshot_base64="c2NyZWVuc2hvdA==",
        mime_type="image/png",
        viewport="desktop",
    )
    with pytest.raises(ValidationError):
        VisualInspectBatchIn(screenshots=[item, item, item, item])
