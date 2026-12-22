"""Daytona-backed ephemeral previews for generated web projects.

Only multi-file web projects are supported. Generated application code runs inside
an isolated Daytona sandbox; it is never executed by the ZEROAXIS API process.
"""
import json
import logging
import os
import re
import time
from pathlib import PurePosixPath
from typing import Any


PREVIEW_ROOT = "/workspace/zeroaxis"
PREVIEW_PORT = 4173
FRONTEND_UPSTREAM_PORT = 4174
BACKEND_PORT = 8000
GATEWAY_SCRIPT_PATH = "/tmp/zeroaxis_preview_gateway.py"
def _preview_lifetime_seconds() -> int:
    """Configurable preview session duration, bounded to protect infrastructure."""
    try:
        configured = int(os.environ.get("ZEROAXIS_PREVIEW_LIFETIME_SECONDS", "7200"))
    except (TypeError, ValueError):
        configured = 7200
    return max(900, min(configured, 86400))


PREVIEW_LIFETIME_SECONDS = _preview_lifetime_seconds()
MAX_PREVIEW_FILES = 51
MAX_PREVIEW_BYTES = 2_000_000
logger = logging.getLogger(__name__)

API_PROXY_GATEWAY_SCRIPT = r'''from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.client import HTTPConnection
from urllib.parse import urlsplit

FRONTEND_PORT = 4174
BACKEND_PORT = 8000
MAX_REQUEST_BYTES = 2_000_000
MAX_RESPONSE_BYTES = 20_000_000
HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
}

class PreviewGateway(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, _format, *_args):
        return

    def _dispatch(self):
        parsed = urlsplit(self.path)
        if parsed.scheme or parsed.netloc or not self.path.startswith("/") or "\x00" in self.path:
            self.send_error(400, "Invalid request target")
            return
        is_api = parsed.path == "/api" or parsed.path.startswith("/api/")
        if self.headers.get("Transfer-Encoding"):
            self.send_error(400, "Chunked request bodies are not supported")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400, "Invalid content length")
            return
        if length < 0 or length > MAX_REQUEST_BYTES:
            self.send_error(413, "Request body too large")
            return
        body = self.rfile.read(length) if length else None
        port = BACKEND_PORT if is_api else FRONTEND_PORT
        headers = {
            key: value for key, value in self.headers.items()
            if key.lower() not in HOP_HEADERS and key.lower() != "host"
        }
        headers["Host"] = "127.0.0.1:" + str(port)
        connection = HTTPConnection("127.0.0.1", port, timeout=45)
        try:
            connection.request(self.command, self.path, body=body, headers=headers)
            upstream = connection.getresponse()
            payload = upstream.read(MAX_RESPONSE_BYTES + 1)
            if len(payload) > MAX_RESPONSE_BYTES:
                self.send_error(502, "Upstream response too large")
                return
            self.send_response(upstream.status, upstream.reason)
            for key, value in upstream.getheaders():
                lowered = key.lower()
                if lowered not in HOP_HEADERS and lowered != "content-length":
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD" and payload:
                self.wfile.write(payload)
            self.close_connection = True
        except Exception:
            self.send_error(502, "Preview upstream is unavailable")
        finally:
            connection.close()

    do_GET = _dispatch
    do_HEAD = _dispatch
    do_POST = _dispatch
    do_PUT = _dispatch
    do_PATCH = _dispatch
    do_DELETE = _dispatch
    do_OPTIONS = _dispatch

ThreadingHTTPServer(("0.0.0.0", 4173), PreviewGateway).serve_forever()
'''


class DaytonaNotConfigured(RuntimeError):
    """The Daytona provider is not configured."""


class DaytonaPreviewError(RuntimeError):
    """A preview could not be built or started."""


class DaytonaBuildError(DaytonaPreviewError):
    """The project's configured production build command failed."""


def _validate_files(files: dict[str, str]) -> None:
    if not isinstance(files, dict) or not files or len(files) > MAX_PREVIEW_FILES:
        raise DaytonaPreviewError("The project has an invalid number of files.")
    total = 0
    for relative, content in files.items():
        if not isinstance(relative, str) or not isinstance(content, str):
            raise DaytonaPreviewError("Project files must contain text paths and contents.")
        path = PurePosixPath(relative)
        if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
            raise DaytonaPreviewError("The project contains an unsafe file path.")
        if "\x00" in relative or "\\" in relative:
            raise DaytonaPreviewError("The project contains an unsafe file path.")
        if len(content.encode("utf-8")) > 200_000:
            raise DaytonaPreviewError("A project file is too large for preview.")
        total += len(content.encode("utf-8"))
        if total > MAX_PREVIEW_BYTES:
            raise DaytonaPreviewError("The project is too large for preview.")
    _detect_frontend_root(files)


def _detect_frontend_root(files: dict[str, str]) -> tuple[str, str | None]:
    """Find the frontend app directory without confusing backend manifests for it."""
    preferred_roots = ("", "frontend", "client", "web", "app")
    for root in preferred_roots:
        package_path = f"{root}/package.json" if root else "package.json"
        if package_path in files:
            return root, package_path

    package_paths = sorted(
        path for path in files
        if path.endswith("/package.json") and path.count("/") == 1
    )
    if len(package_paths) == 1:
        package_path = package_paths[0]
        return package_path.rsplit("/", 1)[0], package_path

    for root in preferred_roots:
        html_path = f"{root}/index.html" if root else "index.html"
        if html_path in files:
            return root, None

    html_paths = sorted(
        path for path in files
        if path.endswith("/index.html") and path.count("/") == 1
    )
    if len(html_paths) == 1:
        return html_paths[0].rsplit("/", 1)[0], None

    if len(package_paths) > 1 or len(html_paths) > 1:
        raise DaytonaPreviewError(
            "The project has multiple possible frontend roots. Keep one frontend package.json or index.html at the project root or in frontend/."
        )
    raise DaytonaPreviewError(
        "A web preview needs an index.html or package.json in the project root or a frontend folder."
    )


def _validate_backend_requirements(content: str) -> None:
    """Reject pip options and remote/VCS requirements in generated manifests."""
    if not isinstance(content, str) or len(content.encode("utf-8")) > 100_000:
        raise DaytonaPreviewError("The backend requirements file is too large.")
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-", ".")) or "://" in line or "git+" in line or " @ " in line:
            raise DaytonaPreviewError("Backend requirements must use package names and version pins only.")


NODE_VERSION = "22.14.0"
NODE_RUNTIME_DIR = f"/tmp/zeroaxis-node-v{NODE_VERSION}"


def _ensure_node_runtime(sandbox: Any, cwd: str) -> str:
    """Install a pinned, checksum-verified Node.js runtime in the ephemeral sandbox."""
    command = f"""
set -eu
case "$(uname -m)" in
  x86_64|amd64) NODE_ARCH=x64 ;;
  aarch64|arm64) NODE_ARCH=arm64 ;;
  *) echo "Unsupported sandbox CPU architecture: $(uname -m)" >&2; exit 2 ;;
esac
ARCHIVE_NAME="node-v{NODE_VERSION}-linux-$NODE_ARCH.tar.xz"
NODE_DIR="{NODE_RUNTIME_DIR}"
if [ ! -x "$NODE_DIR/bin/node" ] || [ ! -x "$NODE_DIR/bin/npm" ]; then
  mkdir -p /tmp/zeroaxis-node-download "$NODE_DIR"
  cd /tmp/zeroaxis-node-download
  curl -fsSL "https://nodejs.org/dist/v{NODE_VERSION}/SHASUMS256.txt" -o SHASUMS256.txt
  curl -fsSL "https://nodejs.org/dist/v{NODE_VERSION}/$ARCHIVE_NAME" -o "$ARCHIVE_NAME"
  EXPECTED="$(awk -v file="$ARCHIVE_NAME" '$2 == file {{print $1}}' SHASUMS256.txt)"
  if [ -z "$EXPECTED" ]; then echo "Node.js checksum entry is missing" >&2; exit 3; fi
  echo "$EXPECTED  $ARCHIVE_NAME" | sha256sum -c -
  tar -xJf "$ARCHIVE_NAME" --strip-components=1 -C "$NODE_DIR"
fi
export PATH="$NODE_DIR/bin:$PATH"
"$NODE_DIR/bin/node" --version
npm --version
"""
    result = sandbox.process.run(command, cwd=cwd, timeout=150, execution_timeout=150)
    if _result_exit_code(result) != 0:
        detail = (getattr(result, "stderr", "") or getattr(result, "output", "") or "")[:800]
        raise DaytonaPreviewError(
            "ZEROAXIS could not prepare its Node.js runtime in this Daytona sandbox. "
            f"Please retry the preview. {detail}"
        )
    return f"export PATH={NODE_RUNTIME_DIR}/bin:$PATH"



def _frontend_server_command(
    scripts: dict[str, Any],
    node_path_prefix: str,
    port: int,
    build_status: str,
) -> str:
    """Choose a supported project script instead of assuming every app has Vite's dev script."""
    if "dev" in scripts:
        return (
            f"{node_path_prefix} && npm run dev -- "
            f"--host 0.0.0.0 --port {port} --strictPort"
        )
    if "start" in scripts:
        # HOST/PORT are understood by common React, Next.js and Node web servers.
        return f"{node_path_prefix} && HOST=0.0.0.0 PORT={port} npm start"
    if "preview" in scripts and build_status == "passed":
        return (
            f"{node_path_prefix} && npm run preview -- "
            f"--host 0.0.0.0 --port {port} --strictPort"
        )
    raise DaytonaPreviewError(
        "The project has no supported web start script. Add a 'dev' or 'start' "
        "script, or provide both 'build' and 'preview' scripts in package.json."
    )


def _result_exit_code(result: Any) -> int | None:
    return getattr(result, "exit_code", None)


def create_daytona_preview(files: dict[str, str], project_id: str, previous_sandbox_id: str | None = None) -> dict[str, str]:
    """Create a short-lived Daytona sandbox and return its signed preview URL."""
    if not os.environ.get("DAYTONA_API_KEY", "").strip():
        raise DaytonaNotConfigured("Daytona is not configured on the backend.")
    _validate_files(files)
    lifetime_seconds = _preview_lifetime_seconds()

    try:
        from daytona import Daytona
    except ImportError as exc:
        raise DaytonaNotConfigured("The Daytona Python SDK is not installed.") from exc

    sandbox = None
    try:
        with Daytona() as daytona:
            if previous_sandbox_id:
                try:
                    daytona.v2.delete(previous_sandbox_id, timeout=20)
                except Exception:
                    # A stale previous preview must not prevent a fresh preview.
                    pass

            safe_project = re.sub(r"[^a-zA-Z0-9-]", "-", project_id)[:24] or "project"
            sandbox = daytona.v2.create(
                name=f"zeroaxis-{safe_project}",
                wait_seconds=120,
                create_timeout_seconds=180,
            )
            sandbox_state = str(getattr(sandbox, "state", "unknown")).lower()
            if sandbox_state not in {"started", "unknown"}:
                logger.warning(
                    "Daytona sandbox did not reach started state: project_id=%s state=%s",
                    project_id,
                    sandbox_state[:80],
                )
                raise DaytonaPreviewError(
                    f"Daytona preview sandbox did not become ready (state: {sandbox_state[:80]}). "
                    "No preview was published. Please retry later or contact support if this continues."
                )

            sandbox.fs.mkdir(PREVIEW_ROOT)
            created_dirs = set()
            for relative, content in files.items():
                relative_path = PurePosixPath(relative)
                for parent in reversed(relative_path.parents):
                    parent_name = str(parent)
                    if parent_name != "." and parent_name not in created_dirs:
                        sandbox.fs.mkdir(f"{PREVIEW_ROOT}/{parent_name}")
                        created_dirs.add(parent_name)
                remote_path = f"{PREVIEW_ROOT}/{relative}"
                sandbox.fs.write_text(remote_path, content)

            frontend_root, package_json_path = _detect_frontend_root(files)
            frontend_cwd = f"{PREVIEW_ROOT}/{frontend_root}" if frontend_root else PREVIEW_ROOT
            package_json = files.get(package_json_path) if package_json_path else None
            build_status = "not_applicable"
            scripts = {}
            if package_json:
                # Validate the manifest before contacting npm or installing packages.
                try:
                    package_data = json.loads(package_json)
                except (TypeError, ValueError):
                    raise DaytonaPreviewError("The project's package.json is not valid JSON.")
                if not isinstance(package_data, dict):
                    raise DaytonaPreviewError("The project's package.json must contain a JSON object.")
                scripts = package_data.get("scripts") or {}
                if not isinstance(scripts, dict):
                    raise DaytonaPreviewError("The project's package.json scripts field must be an object.")
                node_path_prefix = _ensure_node_runtime(sandbox, frontend_cwd)
                # Lifecycle scripts are disabled during dependency installation.
                install = sandbox.process.run(
                    f"{node_path_prefix} && npm install --ignore-scripts --no-audit --no-fund --no-progress",
                    cwd=frontend_cwd,
                    timeout=180,
                    execution_timeout=180,
                )
                if _result_exit_code(install) != 0:
                    detail = (getattr(install, "stderr", "") or getattr(install, "output", "") or "")[:1200]
                    raise DaytonaPreviewError(f"Dependencies could not be installed: {detail}")
                build_script = scripts.get("build")
                if build_script:
                    build = sandbox.process.run(
                        f"{node_path_prefix} && npm run build",
                        cwd=frontend_cwd,
                        timeout=120,
                        execution_timeout=120,
                    )
                    if _result_exit_code(build) != 0:
                        detail = (getattr(build, "stderr", "") or getattr(build, "output", "") or "")[:1200]
                        raise DaytonaBuildError(f"Project build failed: {detail}")
                    build_status = "passed"
                else:
                    build_status = "no_build_script"
                server_kind = "npm"
            else:
                server_kind = "static"

            # Run a backend only for conventional, validated FastAPI layouts.
            # Never accept a generated shell command or arbitrary module path.
            backend_entrypoints = {
                "main.py": "main:app",
                "app/main.py": "app.main:app",
                "backend/main.py": "backend.main:app",
            }
            backend_module = next(
                (module for path, module in backend_entrypoints.items() if path in files),
                None,
            )
            backend_requirements = next(
                (path for path in ("requirements.txt", "backend/requirements.txt") if path in files),
                None,
            )
            backend_enabled = bool(backend_module and backend_requirements)
            frontend_port = FRONTEND_UPSTREAM_PORT if backend_enabled else PREVIEW_PORT
            if server_kind == "npm":
                server_command = _frontend_server_command(
                    scripts,
                    node_path_prefix,
                    frontend_port,
                    build_status,
                )
            else:
                server_command = f"python3 -m http.server {frontend_port} --bind 0.0.0.0"
            if backend_enabled:
                _validate_backend_requirements(files[backend_requirements])
                requirements_path = f"{PREVIEW_ROOT}/{backend_requirements}"
                install_backend = sandbox.process.run(
                    f"python3 -m pip install --disable-pip-version-check --no-input -r {requirements_path}",
                    cwd=PREVIEW_ROOT,
                    timeout=180,
                    execution_timeout=180,
                )
                if _result_exit_code(install_backend) != 0:
                    detail = (getattr(install_backend, "stderr", "") or getattr(install_backend, "output", "") or "")[:1000]
                    raise DaytonaPreviewError(f"Backend dependencies could not be installed: {detail}")
                sandbox.process.start(
                    f"python3 -m uvicorn {backend_module} --host 0.0.0.0 --port {BACKEND_PORT}",
                    cwd=PREVIEW_ROOT,
                    execution_timeout=lifetime_seconds,
                    keep_logs="until_cleanup",
                    name="zeroaxis-backend",
                )

            sandbox.process.start(
                server_command,
                cwd=frontend_cwd,
                execution_timeout=lifetime_seconds,
                keep_logs="until_cleanup",
                name="zeroaxis-frontend",
            )
            if backend_enabled:
                # The public preview port exposes only this fixed gateway. /api is
                # routed to the local FastAPI process; all other paths go to the UI.
                sandbox.fs.write_text(GATEWAY_SCRIPT_PATH, API_PROXY_GATEWAY_SCRIPT)
                sandbox.process.start(
                    f"python3 {GATEWAY_SCRIPT_PATH}",
                    cwd=PREVIEW_ROOT,
                    execution_timeout=lifetime_seconds,
                    keep_logs="until_cleanup",
                    name="zeroaxis-gateway",
                )

            # A listening TCP port is not enough: verify that the app returns
            # a real HTTP response before exposing its signed preview URL.
            health_check = (
                "curl -fsS --retry 35 --retry-connrefused --retry-delay 1 "
                "--max-time 3 "
            )
            preview_probe = sandbox.process.run(
                health_check + f"http://127.0.0.1:{PREVIEW_PORT}/",
                cwd=PREVIEW_ROOT,
                timeout=45,
                execution_timeout=45,
            )
            if _result_exit_code(preview_probe) != 0:
                raise DaytonaPreviewError(
                    "The preview process started but did not return a usable HTTP page. "
                    "Check the frontend start command, build output and browser logs."
                )
            if backend_enabled:
                backend_probe = sandbox.process.run(
                    health_check + f"http://127.0.0.1:{BACKEND_PORT}/openapi.json",
                    cwd=PREVIEW_ROOT,
                    timeout=45,
                    execution_timeout=45,
                )
                if _result_exit_code(backend_probe) != 0:
                    raise DaytonaPreviewError(
                        "The frontend is reachable, but the FastAPI backend did not return its OpenAPI health document."
                    )

            # Automatically delete the sandbox after a short fixed lifetime.
            sandbox.update_lifecycle_policy(
                timeout_seconds=lifetime_seconds,
                on_timeout="delete",
            )
            link = sandbox.ports.signed_preview_link(
                PREVIEW_PORT,
                expires_in_seconds=lifetime_seconds,
            )
            backend_url = None
            if backend_enabled:
                backend_ready = False
                for _ in range(20):
                    if sandbox.ports.is_in_use(BACKEND_PORT):
                        backend_ready = True
                        break
                    time.sleep(1)
                if not backend_ready:
                    raise DaytonaPreviewError("The FastAPI backend did not become ready in time.")
            return {
                "sandbox_id": sandbox.id,
                "preview_url": link.url,
                "backend_url": backend_url,
                "backend_status": "running" if backend_enabled else "not_detected",
                "api_proxy_status": "enabled" if backend_enabled else "not_needed",
                "expires_in_seconds": lifetime_seconds,
                "sandbox_lifetime_seconds": lifetime_seconds,
                "build_status": build_status,
            }
    except DaytonaPreviewError:
        if sandbox is not None:
            try:
                with Daytona() as cleanup_client:
                    cleanup_client.v2.delete(sandbox.id, timeout=20)
            except Exception:
                pass
        raise
    except Exception as exc:
        if sandbox is not None:
            try:
                with Daytona() as cleanup_client:
                    cleanup_client.v2.delete(sandbox.id, timeout=20)
            except Exception:
                pass
        # Do not leak provider responses, credentials, or internal request details.
        raise DaytonaPreviewError("Daytona could not create the preview. Check backend logs and Daytona project permissions.") from exc


_DIAGNOSTIC_PROCESS_NAMES = {
    "zeroaxis-frontend": "frontend",
    "zeroaxis-backend": "backend",
    "zeroaxis-gateway": "api_gateway",
}
_DIAGNOSTIC_SECRET_PATTERNS = (
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)\S+"),
    re.compile(r"(?i)(api[_-]?key\s*[:=]\s*)\S+"),
    re.compile(r"(?i)(token\s*[:=]\s*)\S+"),
    re.compile(r"(?i)(password\s*[:=]\s*)\S+"),
    re.compile(r"(?i)(secret\s*[:=]\s*)\S+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
)


def _redact_diagnostic_text(value: str) -> str:
    text = str(value or "")
    for pattern in _DIAGNOSTIC_SECRET_PATTERNS:
        text = pattern.sub(r"\1[REDACTED]" if pattern.groups else "[REDACTED]", text)
    return text[-6000:]


def inspect_daytona_preview(sandbox_id: str) -> dict[str, Any]:
    """Read bounded process state and logs from an existing owned preview sandbox."""
    if not os.environ.get("DAYTONA_API_KEY", "").strip():
        raise DaytonaNotConfigured("Daytona is not configured on the backend.")
    if not isinstance(sandbox_id, str) or not sandbox_id.strip() or len(sandbox_id) > 256:
        raise DaytonaPreviewError("The preview sandbox reference is invalid.")
    try:
        from daytona import Daytona
    except ImportError as exc:
        raise DaytonaNotConfigured("The Daytona Python SDK is not installed.") from exc

    try:
        with Daytona() as daytona:
            sandbox = daytona.v2.get(sandbox_id)
            sandbox_state = str(getattr(sandbox, "state", "unknown"))
            process_page = sandbox.process.list(state="all")
            process_items = getattr(process_page, "items", []) or []
            process_by_name = {
                getattr(item, "name", None): item
                for item in process_items
                if getattr(item, "name", None) in _DIAGNOSTIC_PROCESS_NAMES
            }
            processes = []
            for process_name, label in _DIAGNOSTIC_PROCESS_NAMES.items():
                info = process_by_name.get(process_name)
                state = str(getattr(info, "state", "not_found")) if info else "not_found"
                entry = {"name": label, "state": state, "exit_code": getattr(info, "exit_code", None) if info else None, "logs": ""}
                if info:
                    try:
                        handle = sandbox.process.connect(info.id)
                        page = handle.logs(limit=100)
                        frames = getattr(page, "items", []) or []
                        entry["logs"] = _redact_diagnostic_text("".join(
                            f"[{getattr(frame, 'channel', 'log')}] {getattr(frame, 'data', '')}"
                            for frame in frames
                        ))
                    except Exception:
                        entry["logs"] = "Logs are temporarily unavailable."
                processes.append(entry)

            ports = {}
            for port in (PREVIEW_PORT, FRONTEND_UPSTREAM_PORT, BACKEND_PORT):
                try:
                    ports[str(port)] = bool(sandbox.ports.is_in_use(port))
                except Exception:
                    ports[str(port)] = False

            expected = ["frontend"] + (["api_gateway", "backend"] if ports.get(str(BACKEND_PORT)) or
                       any(item.get("name") == "backend" and item.get("state") != "not_found" for item in processes) else [])
            by_label = {item["name"]: item for item in processes}
            unhealthy = [name for name in expected if by_label.get(name, {}).get("state") != "running"]
            if not ports.get(str(PREVIEW_PORT)):
                unhealthy.append("preview_port")
            if "backend" in expected and not ports.get(str(BACKEND_PORT)):
                unhealthy.append("backend_port")
            return {
                "sandbox_state": sandbox_state,
                "health": "healthy" if sandbox_state == "started" and not unhealthy else "degraded",
                "issues": unhealthy,
                "ports": ports,
                "processes": processes,
            }
    except DaytonaPreviewError:
        raise
    except Exception as exc:
        raise DaytonaPreviewError("Could not read diagnostics for this preview. It may have expired or stopped.") from exc
