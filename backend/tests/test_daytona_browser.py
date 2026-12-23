import json
import sys
from types import SimpleNamespace

import pytest

from services import daytona_browser


class FakeSandbox:
    state = "started"
    def __init__(self, report=None):
        self.report = report or {
            "status": "passed",
            "http_status": 200,
            "visible_content_count": 1,
            "page_errors": [],
            "viewport_results": [{"horizontal_overflow": False}],
            "visual_audit": {"score": 90},
            "screenshot_base64": "aGVsbG8=",
        }
        self.writes = []
        self.commands = []
        self.fs = SimpleNamespace(write_text=self.write, read_text=lambda path: json.dumps(self.report))
        self.ports = SimpleNamespace(is_in_use=lambda port: port == 4173)
        self.process = SimpleNamespace(run=self.run)
    def write(self, path, content):
        self.writes.append((path, content))
    def run(self, command, **kwargs):
        self.commands.append(command)
        return SimpleNamespace(exit_code=0, stderr="", output="")


class FakeClient:
    def __init__(self, sandbox):
        self.v2 = SimpleNamespace(get=lambda sandbox_id: sandbox)
    def __enter__(self):
        return self
    def __exit__(self, *_args):
        return False


def install_sdk(monkeypatch, sandbox):
    monkeypatch.setitem(sys.modules, "daytona", SimpleNamespace(Daytona=lambda: FakeClient(sandbox)))


def test_browser_test_requires_key(monkeypatch):
    monkeypatch.delenv("DAYTONA_API_KEY", raising=False)
    with pytest.raises(daytona_browser.DaytonaNotConfigured):
        daytona_browser.run_daytona_browser_tests("sandbox-1")


def test_browser_test_runs_in_existing_sandbox(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    install_sdk(monkeypatch, sandbox)
    result = daytona_browser.run_daytona_browser_tests("sandbox-1")
    assert result["status"] == "passed"
    assert result["browser"] == "Playwright Chromium"
    assert result["sandbox_isolated"] is True
    assert any("playwright install --with-deps chromium" in command for command in sandbox.commands)
    assert any("python3 /tmp/zeroaxis_playwright_smoke.py" in command for command in sandbox.commands)
    assert sandbox.writes and "127.0.0.1:4173" in sandbox.writes[0][1]


def test_browser_test_rejects_stopped_sandbox(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    sandbox.state = "stopped"
    install_sdk(monkeypatch, sandbox)
    with pytest.raises(daytona_browser.DaytonaPreviewError, match="no longer running"):
        daytona_browser.run_daytona_browser_tests("sandbox-1")


def test_browser_test_requires_preview_port(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    sandbox.ports.is_in_use = lambda port: False
    install_sdk(monkeypatch, sandbox)
    with pytest.raises(daytona_browser.DaytonaPreviewError, match="preview server is not running"):
        daytona_browser.run_daytona_browser_tests("sandbox-1")


def test_browser_script_checks_responsive_layout_and_safe_interactions():
    compile(daytona_browser.BROWSER_SCRIPT, "<zeroaxis-browser-test>", "exec")
    script = daytona_browser.BROWSER_SCRIPT
    assert '"viewport_results"' in script
    assert '"horizontal_overflow"' in script
    assert 'page.set_viewport_size' in script
    assert '"links_navigated"' in script
    assert '"buttons_clicked"' in script
    assert 'blocked_words' in script
    assert '"forms_inspected"' in script
    assert 'page.locator("form").count()' in script



def test_browser_script_runs_visual_design_audit_and_gates_quality():
    from services.daytona_browser import BROWSER_SCRIPT

    assert "visual_audit" in BROWSER_SCRIPT
    assert "undersized_buttons" in BROWSER_SCRIPT
    assert "inconsistent_button_heights" in BROWSER_SCRIPT
    assert "undersized_fields" in BROWSER_SCRIPT
    assert 'visual_audit["score"] >= 70' in BROWSER_SCRIPT


def test_browser_install_failure_includes_actionable_installer_output(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    original_run = sandbox.run

    def fail_browser_install(command, **kwargs):
        if "playwright install --with-deps chromium" in command:
            return SimpleNamespace(exit_code=1, stderr="Download failed: connection timed out", output="")
        return original_run(command, **kwargs)

    sandbox.process.run = fail_browser_install
    install_sdk(monkeypatch, sandbox)
    with pytest.raises(daytona_browser.DaytonaPreviewError, match="Download failed: connection timed out"):
        daytona_browser.run_daytona_browser_tests("sandbox-1")


def test_browser_script_detects_blank_white_preview():
    script = daytona_browser.BROWSER_SCRIPT
    assert '"visible_content_count"' in script
    assert 'blank_page = report["visible_content_count"] == 0' in script
    assert '"failure_reason"' in script
    assert 'not blank_page' in script
    assert "ancestor.parentElement" in script


def test_browser_report_rejects_http_200_without_visible_content(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox({
        "status": "passed",
        "http_status": 200,
        "body_text_length": 25,
        "visible_content_count": 0,
        "page_errors": [],
        "viewport_results": [{"horizontal_overflow": False}],
        "visual_audit": {"score": 95},
    })
    install_sdk(monkeypatch, sandbox)

    result = daytona_browser.run_daytona_browser_tests("sandbox-1")

    assert result["status"] == "failed"
    assert "no visible" in result["failure_reason"]


def test_browser_report_rejects_non_success_http_status_even_with_content():
    report = {
        "status": "passed",
        "http_status": 302,
        "visible_content_count": 1,
        "page_errors": [],
        "viewport_results": [{"horizontal_overflow": False}],
        "visual_audit": {"score": 90},
    }

    assert daytona_browser._browser_report_failure_reason(report) == (
        "The preview did not return a successful HTTP response."
    )


def test_browser_report_accepts_a_rendered_responsive_page():
    report = {
        "status": "passed",
        "http_status": 200,
        "visible_content_count": 2,
        "page_errors": [],
        "viewport_results": [
            {"horizontal_overflow": False},
            {"horizontal_overflow": False},
        ],
        "visual_audit": {"score": 90},
    }

    assert daytona_browser._browser_report_failure_reason(report) is None


def test_browser_dependency_install_failure_includes_actionable_output(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    original_run = sandbox.run

    def fail_playwright_install(command, **kwargs):
        if "pip install" in command:
            return SimpleNamespace(exit_code=1, stderr="No matching distribution found", output="")
        return original_run(command, **kwargs)

    sandbox.process.run = fail_playwright_install
    install_sdk(monkeypatch, sandbox)

    with pytest.raises(daytona_browser.DaytonaPreviewError, match="No matching distribution found"):
        daytona_browser.run_daytona_browser_tests("sandbox-1")


def test_browser_script_treats_network_idle_timeout_as_non_fatal():
    script = daytona_browser.BROWSER_SCRIPT

    assert "except PlaywrightTimeoutError:" in script
    assert 'report["network_idle_timeout"] = True' in script
