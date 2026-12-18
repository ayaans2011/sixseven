"""Isolated, network-denied source checks for generated ZEROAXIS projects.

This module never executes generated application code or package lifecycle scripts.
It only parses source/configuration files inside a disposable Render Sandbox.
"""
import asyncio
import os
import tempfile
from pathlib import Path
from typing import Any

MAX_SANDBOX_RUNTIME_SECONDS = 180
MAX_SANDBOX_OUTPUT_CHARS = 12_000
REMOTE_ROOT = "/workspace/zeroaxis"


class SandboxNotConfigured(RuntimeError):
    """Raised when the optional sandbox provider is not explicitly enabled."""


CHECKER = r'''import ast
import json
import os
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path("/workspace/zeroaxis")
errors = []
warnings = []
checked = {"python": 0, "json": 0, "javascript": 0, "html": 0, "css": 0}
MAX_FILES = 30

class SafeHTMLParser(HTMLParser):
    pass

files = [p for p in ROOT.rglob("*") if p.is_file()]
if len(files) > MAX_FILES + 1:
    raise SystemExit("Project file limit exceeded in sandbox.")

for path in files:
    if path.name == "zeroaxis_sandbox_check.py":
        continue
    suffix = path.suffix.lower()
    try:
        if suffix == ".py":
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            checked["python"] += 1
        elif suffix == ".json":
            json.loads(path.read_text(encoding="utf-8"))
            checked["json"] += 1
        elif suffix == ".html":
            parser = SafeHTMLParser()
            parser.feed(path.read_text(encoding="utf-8"))
            parser.close()
            checked["html"] += 1
        elif suffix == ".css":
            source = path.read_text(encoding="utf-8")
            if source.count("{") != source.count("}"):
                raise ValueError("CSS braces are unbalanced")
            checked["css"] += 1
        elif suffix == ".js":
            node = shutil.which("node")
            if node:
                result = subprocess.run(
                    [node, "--check", str(path)],
                    capture_output=True, text=True, timeout=10, check=False
                )
                if result.returncode:
                    raise ValueError((result.stderr or result.stdout or "JavaScript syntax check failed")[:1200])
                checked["javascript"] += 1
            else:
                warnings.append("Node.js is unavailable; JavaScript syntax checks were skipped.")
    except Exception as exc:
        errors.append({"file": str(path.relative_to(ROOT)), "error": str(exc)[:1200]})

result = {
    "status": "failed" if errors else ("passed_with_warnings" if warnings else "passed"),
    "checked": checked,
    "errors": errors[:30],
    "warnings": warnings[:10],
    "message": "Static source checks only. Application code and package scripts were not executed."
}
print(json.dumps(result))
'''


def _write_project(root: Path, files: dict[str, str]) -> None:
    """Write only validated relative paths under a fresh staging directory."""
    root_resolved = root.resolve()
    for relative, content in files.items():
        target = (root / relative).resolve()
        if not target.is_relative_to(root_resolved):
            raise ValueError("Project contains a path outside the sandbox upload directory.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    (root / "zeroaxis_sandbox_check.py").write_text(CHECKER, encoding="utf-8")


async def run_project_checks(files: dict[str, str]) -> dict[str, Any]:
    """Run bounded, network-denied static checks in a disposable Render Sandbox."""
    if os.environ.get("ZEROAXIS_SANDBOX_ENABLED", "").strip().lower() not in {"1", "true", "yes"}:
        raise SandboxNotConfigured("Isolated project checks are not enabled on this deployment.")
    if not os.environ.get("RENDER_API_KEY", "").strip() or not os.environ.get("RENDER_WORKSPACE_ID", "").strip():
        raise SandboxNotConfigured("Render sandbox credentials are not configured on the backend.")

    try:
        from render import RenderAsync
        from render.sandbox import SandboxExecExit, SandboxExecOutput
    except ImportError as exc:
        raise SandboxNotConfigured("The Render Sandbox SDK is not installed on this backend.") from exc

    sandbox = None
    output_parts: list[str] = []
    exit_code = None
    cleanup_error = None
    with tempfile.TemporaryDirectory(prefix="zeroaxis-sandbox-input-") as temp_dir:
        local_root = Path(temp_dir) / "project"
        local_root.mkdir()
        _write_project(local_root, files)

        sandboxes = RenderAsync().sandboxes
        try:
            sandbox = await asyncio.wait_for(
                sandboxes.create(
                    timeout_seconds=MAX_SANDBOX_RUNTIME_SECONDS,
                    network_policy="deny-all",
                ),
                timeout=30,
            )
            sandbox_id = sandbox.id
            await sandboxes.wait_until_running(sandbox_id, timeout_seconds=60)
            await sandboxes.copy_to(sandbox_id, str(local_root), REMOTE_ROOT)
            command = "timeout -k 2 45 python3 /workspace/zeroaxis/zeroaxis_sandbox_check.py"
            async for event in sandboxes.exec(sandbox_id, command):
                if isinstance(event, SandboxExecOutput):
                    if len("".join(output_parts)) < MAX_SANDBOX_OUTPUT_CHARS:
                        output_parts.append(event.data[:MAX_SANDBOX_OUTPUT_CHARS])
                elif isinstance(event, SandboxExecExit):
                    exit_code = event.exit_code
            if exit_code is None:
                raise RuntimeError("Sandbox command ended without a confirmed exit code.")
        except Exception:
            if sandbox is not None:
                try:
                    await asyncio.wait_for(sandboxes.terminate(sandbox.id), timeout=15)
                except Exception:
                    pass
            raise
        finally:
            if sandbox is not None:
                try:
                    await asyncio.wait_for(sandboxes.terminate(sandbox.id), timeout=15)
                except Exception as exc:
                    cleanup_error = str(exc)[:500]

    raw_output = "".join(output_parts)[-MAX_SANDBOX_OUTPUT_CHARS:]
    return {
        "status": "passed" if exit_code == 0 else "failed",
        "exit_code": exit_code,
        "output": raw_output,
        "sandbox_id": sandbox.id,
        "cleanup_confirmed": cleanup_error is None,
        "cleanup_error": cleanup_error,
        "network_policy": "deny-all",
        "message": "Isolated static source checks only; this does not build or publish a live preview.",
    }
