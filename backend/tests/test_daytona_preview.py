import sys
from types import SimpleNamespace

import pytest

from services import daytona_preview


class FakeSandbox:
    id = "sandbox-test-123"
    state = "started"

    def __init__(self):
        self.writes = []
        self.commands = []
        self.directories = []
        self.lifecycle = None
        self.fs = SimpleNamespace(write_text=self._write_text, mkdir=self._mkdir)
        self.process = SimpleNamespace(run=self._run, start=self._start)
        self.ports = SimpleNamespace(
            is_in_use=lambda port: port in {daytona_preview.PREVIEW_PORT, daytona_preview.FRONTEND_UPSTREAM_PORT, daytona_preview.BACKEND_PORT},
            signed_preview_link=lambda port, expires_in_seconds: SimpleNamespace(
                url="https://preview.example.test/signed"
            ),
        )

    def _write_text(self, path, content):
        self.writes.append((path, content))

    def _mkdir(self, path):
        self.directories.append(path)

    def _run(self, command, **kwargs):
        self.commands.append((command, kwargs))
        return SimpleNamespace(exit_code=0, stderr="", output="")

    def _start(self, command, **kwargs):
        self.commands.append((command, kwargs))
        return SimpleNamespace()

    def update_lifecycle_policy(self, **kwargs):
        self.lifecycle = kwargs


class FakeDaytona:
    def __init__(self, sandbox):
        self.sandbox = sandbox
        self.deleted = []
        self.v2 = SimpleNamespace(
            create=lambda **kwargs: sandbox,
            delete=lambda sandbox_id, **kwargs: self.deleted.append(sandbox_id),
        )

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def install_fake_sdk(monkeypatch, sandbox):
    client = FakeDaytona(sandbox)
    monkeypatch.setitem(sys.modules, "daytona", SimpleNamespace(Daytona=lambda: client))
    return client


def test_daytona_preview_requires_api_key(monkeypatch):
    monkeypatch.delenv("DAYTONA_API_KEY", raising=False)
    with pytest.raises(daytona_preview.DaytonaNotConfigured):
        daytona_preview.create_daytona_preview({"index.html": "<h1>Hi</h1>"}, "project-1")


def test_daytona_preview_serves_static_site(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    install_fake_sdk(monkeypatch, sandbox)

    result = daytona_preview.create_daytona_preview(
        {"index.html": "<h1>Hello</h1>", "styles.css": "h1 { color: red; }"},
        "project-1",
    )

    assert result["sandbox_id"] == sandbox.id
    assert result["preview_url"] == "https://preview.example.test/signed"
    assert ("/workspace/zeroaxis/index.html", "<h1>Hello</h1>") in sandbox.writes
    assert any("python3 -m http.server 4173" in command for command, _ in sandbox.commands)
    assert sandbox.lifecycle == {"timeout_seconds": 7200, "on_timeout": "delete"}
    assert result["sandbox_lifetime_seconds"] == 7200
    assert result["expires_in_seconds"] == 7200


def test_daytona_preview_installs_dependencies_without_lifecycle_scripts(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    install_fake_sdk(monkeypatch, sandbox)

    result = daytona_preview.create_daytona_preview(
        {
            "index.html": "<div id='root'></div>",
            "package.json": '{"scripts":{"dev":"vite","build":"vite build"},"dependencies":{"vite":"latest"}}',
        },
        "project-2",
    )

    commands = [command for command, _ in sandbox.commands]
    assert result["build_status"] == "passed"
    assert any("--ignore-scripts" in command for command in commands)
    assert any("npm run build" in command for command in commands)
    assert any("npm run dev" in command for command in commands)
    assert any("SHASUMS256.txt" in command and "sha256sum -c" in command for command in commands)
    runtime_setup = next(command for command in commands if "SHASUMS256.txt" in command)
    assert 'export PATH="$NODE_DIR/bin:$PATH"' in runtime_setup
    assert runtime_setup.index('export PATH="$NODE_DIR/bin:$PATH"') < runtime_setup.index("npm --version")


def test_daytona_preview_rejects_path_traversal():
    with pytest.raises(daytona_preview.DaytonaPreviewError):
        daytona_preview._validate_files({"../outside.html": "<h1>bad</h1>"})



def test_daytona_preview_rejects_invalid_package_json(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    install_fake_sdk(monkeypatch, sandbox)

    with pytest.raises(daytona_preview.DaytonaPreviewError, match="package.json is not valid JSON"):
        daytona_preview.create_daytona_preview(
            {"package.json": "{not-json}", "index.html": "<div></div>"},
            "project-invalid-package",
        )



def test_daytona_preview_stops_and_cleans_up_when_production_build_fails(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    client = install_fake_sdk(monkeypatch, sandbox)

    def fail_build(command, **kwargs):
        sandbox.commands.append((command, kwargs))
        if "npm run build" in command:
            return SimpleNamespace(exit_code=1, stderr="Build failed", output="")
        return SimpleNamespace(exit_code=0, stderr="", output="")
    sandbox.process.run = fail_build

    with pytest.raises(daytona_preview.DaytonaPreviewError, match="Project build failed"):
        daytona_preview.create_daytona_preview(
            {
                "index.html": "<div id='root'></div>",
                "package.json": '{"scripts":{"dev":"vite","build":"vite build"},"dependencies":{"vite":"latest"}}',
            },
            "project-build-failure",
        )

    assert any("npm run build" in command for command, _ in sandbox.commands)
    assert sandbox.id in client.deleted


def test_daytona_preview_accepts_project_over_previous_file_limit():
    files = {"index.html": "<html></html>"}
    files.update({f"src/component_{i}.tsx": "export default function C(){return null}" for i in range(1, 40)})
    daytona_preview._validate_files(files)


def test_daytona_preview_rejects_project_above_new_file_limit():
    files = {"index.html": "<html></html>"}
    files.update({f"src/component_{i}.tsx": "x" for i in range(1, 52)})
    with pytest.raises(daytona_preview.DaytonaPreviewError, match="invalid number of files"):
        daytona_preview._validate_files(files)


def test_daytona_preview_names_processes_for_diagnostics(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    install_fake_sdk(monkeypatch, sandbox)
    daytona_preview.create_daytona_preview(
        {
            "index.html": "<div id='root'></div>",
            "package.json": '{"scripts":{"dev":"vite"},"dependencies":{"vite":"latest"}}',
            "backend/main.py": "from fastapi import FastAPI\napp = FastAPI()",
            "backend/requirements.txt": "fastapi\nuvicorn",
        },
        "project-named-processes",
    )
    names = {kwargs.get("name") for _, kwargs in sandbox.commands}
    assert {"zeroaxis-frontend", "zeroaxis-backend", "zeroaxis-gateway"} <= names


def test_diagnostics_reads_process_state_and_redacts_secrets(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")

    class FakeHandle:
        def logs(self, limit=None):
            return SimpleNamespace(items=[
                SimpleNamespace(channel="stderr", data="Authorization: Bearer abc123secret\nAPI_KEY=sk-abcdefghijklmnop\n")
            ])

    infos = [
        SimpleNamespace(id="p1", name="zeroaxis-frontend", state="running", exit_code=None),
        SimpleNamespace(id="p2", name="zeroaxis-backend", state="running", exit_code=None),
        SimpleNamespace(id="p3", name="zeroaxis-gateway", state="running", exit_code=None),
    ]
    sandbox = SimpleNamespace(
        state="started",
        process=SimpleNamespace(
            list=lambda state: SimpleNamespace(items=infos),
            connect=lambda process_id: FakeHandle(),
        ),
        ports=SimpleNamespace(is_in_use=lambda port: True),
    )
    class FakeClient:
        def __init__(self):
            self.v2 = SimpleNamespace(get=lambda sandbox_id: sandbox)
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False

    client = FakeClient()
    monkeypatch.setitem(sys.modules, "daytona", SimpleNamespace(Daytona=lambda: client))

    result = daytona_preview.inspect_daytona_preview("sandbox-test-123")
    assert result["health"] == "healthy"
    assert result["issues"] == []
    all_logs = " ".join(item["logs"] for item in result["processes"])
    assert "abc123secret" not in all_logs
    assert "sk-abcdefghijklmnop" not in all_logs
    assert "[REDACTED]" in all_logs


def test_diagnostics_requires_sandbox_id(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    with pytest.raises(daytona_preview.DaytonaPreviewError, match="reference is invalid"):
        daytona_preview.inspect_daytona_preview("")

def test_daytona_preview_starts_conventional_fastapi_backend(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    install_fake_sdk(monkeypatch, sandbox)

    result = daytona_preview.create_daytona_preview(
        {
            "index.html": "<div id='root'></div>",
            "package.json": '{"scripts":{"dev":"vite"},"dependencies":{"vite":"latest"}}',
            "backend/main.py": "from fastapi import FastAPI\napp = FastAPI()",
            "backend/requirements.txt": "fastapi\nuvicorn",
        },
        "project-fullstack",
    )

    commands = [command for command, _ in sandbox.commands]
    assert any("pip install" in command and "backend/requirements.txt" in command for command in commands)
    assert any("uvicorn backend.main:app" in command and "--port 8000" in command for command in commands)
    assert any("--port 4174" in command for command, _ in sandbox.commands)
    assert any("zeroaxis_preview_gateway.py" in command for command, _ in sandbox.commands)
    assert any(path == daytona_preview.GATEWAY_SCRIPT_PATH for path, _ in sandbox.writes)
    assert result["backend_status"] == "running"
    assert result["api_proxy_status"] == "enabled"
    assert result["backend_url"] is None


def test_daytona_preview_does_not_start_backend_without_requirements(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    install_fake_sdk(monkeypatch, sandbox)

    result = daytona_preview.create_daytona_preview(
        {"index.html": "<h1>Static</h1>", "main.py": "app = object()"},
        "project-static",
    )

    assert result["backend_status"] == "not_detected"
    assert result["api_proxy_status"] == "not_needed"
    assert result["backend_url"] is None
    assert not any("uvicorn" in command for command, _ in sandbox.commands)


def test_backend_requirements_reject_remote_and_pip_options():
    with pytest.raises(daytona_preview.DaytonaPreviewError, match="package names"):
        daytona_preview._validate_backend_requirements("-e git+https://example.test/repo.git")


def test_api_proxy_gateway_script_is_valid_and_restricts_targets():
    compile(daytona_preview.API_PROXY_GATEWAY_SCRIPT, "<preview-gateway>", "exec")
    assert 'parsed.path == "/api" or parsed.path.startswith("/api/")' in daytona_preview.API_PROXY_GATEWAY_SCRIPT
    assert 'HTTPConnection("127.0.0.1", port' in daytona_preview.API_PROXY_GATEWAY_SCRIPT
    assert "urlsplit(self.path)" in daytona_preview.API_PROXY_GATEWAY_SCRIPT
    assert "MAX_REQUEST_BYTES" in daytona_preview.API_PROXY_GATEWAY_SCRIPT


def test_api_proxy_gateway_script_is_valid_and_restricts_targets():
    compile(daytona_preview.API_PROXY_GATEWAY_SCRIPT, "<preview-gateway>", "exec")
    assert 'parsed.path == "/api" or parsed.path.startswith("/api/")' in daytona_preview.API_PROXY_GATEWAY_SCRIPT
    assert 'HTTPConnection("127.0.0.1", port' in daytona_preview.API_PROXY_GATEWAY_SCRIPT
    assert "urlsplit(self.path)" in daytona_preview.API_PROXY_GATEWAY_SCRIPT
    assert "MAX_REQUEST_BYTES" in daytona_preview.API_PROXY_GATEWAY_SCRIPT


def test_daytona_preview_detects_nested_frontend_and_keeps_backend_at_project_root(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    install_fake_sdk(monkeypatch, sandbox)

    result = daytona_preview.create_daytona_preview(
        {
            "README.md": "# Tuition Centre Management System",
            "backend/main.py": "from fastapi import FastAPI\\napp = FastAPI()",
            "backend/requirements.txt": "fastapi\\nuvicorn",
            "frontend/package.json": '{"scripts":{"dev":"vite","build":"vite build"},"dependencies":{"vite":"latest"}}',
            "frontend/src/main.jsx": "import React from 'react';",
            "frontend/index.html": "<div id='root'></div>",
        },
        "project-nested-frontend",
    )

    commands = sandbox.commands
    frontend_cwds = [
        kwargs.get("cwd") for command, kwargs in commands
        if "SHASUMS256.txt" in command
        or "npm install --ignore-scripts" in command
        or "npm run build" in command
        or "npm run dev" in command
    ]
    assert frontend_cwds
    assert set(frontend_cwds) == {"/workspace/zeroaxis/frontend"}
    assert any("uvicorn backend.main:app" in command for command, _ in commands)
    assert any("pip install" in command and kwargs.get("cwd") == "/workspace/zeroaxis" for command, kwargs in commands)
    assert result["build_status"] == "passed"


def test_frontend_root_prefers_frontend_package_over_backend_requirements():
    root, package_path = daytona_preview._detect_frontend_root({
        "backend/requirements.txt": "fastapi",
        "frontend/package.json": '{"scripts":{"dev":"vite"}}',
        "frontend/src/main.jsx": "export default null",
    })
    assert root == "frontend"
    assert package_path == "frontend/package.json"


def test_frontend_root_accepts_nested_static_index():
    root, package_path = daytona_preview._detect_frontend_root({
        "frontend/index.html": "<h1>Hi</h1>",
        "backend/main.py": "app = None",
    })
    assert root == "frontend"
    assert package_path is None



def test_daytona_preview_lifetime_is_configurable_and_bounded(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    monkeypatch.setenv("ZEROAXIS_PREVIEW_LIFETIME_SECONDS", "5400")
    sandbox = FakeSandbox()
    install_fake_sdk(monkeypatch, sandbox)

    result = daytona_preview.create_daytona_preview(
        {"index.html": "<h1>Session</h1>"},
        "project-custom-lifetime",
    )

    assert result["sandbox_lifetime_seconds"] == 5400
    assert result["expires_in_seconds"] == 5400
    assert sandbox.lifecycle == {"timeout_seconds": 5400, "on_timeout": "delete"}

    monkeypatch.setenv("ZEROAXIS_PREVIEW_LIFETIME_SECONDS", "999999")
    assert daytona_preview._preview_lifetime_seconds() == 86400
    monkeypatch.setenv("ZEROAXIS_PREVIEW_LIFETIME_SECONDS", "1")
    assert daytona_preview._preview_lifetime_seconds() == 900



def test_frontend_server_command_supports_start_script_without_dev():
    command = daytona_preview._frontend_server_command(
        {"start": "react-scripts start"},
        "export PATH=/tmp/node/bin:$PATH",
        4173,
        "passed",
    )
    assert "npm start" in command
    assert "HOST=0.0.0.0 PORT=4173" in command


def test_frontend_server_command_uses_preview_when_only_preview_script_exists():
    command = daytona_preview._frontend_server_command(
        {"build": "vite build", "preview": "vite preview"},
        "export PATH=/tmp/node/bin:$PATH",
        4174,
        "passed",
    )
    assert "npm run preview" in command
    assert "--host 0.0.0.0 --port 4174" in command


def test_frontend_server_command_rejects_project_without_start_script():
    with pytest.raises(daytona_preview.DaytonaPreviewError, match="no supported web start script"):
        daytona_preview._frontend_server_command(
            {"build": "vite build"},
            "export PATH=/tmp/node/bin:$PATH",
            4173,
            "passed",
        )


def test_daytona_preview_reports_non_started_sandbox_state(monkeypatch):
    monkeypatch.setenv("DAYTONA_API_KEY", "test-key")
    sandbox = FakeSandbox()
    sandbox.state = "starting"
    install_fake_sdk(monkeypatch, sandbox)

    with pytest.raises(daytona_preview.DaytonaPreviewError, match="state: starting"):
        daytona_preview.create_daytona_preview({"index.html": "<h1>Hi</h1>"}, "project-starting")
