import pytest

from services.runtime_safety import (
    MAX_RUNTIME_BUNDLE_BYTES,
    runtime_readiness,
    prepare_runtime_bundle,
)


def test_runtime_bundle_is_source_only_and_defaults_to_no_network():
    result = prepare_runtime_bundle({
        "index.html": "<html></html>",
        "src/main.js": "console.log('ready')",
        "node_modules/react/index.js": "excluded",
        ".git/config": "excluded",
    })
    assert set(result["files"]) == {"index.html", "src/main.js"}
    assert result["network_policy"] == "deny-all"
    assert result["timeout_seconds"] == 300
    assert result["file_count"] == 2


@pytest.mark.parametrize("path", [
    "../secret.txt", "/etc/passwd", "C:/private.txt", "src/../../secret.js",
    "src//main.js", "src/./main.js",
])
def test_runtime_bundle_rejects_unsafe_paths(path):
    with pytest.raises(ValueError):
        prepare_runtime_bundle({path: "bad", "index.html": "<html></html>"})


@pytest.mark.parametrize("path", [
    ".env", ".env.local", "config/.env.production", ".npmrc",
    "secrets.json", "id_rsa", "private.pem", "tls.key",
])
def test_runtime_bundle_rejects_secret_files(path):
    with pytest.raises(ValueError):
        prepare_runtime_bundle({path: "secret", "index.html": "<html></html>"})


def test_runtime_bundle_enforces_total_size():
    files = {
        f"src/file{index}.js": "x" * (256 * 1024)
        for index in range(9)
    }
    with pytest.raises(ValueError, match="2 MiB"):
        prepare_runtime_bundle(files)


def test_runtime_readiness_does_not_expose_credentials():
    result = runtime_readiness({
        "RENDER_API_KEY": "do-not-return-this",
        "RENDER_WORKSPACE_ID": "workspace-id",
        "ZEROAXIS_PREVIEW_GATEWAY_URL": "https://preview.example.com",
        "ZEROAXIS_PREVIEW_SIGNING_KEY": "x" * 32,
    }, sdk_available=True)
    assert result["sandbox_provider_configured"] is True
    assert result["preview_gateway_configured"] is True
    assert result["live_preview_available"] is False
    assert "do-not-return-this" not in repr(result)


def test_runtime_readiness_fails_closed_without_gateway_or_credentials():
    result = runtime_readiness({}, sdk_available=False)
    assert result["sandbox_provider_configured"] is False
    assert result["preview_gateway_configured"] is False
    assert result["live_preview_available"] is False
    assert len(result["missing_prerequisites"]) == 3

@pytest.mark.parametrize("url", [
    "http://preview.example.com",
    "https://localhost",
    "https://127.0.0.1",
    "https://192.168.1.10",
    "https://preview.internal",
    "https://user:pass@preview.example.com",
])
def test_runtime_readiness_rejects_unsafe_preview_gateway_urls(url):
    result = runtime_readiness({
        "RENDER_API_KEY": "test-key",
        "RENDER_WORKSPACE_ID": "workspace",
        "ZEROAXIS_PREVIEW_GATEWAY_URL": url,
        "ZEROAXIS_PREVIEW_SIGNING_KEY": "x" * 32,
    }, sdk_available=True)
    assert result["preview_gateway_configured"] is False
    assert result["live_preview_available"] is False
