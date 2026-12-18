"""Isolated, network-denied source checks for generated ZEROAXIS projects.

Generated application code and package lifecycle scripts are never executed.
Only parsers/static checks run inside a disposable Render Sandbox.
"""
import asyncio
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

MAX_SANDBOX_RUNTIME_SECONDS = 180
MAX_SANDBOX_OUTPUT_CHARS = 12_000
REMOTE_ROOT = "/workspace/zeroaxis"
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{24,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
)


class SandboxNotConfigured(RuntimeError):
    """Raised when the optional sandbox provider is not explicitly enabled."""


CHECKER = r'''import ast
import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path("/workspace/zeroaxis")
errors = []
warnings = []
checked = {"python": 0, "json": 0, "javascript": 0, "html": 0, "css": 0}

class SafeHTMLParser(HTMLParser):
    pass

files = [p for p in ROOT.rglob("*") if p.is_file()]
if len(files) > 31:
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
        elif suffix in {".jsx", ".ts", ".tsx"}:
            warnings.append(f"{suffix} parsing is not supported by this lightweight checker; framework syntax checks were skipped.")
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


def _classify_check_output(exit_code: int | None, output: str) -> tuple[str, dict[str, Any] | None]:
    if exit_code != 0:
        return "failed", None
    try:
        report = json.loads(output.strip().splitlines()[-1])
    except (ValueError, IndexError, TypeError):
        return "failed", None
    status = report.get("status") if isinstance(report, dict) else None
    if status not in {"passed", "passed_with_warnings", "failed"}:
        return "failed", None
    return status, report


def _write_project(root: Path, files: dict[str, str]) -> None:
    """Write validated relative paths under a fresh staging directory."""
    root_resolved = root.resolve()
    for relative, content in files.items():
        for pattern in SECRET_PATTERNS:
            if pattern.search(content):
                raise ValueError("A source file appears to contain a credential. Remove it before sandbox checks.")
        target = (root / relative).resolve()
        if not target.is_relative_to(root_resolved):
            raise ValueError("Project contains a path outside the sandbox upload directory.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    (root / "zeroaxis_sandbox_check.py").write_text(CHECKER, encoding="utf-8")


async def run_project_checks(files: dict[str, str]) -> dict[str, Any]:
    """Run bounded static checks in a disposable Render Sandbox with all egress denied."""
    if os.environ.get("ZEROAXIS_SANDBOX_ENABLED", "").strip().lower() not in {"1", "true", "yes"}:
        raise SandboxNotConfigured("Isolated project checks are not enabled on this deployment.")
    if not os.environ.get("RENDER_API_KEY", "").strip() or not os.environ.get("RENDER_WORKSPACE_ID", "").strip():
        raise SandboxNotConfigured("Render sandbox credentials are not configured on the backend.")

    try:
        from render import RenderAsync
        from render.sandbox import NetworkPolicy, SandboxExecExit, SandboxExecOutput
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
            sandbox = await sandboxes.create(
                timeout_seconds=MAX_SANDBOX_RUNTIME_SECONDS,
                network_policy=NetworkPolicy(type="deny-all"),
            )
            await sandboxes.wait_until_running(sandbox.id, timeout_seconds=60)
            await sandboxes.copy_to(sandbox.id, str(local_root), REMOTE_ROOT)
            command = "timeout -k 2 45 python3 /workspace/zeroaxis/zeroaxis_sandbox_check.py"
            async for event in sandboxes.exec(sandbox.id, command):
                if isinstance(event, SandboxExecOutput):
                    current_size = sum(len(part) for part in output_parts)
                    if current_size < MAX_SANDBOX_OUTPUT_CHARS:
                        output_parts.append(event.data[:MAX_SANDBOX_OUTPUT_CHARS - current_size])
                elif isinstance(event, SandboxExecExit):
                    exit_code = event.exit_code
            if exit_code is None:
                raise RuntimeError("Sandbox command ended without a confirmed exit code.")
        finally:
            if sandbox is not None:
                try:
                    await asyncio.wait_for(sandboxes.terminate(sandbox.id), timeout=15)
                except Exception as exc:
                    cleanup_error = str(exc)[:500]

    raw_output = "".join(output_parts)[-MAX_SANDBOX_OUTPUT_CHARS:]
    result_status, report = _classify_check_output(exit_code, raw_output)
    return {
        "status": result_status,
        "report": report,
        "exit_code": exit_code,
        "output": raw_output,
        "sandbox_id": sandbox.id,
        "cleanup_confirmed": cleanup_error is None,
        "cleanup_error": cleanup_error,
        "network_policy": "deny-all",
        "message": "Isolated static source checks only; this does not build or publish a live preview.",
    }
