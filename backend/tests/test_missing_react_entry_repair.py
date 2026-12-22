import json

import pytest
from fastapi import HTTPException

from services.ai_agent import validate_project_files


def test_adds_missing_vite_entry_when_app_component_exists():
    source_files = {
        "package.json": '{"scripts": {"build": "vite build"}}',
        "index.html": '<html><body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body></html>',
        "src/App.jsx": "export default function App() { return <main>Project content</main>; }",
        "src/styles.css": "body { margin: 0; }",
    }
    files = validate_project_files(json.dumps({"files": source_files}))

    assert "src/main.jsx" in files
    assert 'import App from "./App.jsx";' in files["src/main.jsx"]
    assert 'import "./styles.css";' in files["src/main.jsx"]
    assert "createRoot(rootElement)" in files["src/main.jsx"]


def test_does_not_invent_app_when_both_entry_and_component_are_missing():
    source_files = {
        "package.json": '{"scripts": {"build": "vite build"}}',
        "index.html": '<script type="module" src="/src/main.jsx"></script>',
    }
    with pytest.raises(HTTPException, match="no src/App component"):
        validate_project_files(json.dumps({"files": source_files}))


def test_existing_vite_entry_is_preserved():
    entry = 'import App from "./App.jsx";'
    source_files = {
        "package.json": '{"scripts": {"build": "vite build"}}',
        "index.html": '<script type="module" src="/src/main.jsx"></script>',
        "src/main.jsx": entry,
        "src/App.jsx": "export default function App() { return <main />; }",
    }
    files = validate_project_files(json.dumps({"files": source_files}))
    assert files["src/main.jsx"] == entry


def test_static_project_redirects_missing_vite_entry_to_existing_app_js():
    source_files = {
        "index.html": '<html><body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body></html>',
        "styles.css": "body { margin: 0; }",
        "app.js": 'document.getElementById("root").textContent = "App loaded";',
        "README.md": "Static website",
    }
    files = validate_project_files(json.dumps({"files": source_files}))

    assert 'src="./app.js"' in files["index.html"]
    assert files["app.js"] == source_files["app.js"]
