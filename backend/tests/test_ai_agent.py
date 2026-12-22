import json
import pytest
from fastapi import HTTPException

from services.ai_agent import validate_project_files


def test_validate_project_files_repairs_literal_newlines_inside_json_strings():
    from services.ai_agent import validate_project_files

    raw = """{"files":{"index.html":"<html>
<body>hello</body>
</html>"}}"""
    result = validate_project_files(raw)
    assert result["index.html"] == "<html>\n<body>hello</body>\n</html>"


def test_validate_project_files_accepts_basic_static_project():
    result = validate_project_files(json.dumps({"files": {
        "index.html": "<!doctype html><html><body>Hi</body></html>",
        "styles.css": "body { color: black; }",
        "src/main.js": "console.log('ready')",
    }}))
    assert set(result) == {"index.html", "styles.css", "src/main.js"}


@pytest.mark.parametrize("path", ["../secret.txt", "/tmp/file.html", "src/../../x.js", ".env", ".env.local", "run.sh", "C:/secret.js"])
def test_validate_project_files_rejects_unsafe_or_disallowed_paths(path):
    with pytest.raises(HTTPException):
        validate_project_files(json.dumps({"files": {path: "x", "index.html": "ok"}}))


def test_validate_project_files_rejects_non_json():
    with pytest.raises(HTTPException) as exc:
        validate_project_files("not json")
    assert exc.value.status_code == 502


def test_validate_project_files_requires_entry_file():
    with pytest.raises(HTTPException):
        validate_project_files(json.dumps({"files": {"styles.css": "body{}"}}))


def test_validate_project_files_accepts_fenced_json():
    raw = '```json\n{"files":{"index.html":"<html></html>"}}\n```'
    assert "index.html" in validate_project_files(raw)


def test_validate_project_files_accepts_python_project():
    result = validate_project_files(json.dumps({"files": {
        "main.py": "print('hello')",
        "requirements.txt": "fastapi",
        "src/app.py": "app = None",
    }}))
    assert "main.py" in result


def test_validate_project_files_accepts_go_project():
    result = validate_project_files(json.dumps({"files": {
        "go.mod": "module example",
        "main.go": "package main",
    }}))
    assert "main.go" in result



def test_validate_project_files_accepts_json_with_provider_preamble():
    raw = 'Here is the project JSON:\\n{"files":{"index.html":"<html></html>"}}'
    assert "index.html" in validate_project_files(raw)


def test_validate_project_files_rejects_json_without_files_object():
    with pytest.raises(HTTPException) as exc:
        validate_project_files('{"message":"done"}')
    assert exc.value.status_code == 502


def test_generate_project_files_retries_invalid_provider_output(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
    responses = iter([
        ('{"files":{"index.html":"Home page"}}', usage, "gemini", "test-model"),
        ("I created your project! this is not valid JSON", usage, "gemini", "test-model"),
        ('{"files":{"index.html":"<html><body>Recovered</body></html>"}}', usage, "gemini", "test-model"),
    ])
    monkeypatch.setattr(
        ai_agent,
        "_request_project_json",
        lambda prompt, *args, **kwargs: next(responses),
    )
    result = ai_agent.generate_project_files("Create a simple website with a home page.")
    assert "index.html" in result
    assert "Recovered" in result["index.html"]




def test_generate_project_files_recovers_one_complete_fenced_source_file(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 3, "output_tokens": 4, "total_tokens": 7}
    fenced_source = "```jsx" + chr(10) + "export function HomeIcon(){ return <svg aria-hidden='true' />; }" + chr(10) + "```"
    responses = iter([
        ('{"files":{"index.html":"HTML entry","src/components/icons.jsx":"Icon components"}}', usage, "velona-fallback", "glm5.3"),
        ('{"files":{"index.html":"<!doctype html><html><body>App</body></html>"}}', usage, "velona-fallback", "glm5.3"),
        (fenced_source, usage, "velona-fallback", "glm5.3"),
    ])
    monkeypatch.setattr(ai_agent, "_request_project_json", lambda prompt, *args, **kwargs: next(responses))

    result = ai_agent.generate_project_files("Create a simple website with a reusable home icon.")

    assert "index.html" in result
    assert "src/components/icons.jsx" in result
    assert "export function HomeIcon" in result["src/components/icons.jsx"]


def test_fenced_source_recovery_rejects_unclosed_or_multiple_blocks():
    from services.ai_agent import _recover_fenced_single_file

    unclosed = "```jsx" + chr(10) + "export default 1;"
    multiple = "```js" + chr(10) + "const a=1;" + chr(10) + "``` and ```js" + chr(10) + "const b=2;" + chr(10) + "```"
    assert _recover_fenced_single_file(unclosed) is None
    assert _recover_fenced_single_file(multiple) is None

def test_generate_project_files_prompts_for_small_modular_files(monkeypatch):
    import services.ai_agent as ai_agent

    prompts = []
    usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    responses = iter([
        ('{"files":{"index.html":"HTML application shell","src/App.jsx":"Main application entry","src/components/Hero.jsx":"Hero section"}}', usage, "gemini", "test-model"),
        ('{"files":{"index.html":"<!doctype html><html><body><div id=\\"root\\"></div></body></html>"}}', usage, "gemini", "test-model"),
        ("""{"files":{"src/App.jsx":"const React = require('react'); export default function App(){return <main><Hero /></main>}"}}""", usage, "gemini", "test-model"),
        ('{"files":{"src/components/Hero.jsx":"export default function Hero(){return <h1>Welcome</h1>}"}}', usage, "gemini", "test-model"),
    ])

    def fake_request(prompt, *args, **kwargs):
        prompts.append(prompt)
        return next(responses)

    monkeypatch.setattr(ai_agent, "_request_project_json", fake_request)
    ai_agent.generate_project_files("Create a multi-section React website")

    manifest_prompt = prompts[0]
    app_prompt = prompts[2]
    assert "NEVER put the entire interface into one App.jsx/App.tsx file" in manifest_prompt
    assert "no planned source file should need more than about 1,500 output tokens" in manifest_prompt
    assert "about 120 lines maximum" in app_prompt
    assert "Never place the whole website in App.jsx/App.tsx" in app_prompt

def test_request_project_json_includes_design_brief_for_website(monkeypatch):
    from types import SimpleNamespace
    import services.ai_agent as ai_agent

    captured = {}
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.delenv("AI_MODEL", raising=False)

    def fake_post(url, **kwargs):
        captured["payload"] = kwargs["json"]
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"candidates": [{"content": {"parts": [{"text": '{"files":{"index.html":"<html></html>"}}'}]}}]},
        )

    monkeypatch.setattr(ai_agent.requests, "post", fake_post)
    result = ai_agent._request_project_json("Create a clean business website")
    system_text = captured["payload"]["systemInstruction"]["parts"][0]["text"]

    assert "VISUAL DESIGN BRIEF" in system_text
    assert "design_tokens" in system_text
    assert "index.html" in result



def test_request_project_json_surfaces_rate_limit_without_retry(monkeypatch):
    from types import SimpleNamespace
    import services.ai_agent as ai_agent

    calls = []
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "test-key")
    monkeypatch.delenv("AI_MODEL", raising=False)

    def fake_post(url, **kwargs):
        calls.append(url)
        return SimpleNamespace(
            status_code=429,
            headers={"Retry-After": "45"},
            json=lambda: {"error": {"message": "rate limit reached"}},
        )

    monkeypatch.setattr(ai_agent.requests, "post", fake_post)
    with pytest.raises(HTTPException) as exc:
        ai_agent._request_project_json("Create a small website")
    assert exc.value.status_code == 429
    assert "45 seconds" in exc.value.detail
    assert len(calls) == 1


def test_generate_project_files_does_not_relabel_rate_limit_as_invalid_structure(monkeypatch):
    import services.ai_agent as ai_agent

    def rate_limited(_prompt, *args, **kwargs):
        raise HTTPException(status_code=429, detail="Please wait before retrying.")

    monkeypatch.setattr(ai_agent, "_request_project_json", rate_limited)
    with pytest.raises(HTTPException) as exc:
        ai_agent.generate_project_files("Create a small website")
    assert exc.value.status_code == 429
    assert exc.value.detail == "Please wait before retrying."


def test_request_project_json_supports_aicredits(monkeypatch):
    from types import SimpleNamespace
    import services.ai_agent as ai_agent

    captured = {}
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "test-aicredits-key")
    monkeypatch.setenv("AICREDITS_MODEL", "openai/gpt-oss-120b")

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured["headers"] = kwargs["headers"]
        captured["payload"] = kwargs["json"]
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"choices": [{"message": {"content": '{"files":{"index.html":"<html></html>"}}'}}]},
        )

    monkeypatch.setattr(ai_agent.requests, "post", fake_post)
    result = ai_agent._request_project_json("Create a small website")

    assert captured["url"] == "https://api.aicredits.in/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer test-aicredits-key"
    assert captured["payload"]["model"] == "openai/gpt-oss-120b"
    assert "index.html" in result


def test_aicredits_does_not_use_groq_fallback(monkeypatch):
    from types import SimpleNamespace
    import services.ai_agent as ai_agent

    calls = []
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "test-aicredits-key")
    monkeypatch.setenv("AICREDITS_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setenv("AI_ALLOW_GROQ_FALLBACK", "true")

    def fake_post(url, **kwargs):
        calls.append(url)
        return SimpleNamespace(
            status_code=429,
            headers={"Retry-After": "30"},
            json=lambda: {"error": {"message": "rate limited"}},
        )

    monkeypatch.setattr(ai_agent.requests, "post", fake_post)
    with pytest.raises(HTTPException) as exc:
        ai_agent._request_project_json("Create a small website")

    assert exc.value.status_code == 429
    assert len(calls) == 1
    assert all("groq.com" not in url for url in calls)



def test_aicredits_model_ignores_legacy_ai_model_and_defaults_to_qwen(monkeypatch):
    import services.ai_agent as ai_agent

    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AI_MODEL", "openai/gpt-oss-120b")
    monkeypatch.delenv("AICREDITS_MODEL", raising=False)

    assert ai_agent.resolve_provider_model("aicredits", "openai/gpt-oss-120b") == "qwen/qwen3-coder"


def test_aicredits_migrates_old_qwen_model_id(monkeypatch):
    import services.ai_agent as ai_agent

    monkeypatch.setenv("AICREDITS_MODEL", "qwen/qwen3-coder-480b")
    assert ai_agent.resolve_provider_model("aicredits", "") == "qwen/qwen3-coder"





def test_output_token_limit_is_bounded(monkeypatch):
    import services.ai_agent as ai_agent

    monkeypatch.setenv("AI_MAX_OUTPUT_TOKENS", "50000")
    assert ai_agent.get_max_output_tokens() == 16000
    monkeypatch.setenv("AI_MAX_OUTPUT_TOKENS", "100")
    assert ai_agent.get_max_output_tokens() == 1024



def test_request_project_json_uses_canonical_qwen_even_if_legacy_model_is_set(monkeypatch):
    from types import SimpleNamespace
    import services.ai_agent as ai_agent

    captured = {}
    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AI_API_KEY", "legacy-key")
    monkeypatch.setenv("AICREDITS_API_KEY", "aicredits-key")
    monkeypatch.setenv("AI_MODEL", "openai/gpt-oss-120b")
    monkeypatch.delenv("AICREDITS_MODEL", raising=False)

    def fake_post(url, **kwargs):
        captured["model"] = kwargs["json"]["model"]
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"choices": [{"message": {"content": '{"files":{"index.html":"<html></html>"}}'}}]},
        )

    monkeypatch.setattr(ai_agent.requests, "post", fake_post)
    assert "index.html" in ai_agent._request_project_json("Create a small website")
    assert captured["model"] == "qwen/qwen3-coder"


def test_aicredits_model_not_found_returns_configuration_error(monkeypatch):
    from types import SimpleNamespace
    import services.ai_agent as ai_agent

    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "test-key")
    monkeypatch.setenv("AICREDITS_MODEL", "qwen/qwen3-coder")

    def fake_post(url, **kwargs):
        return SimpleNamespace(
            status_code=404,
            headers={},
            json=lambda: {"error": {"message": "model not found"}},
        )

    monkeypatch.setattr(ai_agent.requests, "post", fake_post)
    with pytest.raises(HTTPException) as exc:
        ai_agent._request_project_json("Create a small website")
    assert exc.value.status_code == 503
    assert "AICREDITS_MODEL" in exc.value.detail


def test_validate_project_files_accepts_larger_multi_file_project():
    files = {"index.html": "<html></html>"}
    files.update({f"src/component_{i}.tsx": f"export default function C{i}() {{ return null; }}" for i in range(1, 50)})
    result = validate_project_files(json.dumps({"files": files}))
    assert len(result) == 50


def test_validate_project_files_accepts_common_framework_and_config_files():
    result = validate_project_files(json.dumps({"files": {
        "package.json": '{"scripts":{"build":"vite build"}}',
        "index.html": "<div id='root'></div>",
        "vite.config.ts": "export default {}",
        "src/App.vue": "<template><main>Hello</main></template>",
        ".gitignore": "node_modules\\n",
        "Dockerfile": "FROM node:22",
    }}))
    assert "src/App.vue" in result
    assert "Dockerfile" in result


def test_architecture_guidance_selects_requested_framework():
    from services.ai_agent import build_project_architecture_guidance
    guidance = build_project_architecture_guidance("Build a FastAPI backend with routers and services")
    assert "FastAPI" in guidance
    assert "routers" in guidance


def test_generate_project_files_retries_invalid_manifest_and_accumulates_usage(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 2, "output_tokens": 3, "total_tokens": 5}
    responses = iter([
        ('{"files":[]}', usage, "gemini", "test-model"),
        ('{"files":{"index.html":"Home page"}}', usage, "gemini", "test-model"),
        ('{"files":{"index.html":"<html><body>Recovered</body></html>"}}', usage, "gemini", "test-model"),
    ])
    prompts = []

    def fake_request(prompt, *args, **kwargs):
        prompts.append(prompt)
        assert kwargs.get("return_usage") is True
        return next(responses)

    monkeypatch.setattr(ai_agent, "_request_project_json", fake_request)
    files, total_usage, provider, model = ai_agent.generate_project_files(
        "Create a simple website.", return_usage=True
    )

    assert "Recovered" in files["index.html"]
    assert len(prompts) == 3
    assert 'IMPORTANT: Output exactly one valid JSON object. Its "files" value' in prompts[1]
    assert total_usage == {"input_tokens": 6, "output_tokens": 9, "total_tokens": 15}
    assert provider == "gemini"
    assert model == "test-model"


def test_generate_project_files_normalizes_list_manifest(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    responses = iter([
        ('{"files":[{"path":"index.html","purpose":"Home page"}]}', usage, "gemini", "test-model"),
        ('{"files":{"index.html":"<html><body>List plan</body></html>"}}', usage, "gemini", "test-model"),
    ])
    monkeypatch.setattr(
        ai_agent, "_request_project_json",
        lambda prompt, *args, **kwargs: next(responses),
    )

    files = ai_agent.generate_project_files("Create a simple website.")
    assert "List plan" in files["index.html"]


def test_generate_project_files_returns_clear_error_after_two_invalid_manifests(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    responses = iter([
        ('{"message":"not a plan"}', usage, "gemini", "test-model"),
        ('{"files":[]}', usage, "gemini", "test-model"),
    ])
    monkeypatch.setattr(
        ai_agent, "_request_project_json",
        lambda prompt, *args, **kwargs: next(responses),
    )

    with pytest.raises(HTTPException) as exc:
        ai_agent.generate_project_files("Create a simple website.")
    assert exc.value.status_code == 502
    assert "after two attempts" in exc.value.detail



def test_generate_project_files_escalates_token_budget_after_truncated_file(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 2, "output_tokens": 3, "total_tokens": 5}
    responses = iter([
        ('{"files":{"index.html":"Home page"}}', usage, "gemini", "test-model"),
        ('{"files":{"index.html":"<html><body>unfinished', usage, "gemini", "test-model"),
        ('{"files":{"index.html":"<!doctype html><html><body>Complete page</body></html>"}}', usage, "gemini", "test-model"),
    ])
    budgets = []

    def fake_request(prompt, max_output_tokens=None, return_usage=False):
        budgets.append(max_output_tokens)
        assert return_usage is True
        return next(responses)

    monkeypatch.setattr(ai_agent, "_request_project_json", fake_request)
    files, total_usage, provider, model = ai_agent.generate_project_files(
        "Create a website.", max_output_tokens=16000, return_usage=True
    )

    assert "Complete page" in files["index.html"]
    assert budgets == [4096, 4096, 16000]
    # Usage from the failed/truncated response is still counted.
    assert total_usage == {"input_tokens": 6, "output_tokens": 9, "total_tokens": 15}
    assert provider == "gemini"
    assert model == "test-model"


def test_generate_project_files_never_exceeds_hard_output_budget(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    responses = iter([
        ('{"files":{"index.html":"Home"}}', usage, "gemini", "test-model"),
        ('{"files":{"index.html":"<html>unfinished', usage, "gemini", "test-model"),
        ('{"files":{"index.html":"<html>Complete</html>"}}', usage, "gemini", "test-model"),
    ])
    budgets = []

    def fake_request(prompt, max_output_tokens=None, return_usage=False):
        budgets.append(max_output_tokens)
        return next(responses)

    monkeypatch.setattr(ai_agent, "_request_project_json", fake_request)
    result = ai_agent.generate_project_files("Create a website.", max_output_tokens=50000)
    assert "index.html" in result
    assert budgets == [4096, 4096, 16000]


def test_generation_error_classifier_does_not_retry_output_limit():
    import services.ai_agent as ai_agent

    error = HTTPException(
        status_code=502,
        detail="The AI response reached its output limit before the project was complete.",
    )
    assert ai_agent._generation_error_code(error.status_code, error.detail) == "output_limit_reached"
    assert ai_agent._is_retryable_generation_error(error) is False


def test_generate_project_files_retries_manifest_output_limit_once(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 2, "output_tokens": 3, "total_tokens": 5}
    calls = []

    def fake_request(prompt, max_output_tokens=None, return_usage=False):
        calls.append((prompt, max_output_tokens))
        if len(calls) == 1:
            raise HTTPException(
                status_code=502,
                detail="The AI response reached its output limit before the project was complete.",
            )
        if len(calls) == 2:
            return ('{"files":{"index.html":"Home page"}}', usage, "mock", "test-model")
        return ('{"files":{"index.html":"<html><body>Recovered</body></html>"}}', usage, "mock", "test-model")

    monkeypatch.setattr(ai_agent, "_request_project_json", fake_request)
    files = ai_agent.generate_project_files("Create a large website.", max_output_tokens=16000)
    assert "Recovered" in files["index.html"]
    assert [budget for _, budget in calls] == [4096, 16000, 4096]
    assert "COMPACT MANIFEST RECOVERY" in calls[1][0]


def test_generate_project_files_stops_after_two_manifest_output_limits(monkeypatch):
    import services.ai_agent as ai_agent

    calls = []

    def max_tokens(_prompt, max_output_tokens=None, return_usage=False):
        calls.append(max_output_tokens)
        raise HTTPException(
            status_code=502,
            detail="The AI response reached its output limit before the project was complete. The configured token ceiling was reached.",
        )

    monkeypatch.setattr(ai_agent, "_request_project_json", max_tokens)
    with pytest.raises(HTTPException) as exc:
        ai_agent.generate_project_files("Create a large website.", max_output_tokens=16000)
    assert "after two attempts" in exc.value.detail
    assert calls == [4096, 16000]


def test_request_project_json_detects_openai_compatible_length_finish_reason(monkeypatch):
    from types import SimpleNamespace
    import services.ai_agent as ai_agent

    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "test-key")
    monkeypatch.delenv("AI_MODEL", raising=False)
    monkeypatch.setattr(
        ai_agent.requests,
        "post",
        lambda *_args, **_kwargs: SimpleNamespace(
            status_code=200,
            json=lambda: {
                "choices": [{"finish_reason": "length", "message": {"content": '{"files":{}}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 100, "total_tokens": 110},
            },
        ),
    )

    with pytest.raises(HTTPException) as exc:
        ai_agent._request_project_json("Create a project.", max_output_tokens=2048)
    assert exc.value.status_code == 502
    assert "output limit" in exc.value.detail



def test_output_limit_uses_compact_recovery_attempt(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    calls = []

    def fake_request(prompt, max_output_tokens=None, return_usage=False):
        calls.append((prompt, max_output_tokens))
        if len(calls) == 1:
            return ('{"files":{"index.html":"home page"}}', usage, "mock", "test-model")
        if len(calls) == 2:
            raise HTTPException(
                status_code=502,
                detail="The AI response reached its output limit before the project was complete.",
            )
        if "COMPACT RECOVERY" in prompt:
            return ('{"files":{"index.html":"<html><body>Compact complete</body></html>"}}', usage, "mock", "test-model")
        raise AssertionError("compact recovery instruction missing")

    monkeypatch.setattr(ai_agent, "_request_project_json", fake_request)
    files = ai_agent.generate_project_files("Create a website.", max_output_tokens=8192)
    assert "Compact complete" in files["index.html"]
    # One manifest request, one initial file request, then one compact recovery.
    assert len(calls) == 3
    assert "COMPACT RECOVERY" in calls[2][0]


def test_generate_project_files_persists_each_completed_file(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    responses = iter([
        ('{"files":{"index.html":"home","about.html":"about"}}', usage, "mock", "test-model"),
        ('{"files":{"index.html":"<html><body>Home</body></html>"}}', usage, "mock", "test-model"),
        ('{"files":{"about.html":"<html><body>About</body></html>"}}', usage, "mock", "test-model"),
    ])
    checkpoints = []
    monkeypatch.setattr(ai_agent, "_request_project_json", lambda *_args, **_kwargs: next(responses))
    files = ai_agent.generate_project_files(
        "Create a small website.", on_file_complete=lambda path, content, all_files: checkpoints.append(dict(all_files))
    )
    assert set(files) == {"index.html", "about.html"}
    assert [len(item) for item in checkpoints] == [1, 2]


def test_generate_project_files_skips_checkpointed_files(monkeypatch):
    import services.ai_agent as ai_agent

    usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    calls = []
    def fake_request(prompt, *args, **kwargs):
        calls.append(prompt)
        return ('{"files":{"index.html":"home"}}', usage, "mock", "test-model")
    monkeypatch.setattr(ai_agent, "_request_project_json", fake_request)
    files = ai_agent.generate_project_files(
        "Create a website.", existing_files={"index.html": "<html><body>Saved checkpoint</body></html>"}
    )
    assert "Saved checkpoint" in files["index.html"]
    assert len(calls) == 1


def test_velona_fallback_uses_configured_model(monkeypatch):
    from types import SimpleNamespace
    import services.ai_agent as ai_agent

    monkeypatch.setenv("AI_ALLOW_VELONA_FALLBACK", "true")
    monkeypatch.setenv("VELONA_API_KEY", "velona-test-key")
    monkeypatch.setenv("VELONA_MODEL", "deepseek/deepseek-v4-flash")
    monkeypatch.setenv("VELONA_BASE_URL", "https://velona.in/v1")
    captured = {}

    class FakeResponse:
        status_code = 200
        headers = {}

        @staticmethod
        def json():
            return {
                "choices": [{"message": {"content": '{"files":{"index.html":"<html>Velona</html>"}}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5},
            }

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(ai_agent.requests, "post", fake_post)
    response, model = ai_agent._request_velona_fallback("Build a site", "Return JSON", 6000)

    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"].startswith('{"files"')
    assert model == "deepseek/deepseek-v4-flash"
    assert captured["url"] == "https://velona.in/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer velona-test-key"
    assert captured["json"]["max_completion_tokens"] == 6000


def test_velona_fallback_requires_key_and_can_be_disabled(monkeypatch):
    import services.ai_agent as ai_agent

    monkeypatch.delenv("AI_ALLOW_VELONA_FALLBACK", raising=False)
    monkeypatch.delenv("VELONA_API_KEY", raising=False)
    assert ai_agent.velona_fallback_enabled() is False
    monkeypatch.setenv("VELONA_API_KEY", "velona-test-key")
    assert ai_agent.velona_fallback_enabled() is True
    monkeypatch.setenv("AI_ALLOW_VELONA_FALLBACK", "false")
    assert ai_agent.velona_fallback_enabled() is False


def test_aicredits_rate_limit_falls_back_to_velona(monkeypatch):
    from types import SimpleNamespace
    import services.ai_agent as ai_agent

    monkeypatch.setenv("AI_PROVIDER", "aicredits")
    monkeypatch.setenv("AICREDITS_API_KEY", "primary-test-key")
    monkeypatch.setenv("AICREDITS_MODEL", "test-primary")
    monkeypatch.setenv("AI_ALLOW_VELONA_FALLBACK", "true")
    monkeypatch.setenv("VELONA_API_KEY", "velona-test-key")
    monkeypatch.setenv("VELONA_MODEL", "deepseek/deepseek-v4-flash")

    responses = iter([
        SimpleNamespace(status_code=429, headers={"Retry-After": "1"},
                        json=lambda: {"error": {"message": "rate limited"}}),
        SimpleNamespace(status_code=200, headers={},
                        json=lambda: {"choices": [{
                            "finish_reason": "stop",
                            "message": {"content": '{"files":{"index.html":"<html>Velona recovered</html>"}}'},
                        }], "usage": {"prompt_tokens": 3, "completion_tokens": 5, "total_tokens": 8}}),
    ])
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return next(responses)

    monkeypatch.setattr(ai_agent.requests, "post", fake_post)
    content, usage, provider, model = ai_agent._request_project_json(
        "Create a small website", return_usage=True
    )

    assert "Velona recovered" in content
    assert provider == "velona-fallback"
    assert model == "deepseek/deepseek-v4-flash"
    assert usage["total_tokens"] == 8
    assert calls[1][0] == "https://velona.in/v1/chat/completions"


def test_invalid_react_manifest_uses_deterministic_plan_without_second_paid_plan_call(monkeypatch):
    import services.ai_agent as ai_agent

    prompt = "Build a complete React and Vite e-commerce website with multiple pages."
    fallback = ai_agent._fallback_project_manifest(prompt)
    assert fallback is not None
    assert "package.json" in fallback
    assert "src/main.jsx" in fallback
    assert "src/pages.jsx" in fallback

    calls = []

    def invalid_manifest(*_args, **_kwargs):
        calls.append("manifest")
        raise HTTPException(status_code=502, detail="The AI returned malformed project JSON. Please retry.")

    monkeypatch.setattr(ai_agent, "_request_project_json", invalid_manifest)
    result = ai_agent.generate_project_files(prompt, existing_files=fallback)

    # Existing checkpoints stand in for files already generated. The invalid
    # manifest must be recovered without making a second paid planning request.
    assert result == fallback
    assert calls == ["manifest"]


def test_fallback_manifest_is_not_used_for_non_web_projects():
    from services.ai_agent import _fallback_project_manifest

    assert _fallback_project_manifest("Build a command-line CSV processor in Python") is None
