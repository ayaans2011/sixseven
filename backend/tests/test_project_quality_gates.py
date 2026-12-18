import json

import pytest
from fastapi import HTTPException

from services.ai_agent import (
    MAX_FILE_CHARS,
    MAX_PROJECT_FILES,
    build_project_architecture_guidance,
    validate_project_files,
)


def _payload(files):
    return json.dumps({"files": files})


def test_accepts_nested_react_frontend_and_fastapi_backend():
    files = {
        "frontend/package.json": '{"scripts":{"build":"vite build"}}',
        "frontend/src/main.jsx": 'import App from "./App";',
        "frontend/src/App.jsx": "export default function App(){ return <main>Hello</main> }",
        "backend/main.py": "from fastapi import FastAPI\napp = FastAPI()",
        "backend/requirements.txt": "fastapi",
    }

    result = validate_project_files(_payload(files))

    assert result == files
    assert "frontend/src/App.jsx" in result
    assert "backend/main.py" in result


@pytest.mark.parametrize(
    "path",
    [
        "../outside.py",
        "frontend/../../outside.js",
        "/absolute/index.html",
        "C:/outside/main.py",
        "frontend//src/App.jsx",
    ],
)
def test_rejects_unsafe_project_paths(path):
    with pytest.raises(HTTPException, match="unsafe file path"):
        validate_project_files(_payload({path: "not safe"}))


@pytest.mark.parametrize("path", [".env", ".env.local", "backend/.env.production"])
def test_rejects_environment_secret_files(path):
    with pytest.raises(HTTPException, match="file type is not allowed"):
        validate_project_files(_payload({path: "SECRET=value"}))


def test_rejects_unrecognised_file_extension():
    with pytest.raises(HTTPException, match="file type is not allowed"):
        validate_project_files(_payload({"index.html": "<main>ok</main>", "payload.bin": "x"}))


def test_rejects_missing_recognised_entry_file():
    with pytest.raises(HTTPException, match="recognised entry file"):
        validate_project_files(_payload({"src/App.jsx": "export default function App(){}"}))


def test_rejects_file_exceeding_per_file_limit():
    with pytest.raises(HTTPException, match="file is too large"):
        validate_project_files(_payload({"main.py": "x" * (MAX_FILE_CHARS + 1)}))


def test_rejects_more_than_maximum_file_count():
    files = {"src/file_{}.js".format(i): "export {};".format(i) for i in range(MAX_PROJECT_FILES + 1)}
    files["index.html"] = "<main>entry</main>"
    with pytest.raises(HTTPException, match="between 1 and"):
        validate_project_files(_payload(files))


def test_rejects_malformed_or_missing_files_object():
    with pytest.raises(HTTPException, match="malformed project JSON"):
        validate_project_files("not json")
    with pytest.raises(HTTPException, match="files object"):
        validate_project_files('{"project":{}}')


def test_architecture_guidance_matches_requested_stack():
    guidance = build_project_architecture_guidance(
        "Build a React Vite frontend with a FastAPI backend"
    )

    assert "React + Vite" in guidance
    assert "FastAPI" in guidance
    assert "relative local imports" in guidance or "PROJECT ARCHITECTURE CONTRACT" in guidance
    assert "README" in guidance
