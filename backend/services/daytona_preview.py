"""Daytona-backed ephemeral previews for generated web projects.

Only multi-file web projects are supported. Generated application code runs inside
an isolated Daytona sandbox; it is never executed by the ZEROAXIS API process.
"""
import json
import os
import re
import time
from pathlib import PurePosixPath
from typing import Any


PREVIEW_ROOT = "/workspace/zeroaxis"
PREVIEW_PORT = 4173
BACKEND_PORT = 8000
PREVIEW_LIFETIME_SECONDS = 1800
MAX_PREVIEW_FILES = 51
MAX_PREVIEW_BYTES = 2_000_000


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
    if "index.html" not in files and "package.json" not in files:
        raise DaytonaPreviewError("A web preview needs a root index.html or package.json file.")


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


def _result_exit_code(result: Any) -> int | None:
    return getattr(result, "exit_code", None)


def create_daytona_preview(files: dict[str, str], project_id: str, previous_sandbox_id: str | None = None) -> dict[str, str]:
    """Create a short-lived Daytona sandbox and return its signed preview URL."""
    if not os.environ.get("DAYTONA_API_KEY", "").strip():
        raise DaytonaNotConfigured("Daytona is not configured on the backend.")
    _validate_files(files)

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
                wait_seconds=60,
                create_timeout_seconds=120,
            )
            if getattr(sandbox, "state", "started") not in {"started", "unknown"}:
                raise DaytonaPreviewError("Daytona could not start the preview sandbox.")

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

            package_json = files.get("package.json")
            build_status = "not_applicable"
            if package_json:
                runtime_check = sandbox.process.run(
                    "node --version && npm --version", cwd=PREVIEW_ROOT, timeout=15, execution_timeout=15
                )
                if _result_exit_code(runtime_check) != 0:
                    raise DaytonaPreviewError("This Daytona sandbox image does not include Node.js and npm.")
                # Lifecycle scripts are disabled during dependency installation.
                install = sandbox.process.run(
                    "npm install --ignore-scripts --no-audit --no-fund --no-progress",
                    cwd=PREVIEW_ROOT,
                    timeout=180,
                    execution_timeout=180,
                )
                if _result_exit_code(install) != 0:
                    detail = (getattr(install, "stderr", "") or getattr(install, "output", "") or "")[:1200]
                    raise DaytonaPreviewError(f"Dependencies could not be installed: {detail}")
                try:
                    package_data = json.loads(package_json)
                except (TypeError, ValueError):
                    raise DaytonaPreviewError("The project's package.json is not valid JSON.")
                if not isinstance(package_data, dict):
                    raise DaytonaPreviewError("The project's package.json must contain a JSON object.")
                scripts = package_data.get("scripts") or {}
                if not isinstance(scripts, dict):
                    raise DaytonaPreviewError("The project's package.json scripts field must be an object.")
                build_script = scripts.get("build")
                if build_script:
                    build = sandbox.process.run(
                        "npm run build",
                        cwd=PREVIEW_ROOT,
                        timeout=120,
                        execution_timeout=120,
                    )
                    if _result_exit_code(build) != 0:
                        detail = (getattr(build, "stderr", "") or getattr(build, "output", "") or "")[:1200]
                        raise DaytonaBuildError(f"Project build failed: {detail}")
                    build_status = "passed"
                else:
                    build_status = "no_build_script"
                server_command = (
                    "npm run dev -- --host 0.0.0.0 --port 4173 --strictPort"
                )
            else:
                server_command = "python3 -m http.server 4173 --bind 0.0.0.0"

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
                    execution_timeout=PREVIEW_LIFETIME_SECONDS,
                    keep_logs="until_cleanup",
                )

            sandbox.process.start(
                server_command,
                cwd=PREVIEW_ROOT,
                execution_timeout=PREVIEW_LIFETIME_SECONDS,
                keep_logs="until_cleanup",
            )

            ready = False
            for _ in range(30):
                if sandbox.ports.is_in_use(PREVIEW_PORT):
                    ready = True
                    break
                time.sleep(1)
            if not ready:
                raise DaytonaPreviewError("The preview server did not become ready in time.")

            # Automatically delete the sandbox after a short fixed lifetime.
            sandbox.update_lifecycle_policy(
                timeout_seconds=PREVIEW_LIFETIME_SECONDS,
                on_timeout="delete",
            )
            link = sandbox.ports.signed_preview_link(
                PREVIEW_PORT,
                expires_in_seconds=3600,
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
                backend_link = sandbox.ports.signed_preview_link(
                    BACKEND_PORT,
                    expires_in_seconds=3600,
                )
                backend_url = backend_link.url
            return {
                "sandbox_id": sandbox.id,
                "preview_url": link.url,
                "backend_url": backend_url,
                "backend_status": "running" if backend_enabled else "not_detected",
                "expires_in_seconds": 3600,
                "sandbox_lifetime_seconds": PREVIEW_LIFETIME_SECONDS,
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
