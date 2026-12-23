import json
import sys
from types import SimpleNamespace

from services import ai_agent, daytona_browser, daytona_preview


USAGE = {"input_tokens": 12, "output_tokens": 24, "total_tokens": 36}


class PipelineSandbox:
    id = "pipeline-sandbox"
    state = "started"

    def __init__(self):
        self.writes = []
        self.commands = []
        self.report = {
            "status": "passed",
            "http_status": 200,
            "body_text_length": 14,
            "visible_content_count": 2,
            "page_errors": [],
            "console_errors": [],
            "viewport_results": [
                {"viewport": 390, "document": 390, "horizontal_overflow": False},
                {"viewport": 1280, "document": 1280, "horizontal_overflow": False},
            ],
            "visual_audit": {"score": 94, "findings": []},
            "screenshot_base64": "c2NyZWVuc2hvdA==",
        }
        self.fs = SimpleNamespace(write_text=self.write_text, mkdir=lambda _path: None, read_text=self.read_text)
        self.process = SimpleNamespace(run=self.run, start=lambda *_args, **_kwargs: SimpleNamespace())
        self.ports = SimpleNamespace(
            is_in_use=lambda port: port in {
                daytona_preview.PREVIEW_PORT,
                daytona_preview.FRONTEND_UPSTREAM_PORT,
                daytona_preview.BACKEND_PORT,
                4173,
            },
            signed_preview_link=lambda *_args, **_kwargs: SimpleNamespace(url="https://preview.example.test/project"),
        )

    def write_text(self, path, content):
        self.writes.append((path, content))

    def read_text(self, _path):
        return json.dumps(self.report)

    def run(self, command, **_kwargs):
        self.commands.append(command)
        return SimpleNamespace(exit_code=0, stderr="", output="")

    def update_lifecycle_policy(self, **_kwargs):
        return None


class PipelineDaytona:
    def __init__(self, sandbox):
        self.sandbox = sandbox
        self.v2 = SimpleNamespace(
            create=lambda **_kwargs: sandbox,
            get=lambda _sandbox_id: sandbox,
            delete=lambda *_args, **_kwargs: None,
        )

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_generated_react_project_flows_through_preview_and_browser_validation(monkeypatch):
    """Exercise generation -> validated file map -> isolated build -> browser report."""
    manifest = {
        "files": {
            "package.json": "React/Vite project manifest",
            "index.html": "Vite HTML entry point",
            "src/main.jsx": "React application entry point",
            "src/App.jsx": "Main responsive application component",
        }
    }
    generated = {
        "package.json": '{"scripts":{"build":"vite build","dev":"vite --host 0.0.0.0"},"dependencies":{"@vitejs/plugin-react":"latest","vite":"latest","react":"latest","react-dom":"latest"},"devDependencies":{}}',
        "index.html": '<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>Pipeline test</title></head><body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body></html>',
        "src/main.jsx": 'import React from "react"; import { createRoot } from "react-dom/client"; import App from "./App"; createRoot(document.getElementById("root")).render(<App />);',
        "src/App.jsx": 'export default function App(){ return <main><h1>Pipeline ready</h1><button type="button">Open menu</button></main>; }',
    }
    requests = []

    def fake_provider(prompt, max_output_tokens=None, return_usage=False):
        requests.append((prompt, max_output_tokens))
        if '"relative/path.ext":"one-sentence purpose"' in prompt:
            result = json.dumps(manifest)
        else:
            path = next(path for path in generated if f"FILE: {path}" in prompt)
            result = json.dumps({"files": {path: generated[path]}})
        return (result, USAGE, "mock-provider", "mock-model") if return_usage else result

    monkeypatch.setattr(ai_agent, "_request_project_json", fake_provider)
    files, usage, provider, model = ai_agent.generate_project_files(
        "Build a small responsive React Vite website.", max_output_tokens=16000, return_usage=True
    )
    assert files == generated
    assert usage["total_tokens"] == 36 * len(generated | {"manifest": "plan"})
    assert provider == "mock-provider"
    assert model == "mock-model"
    assert len(requests) == len(generated) + 1

    sandbox = PipelineSandbox()
    client = PipelineDaytona(sandbox)
    monkeypatch.setenv("DAYTONA_API_KEY", "test-daytona-key")
    monkeypatch.setitem(sys.modules, "daytona", SimpleNamespace(Daytona=lambda: client))

    preview = daytona_preview.create_daytona_preview(files, "pipeline-project")
    assert preview["build_status"] == "passed"
    assert preview["preview_url"] == "https://preview.example.test/project"
    assert any("npm run build" in command for command in sandbox.commands)
    assert any(path.endswith("/src/App.jsx") for path, _ in sandbox.writes)

    browser_report = daytona_browser.run_daytona_browser_tests(preview["sandbox_id"])
    assert browser_report["status"] == "passed"
    assert browser_report["visual_audit"]["score"] >= 70
    assert browser_report["sandbox_isolated"] is True
    assert browser_report["screenshot_base64"] == "c2NyZWVuc2hvdA=="
