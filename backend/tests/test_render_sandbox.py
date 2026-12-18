import asyncio

import pytest

from services import render_sandbox


def test_sandbox_checks_are_disabled_by_default(monkeypatch):
    monkeypatch.delenv("ZEROAXIS_SANDBOX_ENABLED", raising=False)
    monkeypatch.setenv("RENDER_API_KEY", "test-key")
    monkeypatch.setenv("RENDER_WORKSPACE_ID", "test-workspace")

    with pytest.raises(render_sandbox.SandboxNotConfigured, match="not enabled"):
        asyncio.run(render_sandbox.run_project_checks({"index.html": "<html></html>"}))


def test_sandbox_requires_backend_render_credentials(monkeypatch):
    monkeypatch.setenv("ZEROAXIS_SANDBOX_ENABLED", "true")
    monkeypatch.delenv("RENDER_API_KEY", raising=False)
    monkeypatch.setenv("RENDER_WORKSPACE_ID", "test-workspace")

    with pytest.raises(render_sandbox.SandboxNotConfigured, match="credentials"):
        asyncio.run(render_sandbox.run_project_checks({"index.html": "<html></html>"}))


def test_staging_rejects_paths_outside_project(tmp_path):
    with pytest.raises(ValueError, match="outside"):
        render_sandbox._write_project(tmp_path, {"../outside.py": "print('not executed')"})


@pytest.mark.parametrize("secret", [
    "-----BEGIN PRIVATE KEY-----",
    "ghp_abcdefghijklmnopqrstuvwxyz123456",
    "sk-abcdefghijklmnopqrstuvwxyz123456",
    "AKIA1234567890ABCDEF",
])
def test_staging_rejects_high_confidence_secret_patterns(tmp_path, secret):
    with pytest.raises(ValueError, match="credential"):
        render_sandbox._write_project(tmp_path, {"main.py": secret})


def test_checker_only_parses_sources_and_does_not_run_project_scripts():
    assert "ast.parse(" in render_sandbox.CHECKER
    assert "json.loads(" in render_sandbox.CHECKER
    assert '[node, "--check"' in render_sandbox.CHECKER
    assert "npm install" not in render_sandbox.CHECKER
    assert "npm run" not in render_sandbox.CHECKER



def test_checker_report_controls_pass_or_fail_status():
    failed = '{"status":"failed","errors":[{"file":"main.py","error":"SyntaxError"}]}'
    passed = '{"status":"passed","errors":[]}'
    warnings = '{"status":"passed_with_warnings","warnings":["Node unavailable"]}'

    assert render_sandbox._classify_check_output(0, failed)[0] == "failed"
    assert render_sandbox._classify_check_output(0, passed)[0] == "passed"
    assert render_sandbox._classify_check_output(0, warnings)[0] == "passed_with_warnings"
    assert render_sandbox._classify_check_output(1, passed)[0] == "failed"
    assert render_sandbox._classify_check_output(0, "not json")[0] == "failed"
