"""
Hob Hup — MCP Server
Local developer, project manager, and file system architect.
10 tools. Shell + FS + Projects + GitHub + Sysinfo.
"""

import asyncio
import json
import os
import platform
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import psutil
from dotenv import load_dotenv
from github import Github, GithubException
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field

load_dotenv(Path(__file__).parent / ".env")

mcp = FastMCP("hob_hup_mcp")

# ─────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_USERNAME = os.getenv("GITHUB_USERNAME", "")
HOB_DIR_NAME = ".hob"


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────

def _gh() -> Github:
    if not GITHUB_TOKEN:
        raise ValueError("GITHUB_TOKEN not set in .env")
    return Github(GITHUB_TOKEN)


def _gh_user() -> str:
    if GITHUB_USERNAME:
        return GITHUB_USERNAME
    return _gh().get_user().login


def _hob_path(project_path: str) -> Path:
    return Path(project_path) / HOB_DIR_NAME


def _manifest_path(project_path: str) -> Path:
    return _hob_path(project_path) / "hob_hup.json"


def _load_manifest(project_path: str) -> dict:
    mp = _manifest_path(project_path)
    if not mp.exists():
        raise FileNotFoundError(
            f"No Hob Hup project at {project_path}. Run project(action='init') first."
        )
    return json.loads(mp.read_text(encoding="utf-8"))


def _save_manifest(project_path: str, data: dict) -> None:
    mp = _manifest_path(project_path)
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fmt_size(b: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} TB"


def _gh_error(e: GithubException) -> str:
    msg = e.data.get("message", str(e)) if isinstance(e.data, dict) else str(e)
    return f"GitHub error {e.status}: {msg}"


# Interactive process sessions
_SESSIONS: dict[str, dict] = {}


# ─────────────────────────────────────────────
# Input Models
# ─────────────────────────────────────────────

class FsInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: str = Field(..., description=(
        "'read' (file text), 'write' (create/overwrite), 'edit' (find-and-replace), "
        "'delete' (file or dir), 'move' (rename/relocate), 'info' (metadata), "
        "'list' (directory tree), 'mkdir' (create dir with parents)"
    ))
    path: str = Field(..., description="Absolute or relative path to target file or directory.")
    content: Optional[str] = Field(None, description="Text for 'write'.")
    append: Optional[bool] = Field(False, description="If True, append instead of overwrite.")
    old_str: Optional[str] = Field(None, description="Exact string to find for 'edit'.")
    new_str: Optional[str] = Field(None, description="Replacement string for 'edit'.")
    destination: Optional[str] = Field(None, description="Target path for 'move'.")
    depth: Optional[int] = Field(2, description="Directory depth for 'list'.", ge=1, le=10)
    recursive: Optional[bool] = Field(False, description="If True, delete directory recursively.")


class ShellInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: str = Field(..., description=(
        "'exec' (run and return output), 'start' (background session), "
        "'read' (session output), 'write' (send stdin), 'kill' (end session), 'list' (sessions)"
    ))
    command: Optional[str] = Field(None, description="Shell command for 'exec' and 'start'.")
    cwd: Optional[str] = Field(None, description="Working directory.")
    session_id: Optional[str] = Field(None, description="Session ID for read/write/kill.")
    input: Optional[str] = Field(None, description="Text to send to stdin for 'write'.")
    timeout_ms: Optional[int] = Field(10000, description="Timeout in ms.", ge=100, le=120000)


class SearchInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    query: str = Field(..., description="Search term.", min_length=1)
    path: str = Field(..., description="Root directory to search in.")
    mode: Optional[str] = Field("both", description="'name', 'content', or 'both'.")
    glob: Optional[str] = Field(None, description="Glob filter (e.g. '*.py').")
    max_results: Optional[int] = Field(50, description="Max results.", ge=1, le=500)


class ProjectInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: str = Field(..., description=(
        "'init' (create .hob/ manifest + spec files), 'read' (manifest + specs), "
        "'update' (write a spec phase), 'list' (find all projects under a root)'"
    ))
    path: str = Field(..., description="Project root (init/read/update) or search root (list).")
    name: Optional[str] = Field(None, description="Project name for 'init'.")
    description: Optional[str] = Field(None, description="Short description for 'init'.")
    phase: Optional[str] = Field(None, description="Spec phase for 'update': requirements|design|tasks.")
    content: Optional[str] = Field(None, description="Markdown content for 'update'.")


class TaskInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: str = Field(..., description="'create', 'read', 'update', or 'list'.")
    path: str = Field(..., description="Project root directory.")
    task_id: Optional[str] = Field(None, description="Task ID (e.g. 'T001') for read/update.")
    title: Optional[str] = Field(None, description="Task title for 'create'.")
    status: Optional[str] = Field(None, description="'pending', 'in_progress', 'done', or 'blocked'.")
    notes: Optional[str] = Field(None, description="Freeform notes for create/update.")


class RepoInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: str = Field(..., description="'create', 'list', 'get', 'delete', or 'log'.")
    name: Optional[str] = Field(None, description="Repo name (without owner prefix).")
    description: Optional[str] = Field(None, description="Repo description for 'create'.")
    private: Optional[bool] = Field(False, description="Create private repo.")
    limit: Optional[int] = Field(20, description="Max results.", ge=1, le=100)


class RepoFileInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: str = Field(..., description="'read', 'write', or 'delete'.")
    repo: str = Field(..., description="Repo name or 'owner/repo'.")
    path: str = Field(..., description="File path within the repo.")
    content: Optional[str] = Field(None, description="File content for 'write' (plain text).")
    message: Optional[str] = Field(None, description="Commit message for 'write'/'delete'.")
    branch: Optional[str] = Field(None, description="Branch (defaults to repo default).")


class IssueInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: str = Field(..., description="'create', 'list', 'get', 'update', or 'close'.")
    repo: str = Field(..., description="Repo name or 'owner/repo'.")
    issue_number: Optional[int] = Field(None, description="Issue number for get/update/close.", ge=1)
    title: Optional[str] = Field(None, description="Issue title for create/update.")
    body: Optional[str] = Field(None, description="Issue body for create/update.")
    labels: Optional[list[str]] = Field(None, description="Labels for create/update.")
    state: Optional[str] = Field("open", description="Filter for 'list': 'open', 'closed', or 'all'.")
    limit: Optional[int] = Field(20, description="Max results.", ge=1, le=100)


class BranchPrInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    action: str = Field(..., description=(
        "'create_branch', 'list_branches', 'create_pr', 'list_prs', or 'merge_pr'."
    ))
    repo: str = Field(..., description="Repo name or 'owner/repo'.")
    branch: Optional[str] = Field(None, description="Branch name to create or reference.")
    base: Optional[str] = Field(None, description="Base branch for create_branch/create_pr.")
    title: Optional[str] = Field(None, description="PR title for create_pr.")
    body: Optional[str] = Field(None, description="PR description for create_pr.")
    pr_number: Optional[int] = Field(None, description="PR number for merge_pr.", ge=1)
    limit: Optional[int] = Field(20, description="Max results.", ge=1, le=100)


class SysinfoInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    sort_by: Optional[str] = Field("memory", description="Sort processes by 'cpu' or 'memory'.")
    limit: Optional[int] = Field(10, description="Top N processes to show.", ge=1, le=50)
    filter: Optional[str] = Field(None, description="Substring filter on process name.")


# ─────────────────────────────────────────────
# Tool: fs
# ─────────────────────────────────────────────

@mcp.tool(name="fs", annotations={
    "title": "File System Operator",
    "readOnlyHint": False, "destructiveHint": True,
    "idempotentHint": False, "openWorldHint": False,
})
async def fs(params: FsInput) -> str:
    """Universal file system tool: read, write, edit, delete, move, info, list, mkdir.

    Actions:
        read   → Returns full text of a file.
        write  → Creates or overwrites a file. Set append=True to append. Auto-creates parents.
        edit   → Find old_str and replace with new_str (fails if old_str not found).
        delete → Deletes file or dir. Set recursive=True for non-empty directories.
        move   → Moves or renames to destination.
        info   → Metadata: size, line count, created, modified.
        list   → Directory tree up to depth levels.
        mkdir  → Creates directory with parents.

    Returns: JSON {ok, result} or {ok: false, error}.
    """
    try:
        p = Path(params.path)
        action = params.action.lower()

        if action == "read":
            return json.dumps({"ok": True, "result": p.read_text(encoding="utf-8")})

        elif action == "write":
            p.parent.mkdir(parents=True, exist_ok=True)
            mode = "a" if params.append else "w"
            with p.open(mode, encoding="utf-8") as f:
                f.write(params.content or "")
            return json.dumps({"ok": True, "result": f"Written: {p}"})

        elif action == "edit":
            if not params.old_str:
                return json.dumps({"ok": False, "error": "old_str required for edit."})
            text = p.read_text(encoding="utf-8")
            if params.old_str not in text:
                return json.dumps({"ok": False, "error": f"old_str not found in {p}"})
            p.write_text(text.replace(params.old_str, params.new_str or "", 1), encoding="utf-8")
            return json.dumps({"ok": True, "result": f"Edited: {p}"})

        elif action == "delete":
            if p.is_dir():
                shutil.rmtree(p) if params.recursive else p.rmdir()
            else:
                p.unlink()
            return json.dumps({"ok": True, "result": f"Deleted: {p}"})

        elif action == "move":
            if not params.destination:
                return json.dumps({"ok": False, "error": "destination required for move."})
            dest = Path(params.destination)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(dest))
            return json.dumps({"ok": True, "result": f"Moved {p} → {dest}"})

        elif action == "info":
            stat = p.stat()
            info: dict[str, Any] = {
                "path": str(p.resolve()),
                "type": "directory" if p.is_dir() else "file",
                "size": _fmt_size(stat.st_size),
                "size_bytes": stat.st_size,
                "created": datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc).isoformat(),
                "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            }
            if p.is_file():
                try:
                    with p.open(encoding="utf-8") as f:
                        info["lines"] = sum(1 for _ in f)
                except Exception:
                    info["lines"] = None
            return json.dumps({"ok": True, "result": info})

        elif action == "list":
            depth = params.depth or 2
            def _tree(d: Path, cur: int) -> list:
                if cur > depth:
                    return []
                entries = []
                try:
                    for item in sorted(d.iterdir()):
                        e: dict[str, Any] = {"name": item.name, "type": "dir" if item.is_dir() else "file", "path": str(item)}
                        if item.is_dir():
                            e["children"] = _tree(item, cur + 1)
                        entries.append(e)
                except PermissionError:
                    pass
                return entries
            return json.dumps({"ok": True, "result": _tree(p, 1)})

        elif action == "mkdir":
            p.mkdir(parents=True, exist_ok=True)
            return json.dumps({"ok": True, "result": f"Created: {p}"})

        else:
            return json.dumps({"ok": False, "error": f"Unknown action: {action}"})

    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


# ─────────────────────────────────────────────
# Tool: shell
# ─────────────────────────────────────────────

@mcp.tool(name="shell", annotations={
    "title": "Shell & Process Manager",
    "readOnlyHint": False, "destructiveHint": True,
    "idempotentHint": False, "openWorldHint": True,
})
async def shell(params: ShellInput) -> str:
    """Shell execution and interactive process management.

    Actions:
        exec   → Run command synchronously, return stdout/stderr/returncode.
        start  → Launch long-running process in background session, returns session_id.
        read   → Read new output from a running session.
        write  → Send text to session stdin (e.g. REPL input).
        kill   → Terminate a session.
        list   → List all active sessions.

    Returns: JSON {ok, result} or {ok: false, error}.
    """
    try:
        action = params.action.lower()
        timeout = (params.timeout_ms or 10000) / 1000

        if action == "exec":
            if not params.command:
                return json.dumps({"ok": False, "error": "command required."})
            result = subprocess.run(
                params.command, shell=True, cwd=params.cwd,
                capture_output=True, text=True, timeout=timeout,
            )
            return json.dumps({"ok": True, "result": {
                "stdout": result.stdout, "stderr": result.stderr, "returncode": result.returncode,
            }})

        elif action == "start":
            if not params.command:
                return json.dumps({"ok": False, "error": "command required."})
            proc = await asyncio.create_subprocess_shell(
                params.command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=params.cwd,
            )
            sid = f"s{int(time.time() * 1000) % 100000}"
            _SESSIONS[sid] = {"proc": proc, "command": params.command, "started": _now_iso()}
            await asyncio.sleep(0.3)
            out = ""
            try:
                out_bytes = await asyncio.wait_for(proc.stdout.read(4096), timeout=1.0)
                out = out_bytes.decode("utf-8", errors="replace")
            except asyncio.TimeoutError:
                pass
            return json.dumps({"ok": True, "result": {
                "session_id": sid, "is_running": proc.returncode is None, "output": out,
            }})

        elif action == "read":
            if not params.session_id or params.session_id not in _SESSIONS:
                return json.dumps({"ok": False, "error": f"Session not found: {params.session_id}"})
            proc = _SESSIONS[params.session_id]["proc"]
            out = ""
            try:
                out_bytes = await asyncio.wait_for(proc.stdout.read(8192), timeout=timeout)
                out = out_bytes.decode("utf-8", errors="replace")
            except asyncio.TimeoutError:
                pass
            return json.dumps({"ok": True, "result": {
                "session_id": params.session_id, "is_running": proc.returncode is None, "output": out,
            }})

        elif action == "write":
            if not params.session_id or params.session_id not in _SESSIONS:
                return json.dumps({"ok": False, "error": f"Session not found: {params.session_id}"})
            proc = _SESSIONS[params.session_id]["proc"]
            text = (params.input or "")
            if not text.endswith("\n"):
                text += "\n"
            proc.stdin.write(text.encode("utf-8"))
            await proc.stdin.drain()
            await asyncio.sleep(0.3)
            out = ""
            try:
                out_bytes = await asyncio.wait_for(proc.stdout.read(8192), timeout=timeout)
                out = out_bytes.decode("utf-8", errors="replace")
            except asyncio.TimeoutError:
                pass
            return json.dumps({"ok": True, "result": {
                "session_id": params.session_id, "is_running": proc.returncode is None, "output": out,
            }})

        elif action == "kill":
            if not params.session_id or params.session_id not in _SESSIONS:
                return json.dumps({"ok": False, "error": f"Session not found: {params.session_id}"})
            proc = _SESSIONS.pop(params.session_id)["proc"]
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                proc.kill()
            return json.dumps({"ok": True, "result": f"Session {params.session_id} terminated."})

        elif action == "list":
            return json.dumps({"ok": True, "result": [
                {"session_id": sid, "command": s["command"], "started": s["started"],
                 "is_running": s["proc"].returncode is None}
                for sid, s in _SESSIONS.items()
            ]})

        else:
            return json.dumps({"ok": False, "error": f"Unknown action: {action}"})

    except subprocess.TimeoutExpired:
        return json.dumps({"ok": False, "error": "Command timed out."})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


# ─────────────────────────────────────────────
# Tool: search
# ─────────────────────────────────────────────

@mcp.tool(name="search", annotations={
    "title": "File Search",
    "readOnlyHint": True, "destructiveHint": False,
    "idempotentHint": True, "openWorldHint": False,
})
async def search(params: SearchInput) -> str:
    """Search files by name and/or text content.

    Modes:
        name    → Filenames containing query (case-insensitive).
        content → Files whose text contains query. Returns line number and snippet.
        both    → Combines both.

    Returns: JSON {ok, count, results} or {ok: false, error}.
    """
    try:
        root = Path(params.path)
        mode = (params.mode or "both").lower()
        q = params.query.lower()
        results: list[dict[str, Any]] = []
        files = list(root.rglob(params.glob or "*"))

        for f in files:
            if len(results) >= (params.max_results or 50):
                break
            if not f.is_file():
                continue
            name_match = mode in ("name", "both") and q in f.name.lower()
            content_match, snippet, line_num = False, None, None
            if mode in ("content", "both"):
                try:
                    text = f.read_text(encoding="utf-8", errors="ignore")
                    idx = text.lower().find(q)
                    if idx != -1:
                        content_match = True
                        line_num = text[:idx].count("\n") + 1
                        s, e = max(0, idx - 40), min(len(text), idx + len(params.query) + 40)
                        snippet = text[s:e].replace("\n", " ").strip()
                except Exception:
                    pass
            if name_match or content_match:
                entry: dict[str, Any] = {"path": str(f)}
                if content_match:
                    entry["line"] = line_num
                    entry["snippet"] = snippet
                entry["match"] = "both" if (name_match and content_match) else ("name" if name_match else "content")
                results.append(entry)

        return json.dumps({"ok": True, "count": len(results), "results": results})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


# ─────────────────────────────────────────────
# Tool: project
# ─────────────────────────────────────────────

@mcp.tool(name="project", annotations={
    "title": "Project Manager",
    "readOnlyHint": False, "destructiveHint": False,
    "idempotentHint": False, "openWorldHint": False,
})
async def project(params: ProjectInput) -> str:
    """Manage spec-driven project blueprints stored in .hob/ inside a project root.

    Actions:
        init   → Creates .hob/hob_hup.json + requirements.md, design.md, tasks.md.
        read   → Returns manifest JSON + content of all three spec files.
        update → Writes markdown to a spec phase (requirements|design|tasks).
        list   → Scans recursively for all hob_hup.json manifests.

    Returns: JSON {ok, result} or {ok: false, error}.
    """
    try:
        action = params.action.lower()

        if action == "init":
            if not params.name:
                return json.dumps({"ok": False, "error": "name required for init."})
            hob = _hob_path(params.path)
            hob.mkdir(parents=True, exist_ok=True)
            manifest = {
                "name": params.name, "description": params.description or "",
                "created": _now_iso(), "updated": _now_iso(), "tasks": [],
            }
            _save_manifest(params.path, manifest)
            for phase in ("requirements", "design", "tasks"):
                pf = hob / f"{phase}.md"
                if not pf.exists():
                    pf.write_text(f"# {phase.capitalize()}\n\n", encoding="utf-8")
            return json.dumps({"ok": True, "result": f"Project '{params.name}' initialized at {hob}"})

        elif action == "read":
            manifest = _load_manifest(params.path)
            hob = _hob_path(params.path)
            specs = {
                phase: (hob / f"{phase}.md").read_text(encoding="utf-8")
                if (hob / f"{phase}.md").exists() else ""
                for phase in ("requirements", "design", "tasks")
            }
            return json.dumps({"ok": True, "result": {"manifest": manifest, "specs": specs}})

        elif action == "update":
            if params.phase not in ("requirements", "design", "tasks"):
                return json.dumps({"ok": False, "error": "phase must be requirements, design, or tasks."})
            _load_manifest(params.path)
            phase_file = _hob_path(params.path) / f"{params.phase}.md"
            phase_file.write_text(params.content or "", encoding="utf-8")
            manifest = _load_manifest(params.path)
            manifest["updated"] = _now_iso()
            _save_manifest(params.path, manifest)
            return json.dumps({"ok": True, "result": f"Updated {params.phase}.md"})

        elif action == "list":
            projects = []
            for mp in Path(params.path).rglob("hob_hup.json"):
                try:
                    data = json.loads(mp.read_text(encoding="utf-8"))
                    projects.append({
                        "path": str(mp.parent.parent), "name": data.get("name"),
                        "description": data.get("description"), "updated": data.get("updated"),
                        "task_count": len(data.get("tasks", [])),
                    })
                except Exception:
                    pass
            return json.dumps({"ok": True, "count": len(projects), "result": projects})

        else:
            return json.dumps({"ok": False, "error": f"Unknown action: {action}"})

    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


# ─────────────────────────────────────────────
# Tool: task
# ─────────────────────────────────────────────

@mcp.tool(name="task", annotations={
    "title": "Task Manager",
    "readOnlyHint": False, "destructiveHint": False,
    "idempotentHint": False, "openWorldHint": False,
})
async def task(params: TaskInput) -> str:
    """Create, read, update, and list tasks within a Hob Hup project.

    Actions:
        create → Add task to manifest. Auto-generates ID (T001, T002...).
        read   → Return single task by task_id.
        update → Change status or notes.
        list   → Return all tasks, optionally filtered by status.

    Statuses: pending | in_progress | done | blocked

    Returns: JSON {ok, result} or {ok: false, error}.
    """
    try:
        action = params.action.lower()
        manifest = _load_manifest(params.path)
        tasks: list[dict] = manifest.setdefault("tasks", [])

        if action == "create":
            if not params.title:
                return json.dumps({"ok": False, "error": "title required."})
            tid = f"T{len(tasks) + 1:03d}"
            new_task = {
                "id": tid, "title": params.title,
                "status": params.status or "pending",
                "notes": params.notes or "",
                "created": _now_iso(), "updated": _now_iso(),
            }
            tasks.append(new_task)
            manifest["updated"] = _now_iso()
            _save_manifest(params.path, manifest)
            return json.dumps({"ok": True, "result": new_task})

        elif action == "read":
            if not params.task_id:
                return json.dumps({"ok": False, "error": "task_id required."})
            found = next((t for t in tasks if t["id"] == params.task_id), None)
            if not found:
                return json.dumps({"ok": False, "error": f"Task {params.task_id} not found."})
            return json.dumps({"ok": True, "result": found})

        elif action == "update":
            if not params.task_id:
                return json.dumps({"ok": False, "error": "task_id required."})
            found = next((t for t in tasks if t["id"] == params.task_id), None)
            if not found:
                return json.dumps({"ok": False, "error": f"Task {params.task_id} not found."})
            if params.status:
                found["status"] = params.status
            if params.notes is not None:
                found["notes"] = params.notes
            found["updated"] = _now_iso()
            manifest["updated"] = _now_iso()
            _save_manifest(params.path, manifest)
            return json.dumps({"ok": True, "result": found})

        elif action == "list":
            filtered = [t for t in tasks if t["status"] == params.status] if params.status else tasks
            return json.dumps({"ok": True, "count": len(filtered), "result": filtered})

        else:
            return json.dumps({"ok": False, "error": f"Unknown action: {action}"})

    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


# ─────────────────────────────────────────────
# Tool: repo
# ─────────────────────────────────────────────

@mcp.tool(name="repo", annotations={
    "title": "GitHub Repo Manager",
    "readOnlyHint": False, "destructiveHint": True,
    "idempotentHint": False, "openWorldHint": True,
})
async def repo(params: RepoInput) -> str:
    """Manage GitHub repositories.

    Actions:
        create → New repo under the authenticated user.
        list   → Your repos sorted by updated_at.
        get    → Full details of a repo.
        delete → Permanently delete a repo (destructive).
        log    → Recent commits on default branch.

    Returns: JSON {ok, result} or {ok: false, error}.
    """
    try:
        gh = _gh()
        action = params.action.lower()

        if action == "create":
            if not params.name:
                return json.dumps({"ok": False, "error": "name required."})
            r = gh.get_user().create_repo(
                name=params.name, description=params.description or "",
                private=params.private or False, auto_init=True,
            )
            return json.dumps({"ok": True, "result": {
                "name": r.name, "full_name": r.full_name,
                "url": r.html_url, "private": r.private, "default_branch": r.default_branch,
            }})

        elif action == "list":
            repos = [
                {"name": r.name, "full_name": r.full_name, "private": r.private,
                 "description": r.description,
                 "updated_at": r.updated_at.isoformat() if r.updated_at else None,
                 "url": r.html_url}
                for r in gh.get_user().get_repos(sort="updated")[: params.limit or 20]
            ]
            return json.dumps({"ok": True, "count": len(repos), "result": repos})

        elif action == "get":
            if not params.name:
                return json.dumps({"ok": False, "error": "name required."})
            full = params.name if "/" in params.name else f"{_gh_user()}/{params.name}"
            r = gh.get_repo(full)
            return json.dumps({"ok": True, "result": {
                "name": r.name, "full_name": r.full_name, "description": r.description,
                "private": r.private, "default_branch": r.default_branch,
                "stars": r.stargazers_count, "forks": r.forks_count,
                "open_issues": r.open_issues_count, "url": r.html_url,
                "clone_url": r.clone_url,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }})

        elif action == "delete":
            if not params.name:
                return json.dumps({"ok": False, "error": "name required."})
            full = params.name if "/" in params.name else f"{_gh_user()}/{params.name}"
            gh.get_repo(full).delete()
            return json.dumps({"ok": True, "result": f"Deleted: {full}"})

        elif action == "log":
            if not params.name:
                return json.dumps({"ok": False, "error": "name required."})
            full = params.name if "/" in params.name else f"{_gh_user()}/{params.name}"
            r = gh.get_repo(full)
            commits = [
                {"sha": c.sha[:8], "message": c.commit.message.split("\n")[0],
                 "author": c.commit.author.name,
                 "date": c.commit.author.date.isoformat() if c.commit.author.date else None}
                for c in r.get_commits()[: params.limit or 20]
            ]
            return json.dumps({"ok": True, "count": len(commits), "result": commits})

        else:
            return json.dumps({"ok": False, "error": f"Unknown action: {action}"})

    except GithubException as e:
        return json.dumps({"ok": False, "error": _gh_error(e)})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


# ─────────────────────────────────────────────
# Tool: repo_file
# ─────────────────────────────────────────────

@mcp.tool(name="repo_file", annotations={
    "title": "GitHub Repo File Editor",
    "readOnlyHint": False, "destructiveHint": True,
    "idempotentHint": False, "openWorldHint": True,
})
async def repo_file(params: RepoFileInput) -> str:
    """Read, write, or delete files in a GitHub repository.

    Actions:
        read   → Returns decoded file content, sha, size.
        write  → Creates or updates a file. Auto-detects create vs update. Requires message.
        delete → Removes a file. Requires message.

    Returns: JSON {ok, result} or {ok: false, error}.
    """
    try:
        gh = _gh()
        full = params.repo if "/" in params.repo else f"{_gh_user()}/{params.repo}"
        r = gh.get_repo(full)
        branch = params.branch or r.default_branch
        action = params.action.lower()

        if action == "read":
            f = r.get_contents(params.path, ref=branch)
            return json.dumps({"ok": True, "result": {
                "path": f.path,
                "content": f.decoded_content.decode("utf-8", errors="replace"),
                "sha": f.sha, "size": f.size,
            }})

        elif action == "write":
            if not params.message:
                return json.dumps({"ok": False, "error": "message required."})
            content_bytes = (params.content or "").encode("utf-8")
            try:
                existing = r.get_contents(params.path, ref=branch)
                result = r.update_file(params.path, params.message, content_bytes, existing.sha, branch=branch)
                op = "updated"
            except GithubException:
                result = r.create_file(params.path, params.message, content_bytes, branch=branch)
                op = "created"
            return json.dumps({"ok": True, "result": {"op": op, "path": params.path, "commit": result["commit"].sha[:8]}})

        elif action == "delete":
            if not params.message:
                return json.dumps({"ok": False, "error": "message required."})
            f = r.get_contents(params.path, ref=branch)
            r.delete_file(params.path, params.message, f.sha, branch=branch)
            return json.dumps({"ok": True, "result": f"Deleted {params.path} from {full}"})

        else:
            return json.dumps({"ok": False, "error": f"Unknown action: {action}"})

    except GithubException as e:
        return json.dumps({"ok": False, "error": _gh_error(e)})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


# ─────────────────────────────────────────────
# Tool: issue
# ─────────────────────────────────────────────

@mcp.tool(name="issue", annotations={
    "title": "GitHub Issues",
    "readOnlyHint": False, "destructiveHint": False,
    "idempotentHint": False, "openWorldHint": True,
})
async def issue(params: IssueInput) -> str:
    """Create, list, read, update, and close GitHub issues.

    Returns: JSON {ok, result} or {ok: false, error}.
    """
    try:
        gh = _gh()
        full = params.repo if "/" in params.repo else f"{_gh_user()}/{params.repo}"
        r = gh.get_repo(full)
        action = params.action.lower()

        def _fmt(i: Any) -> dict:
            return {
                "number": i.number, "title": i.title, "state": i.state, "body": i.body,
                "labels": [lb.name for lb in i.labels],
                "created_at": i.created_at.isoformat() if i.created_at else None,
                "url": i.html_url,
            }

        if action == "create":
            if not params.title:
                return json.dumps({"ok": False, "error": "title required."})
            kw: dict[str, Any] = {"title": params.title}
            if params.body:
                kw["body"] = params.body
            if params.labels:
                kw["labels"] = params.labels
            return json.dumps({"ok": True, "result": _fmt(r.create_issue(**kw))})

        elif action == "list":
            issues = [_fmt(i) for i in r.get_issues(state=params.state or "open")[: params.limit or 20]]
            return json.dumps({"ok": True, "count": len(issues), "result": issues})

        elif action == "get":
            if not params.issue_number:
                return json.dumps({"ok": False, "error": "issue_number required."})
            return json.dumps({"ok": True, "result": _fmt(r.get_issue(params.issue_number))})

        elif action == "update":
            if not params.issue_number:
                return json.dumps({"ok": False, "error": "issue_number required."})
            i = r.get_issue(params.issue_number)
            kw = {}
            if params.title:
                kw["title"] = params.title
            if params.body is not None:
                kw["body"] = params.body
            if params.labels is not None:
                kw["labels"] = params.labels
            i.edit(**kw)
            return json.dumps({"ok": True, "result": _fmt(i)})

        elif action == "close":
            if not params.issue_number:
                return json.dumps({"ok": False, "error": "issue_number required."})
            i = r.get_issue(params.issue_number)
            i.edit(state="closed")
            return json.dumps({"ok": True, "result": f"Issue #{params.issue_number} closed."})

        else:
            return json.dumps({"ok": False, "error": f"Unknown action: {action}"})

    except GithubException as e:
        return json.dumps({"ok": False, "error": _gh_error(e)})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


# ─────────────────────────────────────────────
# Tool: branch_pr
# ─────────────────────────────────────────────

@mcp.tool(name="branch_pr", annotations={
    "title": "GitHub Branches & Pull Requests",
    "readOnlyHint": False, "destructiveHint": False,
    "idempotentHint": False, "openWorldHint": True,
})
async def branch_pr(params: BranchPrInput) -> str:
    """Create and list branches and pull requests.

    Actions:
        create_branch  → New branch from base.
        list_branches  → All branches in repo.
        create_pr      → Open PR from branch → base.
        list_prs       → Open pull requests.
        merge_pr       → Squash-merge a PR by number.

    Returns: JSON {ok, result} or {ok: false, error}.
    """
    try:
        gh = _gh()
        full = params.repo if "/" in params.repo else f"{_gh_user()}/{params.repo}"
        r = gh.get_repo(full)
        action = params.action.lower()

        if action == "create_branch":
            if not params.branch:
                return json.dumps({"ok": False, "error": "branch required."})
            base = params.base or r.default_branch
            sha = r.get_branch(base).commit.sha
            r.create_git_ref(ref=f"refs/heads/{params.branch}", sha=sha)
            return json.dumps({"ok": True, "result": f"Branch '{params.branch}' created from '{base}'."})

        elif action == "list_branches":
            branches = [{"name": b.name, "sha": b.commit.sha[:8]}
                        for b in r.get_branches()[: params.limit or 20]]
            return json.dumps({"ok": True, "count": len(branches), "result": branches})

        elif action == "create_pr":
            if not params.branch or not params.title:
                return json.dumps({"ok": False, "error": "branch and title required."})
            pr = r.create_pull(
                title=params.title, body=params.body or "",
                head=params.branch, base=params.base or r.default_branch,
            )
            return json.dumps({"ok": True, "result": {
                "number": pr.number, "title": pr.title, "state": pr.state,
                "url": pr.html_url, "head": pr.head.ref, "base": pr.base.ref,
            }})

        elif action == "list_prs":
            prs = [
                {"number": pr.number, "title": pr.title, "head": pr.head.ref, "base": pr.base.ref,
                 "url": pr.html_url,
                 "created_at": pr.created_at.isoformat() if pr.created_at else None}
                for pr in r.get_pulls(state="open")[: params.limit or 20]
            ]
            return json.dumps({"ok": True, "count": len(prs), "result": prs})

        elif action == "merge_pr":
            if not params.pr_number:
                return json.dumps({"ok": False, "error": "pr_number required."})
            result = r.get_pull(params.pr_number).merge(merge_method="squash")
            return json.dumps({"ok": True, "result": {
                "merged": result.merged, "message": result.message,
                "sha": result.sha[:8] if result.sha else None,
            }})

        else:
            return json.dumps({"ok": False, "error": f"Unknown action: {action}"})

    except GithubException as e:
        return json.dumps({"ok": False, "error": _gh_error(e)})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


# ─────────────────────────────────────────────
# Tool: sysinfo
# ─────────────────────────────────────────────

@mcp.tool(name="sysinfo", annotations={
    "title": "System Information",
    "readOnlyHint": True, "destructiveHint": False,
    "idempotentHint": True, "openWorldHint": False,
})
async def sysinfo(
    sort_by: Optional[str] = "memory",
    limit: Optional[int] = 10,
    filter: Optional[str] = None,
) -> str:
    """Read-only snapshot: CPU, memory, disk, uptime, top processes.

    Returns: JSON {ok, result} with cpu, memory, disks, uptime, top_processes.
    """
    try:
        sort_key = "cpu_percent" if (sort_by or "memory").lower() == "cpu" else "memory_percent"
        name_filter = (filter or "").lower()
        cpu_pct = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory()
        disks = []
        for part in psutil.disk_partitions(all=False):
            try:
                u = psutil.disk_usage(part.mountpoint)
                disks.append({"mountpoint": part.mountpoint, "total": _fmt_size(u.total),
                               "used": _fmt_size(u.used), "free": _fmt_size(u.free), "percent": u.percent})
            except (PermissionError, OSError):
                pass
        uptime_secs = int(time.time() - psutil.boot_time())
        d, r = divmod(uptime_secs, 86400)
        h, m = divmod(r, 3600)
        procs = []
        for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
            try:
                info = p.info
                if name_filter and name_filter not in (info["name"] or "").lower():
                    continue
                procs.append(info)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        procs.sort(key=lambda x: x.get(sort_key) or 0, reverse=True)
        top = [{"pid": p["pid"], "name": p["name"],
                "cpu_pct": round(p.get("cpu_percent") or 0, 1),
                "mem_pct": round(p.get("memory_percent") or 0, 2)}
               for p in procs[: limit or 10]]
        return json.dumps({"ok": True, "result": {
            "platform": platform.system(),
            "cpu": {"cores": psutil.cpu_count(), "percent": cpu_pct},
            "memory": {"total": _fmt_size(mem.total), "used": _fmt_size(mem.used),
                       "free": _fmt_size(mem.available), "percent": mem.percent},
            "disks": disks,
            "uptime": f"{d}d {h}h {m // 60}m",
            "top_processes": top,
        }})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


# ─────────────────────────────────────────────
# Run
# ─────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run()
