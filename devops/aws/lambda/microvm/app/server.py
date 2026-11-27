"""FastAPI sandbox server for AWS Lambda MicroVMs POC."""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import platform
import socket
import subprocess
import time
import traceback
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

app = FastAPI(title="AWS Lambda MicroVMs POC", version="0.1.0")

# Process-level state: preserved in RAM across Firecracker suspend/resume
BOOT_ID: str = str(uuid.uuid4())
BOOT_TIME: float = time.time()
MEMORY_STATE: dict[str, Any] = {}
RAM_ALLOCATIONS: dict[str, bytes] = {}
PYTHON_GLOBALS: dict[str, Any] = {"__name__": "__sandbox__"}
REQUEST_COUNT: int = 0

WORKSPACE_DIR = Path(os.environ.get("WORKSPACE_DIR", "/tmp/microvm-workspace"))
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = WORKSPACE_DIR / "state.json"

MAX_ALLOC_MB = 256


class StatePayload(BaseModel):
    key: str
    value: Any
    persist_to_disk: bool = True
    alloc_mb: int = Field(default=0, ge=0, le=MAX_ALLOC_MB)


class PythonExecPayload(BaseModel):
    code: str


class ShellExecPayload(BaseModel):
    command: str
    timeout: int = Field(default=30, ge=1, le=300)


def _next_request_count() -> int:
    global REQUEST_COUNT
    REQUEST_COUNT += 1
    return REQUEST_COUNT


def _load_disk_state() -> dict[str, Any]:
    if not STATE_FILE.exists():
        return {}
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _list_workspace_files() -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for entry in sorted(WORKSPACE_DIR.iterdir()):
        if entry.is_file():
            stat = entry.stat()
            files.append(
                {
                    "name": entry.name,
                    "size_bytes": stat.st_size,
                    "mtime": stat.st_mtime,
                }
            )
    return files


@app.get("/health")
def health() -> dict[str, Any]:
    """Return process identity and uptime to verify suspend/resume preservation."""
    req_num = _next_request_count()
    return {
        "status": "ok",
        "boot_id": BOOT_ID,
        "boot_time": BOOT_TIME,
        "uptime_seconds": round(time.time() - BOOT_TIME, 3),
        "pid": os.getpid(),
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "request_count": req_num,
    }


@app.get("/state")
def get_state() -> dict[str, Any]:
    """Inspect in-memory state, RAM allocations, and persisted disk state."""
    req_num = _next_request_count()
    mem_summary = {
        k: {
            "value": v,
            "ram_buffer_mb": len(RAM_ALLOCATIONS[k]) // (1024 * 1024)
            if k in RAM_ALLOCATIONS
            else 0,
        }
        for k, v in MEMORY_STATE.items()
    }
    return {
        "boot_id": BOOT_ID,
        "request_count": req_num,
        "memory_state": mem_summary,
        "total_ram_allocated_mb": sum(len(b) for b in RAM_ALLOCATIONS.values()) // (1024 * 1024),
        "disk_state": _load_disk_state(),
        "workspace_files": _list_workspace_files(),
    }


@app.post("/state")
def set_state(payload: StatePayload) -> dict[str, Any]:
    """Store state in RAM, optionally allocate a RAM buffer, and optionally persist to disk."""
    req_num = _next_request_count()
    MEMORY_STATE[payload.key] = payload.value

    if payload.alloc_mb > 0:
        RAM_ALLOCATIONS[payload.key] = b"\xab" * (payload.alloc_mb * 1024 * 1024)

    if payload.persist_to_disk:
        disk_state = _load_disk_state()
        disk_state[payload.key] = payload.value
        STATE_FILE.write_text(json.dumps(disk_state, indent=2), encoding="utf-8")

    return {
        "status": "saved",
        "boot_id": BOOT_ID,
        "request_count": req_num,
        "key": payload.key,
        "persisted_to_disk": payload.persist_to_disk,
        "ram_allocated_mb": payload.alloc_mb,
    }


@app.post("/exec/python")
def exec_python(payload: PythonExecPayload) -> dict[str, Any]:
    """Execute Python code in a persistent session namespace."""
    _next_request_count()
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    error: str | None = None
    start = time.perf_counter()

    with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
        try:
            exec(compile(payload.code, "<sandbox>", "exec"), PYTHON_GLOBALS)
        except Exception:
            error = traceback.format_exc()

    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    defined_vars = sorted(
        k for k in PYTHON_GLOBALS if not k.startswith("__") and k != "__builtins__"
    )
    return {
        "boot_id": BOOT_ID,
        "stdout": stdout_buf.getvalue(),
        "stderr": stderr_buf.getvalue(),
        "error": error,
        "duration_ms": duration_ms,
        "defined_vars": defined_vars,
    }


@app.post("/exec/shell")
def exec_shell(payload: ShellExecPayload) -> dict[str, Any]:
    """Execute a shell command inside the isolated MicroVM workspace."""
    _next_request_count()
    start = time.perf_counter()
    try:
        proc = subprocess.run(
            payload.command,
            shell=True,
            cwd=WORKSPACE_DIR,
            capture_output=True,
            text=True,
            timeout=payload.timeout,
        )
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "boot_id": BOOT_ID,
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "duration_ms": duration_ms,
        }
    except subprocess.TimeoutExpired as exc:
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "boot_id": BOOT_ID,
            "returncode": -1,
            "stdout": exc.stdout or "",
            "stderr": f"Command timed out after {payload.timeout}s",
            "duration_ms": duration_ms,
        }


@app.get("/files")
def list_files() -> dict[str, Any]:
    """List files in the MicroVM workspace directory."""
    _next_request_count()
    return {
        "boot_id": BOOT_ID,
        "workspace_dir": str(WORKSPACE_DIR),
        "files": _list_workspace_files(),
    }


@app.get("/stream/logs")
async def stream_logs(count: int = 5, interval: float = 0.5) -> StreamingResponse:
    """Stream live Server-Sent Events (SSE) ticks."""
    _next_request_count()
    clamped_count = max(1, min(count, 60))
    clamped_interval = max(0.05, min(interval, 5.0))

    async def event_generator():
        for i in range(1, clamped_count + 1):
            payload = {
                "seq": i,
                "total": clamped_count,
                "boot_id": BOOT_ID,
                "ts": time.time(),
            }
            yield f"data: {json.dumps(payload)}\n\n"
            if i < clamped_count:
                await asyncio.sleep(clamped_interval)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


async def _stream_pipe(
    websocket: WebSocket,
    stream: asyncio.StreamReader | None,
    stream_name: str,
) -> None:
    if stream is None:
        return
    while True:
        line = await stream.readline()
        if not line:
            break
        await websocket.send_json(
            {
                "type": "output",
                "stream": stream_name,
                "line": line.decode("utf-8", errors="replace").rstrip("\r\n"),
            }
        )


@app.websocket("/ws/terminal")
async def ws_terminal(websocket: WebSocket) -> None:
    """Persistent WebSocket endpoint for streaming shell commands and heartbeats."""
    await websocket.accept()
    await websocket.send_json(
        {
            "type": "welcome",
            "boot_id": BOOT_ID,
            "hostname": socket.gethostname(),
            "workspace_dir": str(WORKSPACE_DIR),
        }
    )

    try:
        while True:
            msg = await websocket.receive_json()
            msg_type = msg.get("type")

            if msg_type == "ping":
                await websocket.send_json(
                    {
                        "type": "pong",
                        "boot_id": BOOT_ID,
                        "ts": time.time(),
                    }
                )
            elif msg_type == "shell":
                command = str(msg.get("command", "")).strip()
                if not command:
                    await websocket.send_json({"type": "error", "message": "Empty command"})
                    continue

                proc = await asyncio.create_subprocess_shell(
                    command,
                    cwd=WORKSPACE_DIR,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await asyncio.gather(
                    _stream_pipe(websocket, proc.stdout, "stdout"),
                    _stream_pipe(websocket, proc.stderr, "stderr"),
                )
                returncode = await proc.wait()
                await websocket.send_json({"type": "exit", "returncode": returncode})
            elif msg_type == "tick":
                count = max(1, min(int(msg.get("count", 5)), 60))
                interval = max(0.05, min(float(msg.get("interval", 0.3)), 5.0))
                for i in range(1, count + 1):
                    await websocket.send_json(
                        {
                            "type": "tick",
                            "seq": i,
                            "total": count,
                            "boot_id": BOOT_ID,
                            "ts": time.time(),
                        }
                    )
                    if i < count:
                        await asyncio.sleep(interval)
            else:
                await websocket.send_json(
                    {
                        "type": "error",
                        "message": f"Unsupported message type: {msg_type}",
                    }
                )
    except WebSocketDisconnect:
        pass
