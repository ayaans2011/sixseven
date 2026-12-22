import json

from services.ai_agent import _deterministic_project_file


def test_react_bootstrap_files_are_generated_without_ai_calls():
    package = json.loads(_deterministic_project_file("package.json", "Build a React website"))
    assert package["scripts"]["build"] == "vite build"
    assert "react" in package["dependencies"]
    assert "vite" in package["devDependencies"]

    html = _deterministic_project_file("index.html", "Build a React website")
    assert '<div id="root"></div>' in html
    assert '/src/main.jsx' in html

    entry = _deterministic_project_file("src/main.jsx", "Build a React website")
    assert 'createRoot(rootElement)' in entry
    assert 'import App from "./App.jsx";' in entry
    assert 'import "./styles.css";' in entry


def test_bootstrap_files_are_small_and_valid_text():
    package = _deterministic_project_file("package.json", "Build a React website")
    readme = _deterministic_project_file("README.md", "Build a React website")
    assert len(package) < 1500
    assert "npm run build" in readme
    assert _deterministic_project_file("src/pages.jsx", "Build a React website") is None
