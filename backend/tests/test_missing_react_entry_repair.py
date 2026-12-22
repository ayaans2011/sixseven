import pytest
from fastapi import HTTPException

from services.ai_agent import validate_project_files


def test_adds_missing_vite_entry_when_app_component_exists():
    files = validate_project_files(
        '{"files": {'
        '"package.json": "{\\"scripts\\": {\\"build\\": \\"vite build\\"}}",'
        '"index.html": "<html><body><div id=\\"root\\"></div><script type=\\"module\\" src=\\"/src/main.jsx\\"></script></body></html>",'
        '"src/App.jsx": "export default function App() { return <main>Project content</main>; }",'
        '"src/styles.css": "body { margin: 0; }"'
        '}}'
    )

    assert "src/main.jsx" in files
    assert 'import App from "./App.jsx";' in files["src/main.jsx"]
    assert 'import "./styles.css";' in files["src/main.jsx"]
    assert "createRoot(rootElement)" in files["src/main.jsx"]


def test_does_not_invent_app_when_both_entry_and_component_are_missing():
    with pytest.raises(HTTPException, match="no src/App component"):
        validate_project_files(
            '{"files": {'
            '"package.json": "{\\"scripts\\": {\\"build\\": \\"vite build\\"}}",'
            '"index.html": "<script type=\\"module\\" src=\\"/src/main.jsx\\"></script>"'
            '}}'
        )


def test_existing_vite_entry_is_preserved():
    entry = 'import App from "./App.jsx";'
    files = validate_project_files(
        '{"files": {'
        '"package.json": "{\\"scripts\\": {\\"build\\": \\"vite build\\"}}",'
        '"index.html": "<script type=\\"module\\" src=\\"/src/main.jsx\\"></script>",'
        '"src/main.jsx": "' + entry.replace('"', '\\\"') + '",'
        '"src/App.jsx": "export default function App() { return <main />; }"'
        '}}'
    )
    assert files["src/main.jsx"] == entry
