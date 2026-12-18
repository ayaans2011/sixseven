"""Fail-closed input and capability checks for the future isolated app runtime.

This module does not execute project code or create Render resources. It prepares
small source-only bundles and makes runtime prerequisites explicit.
"""
import importlib.util
import ipaddress
import os
import re
from pathlib import PurePosixPath
from typing import Mapping, Optional
from urllib.parse import urlparse

MAX_RUNTIME_FILES = 30
MAX_RUNTIME_FILE_BYTES = 256 * 1024
MAX_RUNTIME_BUNDLE_BYTES = 2 * 1024 * 1024
SANDBOX_TIMEOUT_SECONDS = 300
SANDBOX_NETWORK_POLICY = "deny-all"

_EXCLUDED_DIRECTORIES = {
    ".git", ".hg", ".svn", "node_modules", "bower_components", "vendor",
    ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".next", ".nuxt", ".cache", ".turbo", "dist", "build", "coverage",
    ".idea", ".vscode", ".ssh", ".aws", ".config", ".npm", ".pnpm-store",
}
_BLOCKED_FILES = {
    ".env", ".env.local", ".env.production", ".env.development",
    ".npmrc", ".pypirc", ".netrc", ".git-credentials", "credentials",
    "id_rsa", "id_ed25519", "secrets.json",
}


def _safe_relative_path(raw_path: str) -> str:
    if not isinstance(raw_path, str):
        raise ValueError("Runtime file paths must be strings.")
    path = raw_path.strip().replace("\\", "/")
    if (not path or path.startswith("/") or re.match(r"^[A-Za-z]:", path)
            or any(ord(char) < 32 for char in path)):
        raise ValueError("Runtime file path is not a safe relative path.")
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("Runtime file path contains an unsafe segment.")
    return str(PurePosixPath(*parts))


def prepare_runtime_bundle(files: Mapping[str, str]) -> dict:
    """Return a bounded source-only bundle; never include secrets or dependencies."""
    if not isinstance(files, Mapping) or not files:
        raise ValueError("A runtime bundle must contain project source files.")
    if len(files) > MAX_RUNTIME_FILES:
        raise ValueError(f"A runtime bundle may contain at most {MAX_RUNTIME_FILES} files.")

    clean = {}
    total_bytes = 0
    for raw_path, content in files.items():
        path = _safe_relative_path(raw_path)
        parts = PurePosixPath(path).parts
        if any(part.lower() in _EXCLUDED_DIRECTORIES for part in parts[:-1]):
            continue
        basename = parts[-1].lower()
        if basename in _BLOCKED_FILES or basename.startswith(".env"):
            raise ValueError("Secret and environment files must never enter a runtime bundle.")
        if basename.endswith((".pem", ".key", ".p12", ".pfx")):
            raise ValueError("Private-key and certificate bundle files are not accepted.")
        if not isinstance(content, str):
            raise ValueError("Runtime source files must contain text.")
        encoded = content.encode("utf-8")
        if len(encoded) > MAX_RUNTIME_FILE_BYTES:
            raise ValueError(f"Runtime file is too large: {path}")
        total_bytes += len(encoded)
        if total_bytes > MAX_RUNTIME_BUNDLE_BYTES:
            raise ValueError("Runtime source bundle exceeds the 2 MiB safety limit.")
        if path in clean:
            raise ValueError("Runtime bundle contains duplicate normalized paths.")
        clean[path] = content

    if not clean:
        raise ValueError("No eligible source files remain after runtime safety filtering.")
    return {
        "files": clean,
        "file_count": len(clean),
        "total_bytes": total_bytes,
        "network_policy": SANDBOX_NETWORK_POLICY,
        "timeout_seconds": SANDBOX_TIMEOUT_SECONDS,
    }


def _valid_https_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme != "https" or not host or parsed.username or parsed.password:
            return False
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            return False
        try:
            address = ipaddress.ip_address(host)
            if (address.is_private or address.is_loopback or address.is_link_local
                    or address.is_multicast or address.is_unspecified or address.is_reserved):
                return False
        except ValueError:
            pass
        return True
    except (TypeError, ValueError):
        return False


def runtime_readiness(environ: Optional[Mapping[str, str]] = None,
                      sdk_available: Optional[bool] = None) -> dict:
    """Report prerequisites without exposing credentials or claiming a live preview."""
    env = os.environ if environ is None else environ
    credentials_present = bool(
        str(env.get("RENDER_API_KEY", "")).strip()
        and str(env.get("RENDER_WORKSPACE_ID", "")).strip()
    )
    if sdk_available is None:
        try:
            sdk_available = importlib.util.find_spec("render") is not None
        except (ImportError, ValueError):
            sdk_available = False

    gateway_url = str(env.get("ZEROAXIS_PREVIEW_GATEWAY_URL", "")).strip()
    gateway_key = str(env.get("ZEROAXIS_PREVIEW_SIGNING_KEY", "")).strip()
    gateway_ready = _valid_https_url(gateway_url) and len(gateway_key) >= 32
    sandbox_ready = credentials_present and bool(sdk_available)

    missing = []
    if not credentials_present:
        missing.append("Render API key and workspace ID are not configured.")
    if not sdk_available:
        missing.append("The supported Render Python SDK is not installed.")
    if not gateway_ready:
        missing.append("A secured HTTPS preview gateway and signing key are not configured.")

    return {
        "sandbox_provider_configured": sandbox_ready,
        "preview_gateway_configured": gateway_ready,
        "live_preview_available": False,
        "network_policy": SANDBOX_NETWORK_POLICY,
        "missing_prerequisites": missing,
    }
