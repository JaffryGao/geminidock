#!/usr/bin/env python3
"""Universal stdio MCP bridge for official googlecolab/colab-mcp (zero third-party deps, Python 3.9+).

Why this bridge exists:
1. Official googlecolab/colab-mcp only registers `open_colab_browser_connection` at startup and
   dynamically reveals notebook/GPU tools via `notifications/tools/list_changed` after the browser
   connects. Hosts that cache `tools/list` at startup (such as Antigravity, Codex, or Cursor) would
   otherwise never see the unlocked notebook tools.
2. This bridge launches the official locally installed `colab-mcp` binary as a child process,
   forwards native tools and `notifications/tools/list_changed` transparently for dynamic clients
   (Claude Code / Gemini CLI / Windsurf), AND exposes 4 static meta-tools (`colab_connect`,
   `colab_status`, `colab_list_tools`, `colab_call_tool`) so every MCP host works out of the box.
"""

from __future__ import annotations

import collections
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SERVER_INFO = {"name": "geminidock-colab-mcp", "version": "1.0.0"}
PROTOCOL_VERSION = "2024-11-05"

_STANDARD_PATHS = [
    "/opt/homebrew/bin",
    "/opt/homebrew/sbin",
    "/usr/local/bin",
    str(Path.home() / ".local" / "bin"),
    "/usr/bin",
    "/bin",
    "/usr/sbin",
    "/sbin",
]

BRIDGE_TOOL_NAMES = frozenset({
    "colab_connect",
    "colab_status",
    "colab_list_tools",
    "colab_call_tool",
})

BRIDGE_TOOLS: list[dict[str, Any]] = [
    {
        "name": "colab_connect",
        "description": (
            "打开并连接浏览器中的 Google Colab 会话（底层调用官方 colab-mcp 的 "
            "open_colab_browser_connection），等待用户在浏览器中确认授权后，自动拉取并返回所有已解锁的 "
            "Colab Notebook/GPU 工具及其参数 Schema。适合把 Python/GPU/TPU 算力计算任务卸载到 Colab 执行。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout_sec": {
                    "type": "integer",
                    "description": "等待浏览器确认连接的超时秒数（默认 75，范围 15-180）",
                    "default": 75,
                },
            },
        },
    },
    {
        "name": "colab_status",
        "description": "查看官方 colab-mcp 子进程状态、浏览器 Colab 会话是否已连接，以及当前已解锁的工具名称列表。",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "colab_list_tools",
        "description": (
            "实时查询官方 colab-mcp 当前可用的全部上游工具及其完整参数 Schema"
            "（当宿主客户端不支持 notifications/tools/list_changed 自动刷新工具列表时使用）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "colab_call_tool",
        "description": (
            "调用官方 colab-mcp 已解锁的任意上游工具（例如 add_code_cell、run_code_cell、get_cells、"
            "update_cell、delete_cell 等）。若尚未连接，请先调用 colab_connect 并用 colab_list_tools 查看参数。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "上游 Colab 工具名（从 colab_connect 或 colab_list_tools 获取）",
                },
                "arguments": {
                    "type": "object",
                    "description": "传给该上游工具的参数对象（默认空对象 {}）",
                },
                "timeout_sec": {
                    "type": "integer",
                    "description": "单次工具调用超时秒数（默认 300，范围 5-1800，跑 GPU cell 可适当调大）",
                    "default": 300,
                },
            },
            "required": ["name"],
        },
    },
]


def _subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    cur = [p for p in env.get("PATH", "").split(":") if p]
    for p in _STANDARD_PATHS:
        if p not in cur:
            cur.append(p)
    env["PATH"] = ":".join(cur)
    return env


def resolve_colab_mcp_cmd() -> list[str]:
    """Resolve the official colab-mcp executable command."""
    env_bin = (
        os.environ.get("GEMINIDOCK_COLAB_MCP_BIN")
        or os.environ.get("COLAB_MCP_BIN")
        or ""
    ).strip()
    if env_bin:
        p = Path(env_bin).expanduser()
        if p.suffix == ".py":
            return [sys.executable, str(p)]
        return [str(p)]

    candidates = [
        SCRIPT_DIR / "colab-mcp" / ".venv" / "bin" / "colab-mcp",
        Path.home() / ".local" / "share" / "geminidock" / "colab-mcp" / ".venv" / "bin" / "colab-mcp",
    ]
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return [str(cand)]

    which_bin = shutil.which("colab-mcp", path=_subprocess_env().get("PATH"))
    if which_bin:
        return [which_bin]

    return [str(candidates[0])]


class _PendingRPC:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.response: dict[str, Any] | None = None
        self.error: str | None = None


class ColabMCPBridge:
    """Thread-safe stdio MCP proxy + static meta-tool wrapper around googlecolab/colab-mcp."""

    def __init__(self, upstream_cmd: list[str] | None = None, client_out=None) -> None:
        self.upstream_cmd = upstream_cmd or resolve_colab_mcp_cmd()
        self._client_out = client_out or sys.stdout
        self._client_write_lock = threading.Lock()
        self._upstream_write_lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._pending_lock = threading.Lock()

        self._proc: subprocess.Popen[str] | None = None
        self._started = False
        self._last_start_error = ""
        self._next_rpc_id = 100000
        self._pending: dict[int, _PendingRPC] = {}
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=40)
        self._cached_upstream_tools: list[dict[str, Any]] = []
        self._list_changed_event = threading.Event()

    def _emit_client(self, payload: dict[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._client_write_lock:
            self._client_out.write(line)
            self._client_out.flush()

    def _is_proc_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _fail_all_pending(self, reason: str) -> None:
        with self._pending_lock:
            items = list(self._pending.values())
            self._pending.clear()
        for slot in items:
            slot.error = reason
            slot.event.set()

    def _stderr_reader_loop(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stderr is not None
        try:
            for raw in proc.stderr:
                text = raw.rstrip("\r\n")
                if text:
                    self._stderr_tail.append(text)
        except Exception:
            pass

    def _stdout_reader_loop(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    self._stderr_tail.append(f"[non-json stdout] {line[:200]}")
                    continue
                if not isinstance(msg, dict):
                    continue

                if "id" in msg and ("result" in msg or "error" in msg):
                    rpc_id = msg.get("id")
                    with self._pending_lock:
                        slot = self._pending.pop(rpc_id, None) if isinstance(rpc_id, int) else None
                    if slot is not None:
                        slot.response = msg
                        slot.event.set()
                    continue

                method = msg.get("method")
                if "id" in msg and method:
                    # Server-to-client request (e.g. ping); answer cleanly so upstream never stalls.
                    try:
                        self._send_upstream_raw({"jsonrpc": "2.0", "id": msg["id"], "result": {}})
                    except Exception:
                        pass
                    continue

                if method:
                    if method == "notifications/tools/list_changed":
                        self._list_changed_event.set()
                        self._emit_client({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
                    elif method in ("notifications/progress", "notifications/message"):
                        self._emit_client(msg)
        finally:
            with self._lifecycle_lock:
                if self._proc is proc:
                    self._started = False
            rc = proc.poll()
            self._fail_all_pending(f"上游 colab-mcp 进程已退出 (exit={rc})")

    def _send_upstream_raw(self, payload: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            raise RuntimeError("上游 colab-mcp 未运行")
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._upstream_write_lock:
            proc.stdin.write(line)
            proc.stdin.flush()

    def _rpc_upstream(self, method: str, params: dict[str, Any] | None = None, timeout_sec: float = 30.0) -> dict[str, Any]:
        with self._pending_lock:
            self._next_rpc_id += 1
            rpc_id = self._next_rpc_id
            slot = _PendingRPC()
            self._pending[rpc_id] = slot

        req: dict[str, Any] = {"jsonrpc": "2.0", "id": rpc_id, "method": method}
        if params is not None:
            req["params"] = params

        try:
            self._send_upstream_raw(req)
        except Exception as exc:
            with self._pending_lock:
                self._pending.pop(rpc_id, None)
            raise RuntimeError(f"发送上游请求失败 ({method}): {exc}") from exc

        if not slot.event.wait(timeout=timeout_sec):
            with self._pending_lock:
                self._pending.pop(rpc_id, None)
            raise TimeoutError(f"等待上游 colab-mcp 响应超时（{method}，>{timeout_sec:.0f}s）")

        if slot.error is not None:
            raise RuntimeError(slot.error)
        assert slot.response is not None
        return slot.response

    def ensure_started(self, timeout_sec: float | None = None) -> tuple[bool, str]:
        if timeout_sec is None:
            try:
                timeout_sec = float(os.environ.get("GEMINIDOCK_COLAB_STARTUP_TIMEOUT_SEC", "20"))
            except ValueError:
                timeout_sec = 20.0

        with self._lifecycle_lock:
            if self._started and self._is_proc_alive():
                return True, ""

            self._cleanup_proc_locked()
            exe = self.upstream_cmd[0]
            if "/" in exe and not Path(exe).exists():
                self._last_start_error = (
                    f"未找到官方 colab-mcp 可执行文件：{exe}。"
                    "请先运行 bash setup-colab.sh 完成安装。"
                )
                return False, self._last_start_error

            try:
                proc = subprocess.Popen(
                    self.upstream_cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                    env=_subprocess_env(),
                )
            except OSError as exc:
                self._last_start_error = (
                    f"启动官方 colab-mcp 失败 ({' '.join(self.upstream_cmd)}): {exc}。"
                    "请运行 bash setup-colab.sh 重新安装。"
                )
                return False, self._last_start_error

            self._proc = proc
            self._stderr_tail.clear()
            threading.Thread(target=self._stdout_reader_loop, args=(proc,), daemon=True).start()
            threading.Thread(target=self._stderr_reader_loop, args=(proc,), daemon=True).start()

        # Perform MCP initialize handshake outside lifecycle lock so reader thread never contends.
        try:
            init_resp = self._rpc_upstream(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": SERVER_INFO,
                },
                timeout_sec=timeout_sec,
            )
            if "error" in init_resp:
                raise RuntimeError(f"上游 initialize 失败: {init_resp['error']}")
            self._send_upstream_raw({"jsonrpc": "2.0", "method": "notifications/initialized"})
            with self._lifecycle_lock:
                self._started = True
                self._last_start_error = ""
            # Warm initial upstream tool cache best-effort.
            try:
                self._refresh_upstream_tools(timeout_sec=5.0)
            except Exception:
                pass
            return True, ""
        except Exception as exc:
            tail = " | ".join(list(self._stderr_tail)[-5:])
            err = f"初始化官方 colab-mcp 失败: {exc}" + (f" (stderr: {tail})" if tail else "")
            with self._lifecycle_lock:
                self._last_start_error = err
                self._cleanup_proc_locked()
            return False, err

    def _cleanup_proc_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._started = False
        if proc is None:
            return
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass

    def close(self) -> None:
        with self._lifecycle_lock:
            self._cleanup_proc_locked()

    def _refresh_upstream_tools(self, timeout_sec: float = 8.0) -> list[dict[str, Any]]:
        resp = self._rpc_upstream("tools/list", {}, timeout_sec=timeout_sec)
        if "error" in resp:
            raise RuntimeError(f"上游 tools/list 失败: {resp['error']}")
        tools = (resp.get("result") or {}).get("tools") or []
        if isinstance(tools, list):
            self._cached_upstream_tools = [t for t in tools if isinstance(t, dict) and t.get("name")]
        return list(self._cached_upstream_tools)

    @staticmethod
    def _unlocked_tools_from(upstream_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [t for t in upstream_tools if t.get("name") != "open_colab_browser_connection"]

    @staticmethod
    def _summarize_tool(tool: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": tool.get("name", ""),
            "description": tool.get("description", ""),
            "inputSchema": tool.get("inputSchema") or {"type": "object", "properties": {}},
        }

    def _merged_tools_list(self) -> list[dict[str, Any]]:
        ok, _ = self.ensure_started()
        upstream_tools: list[dict[str, Any]] = []
        if ok:
            try:
                upstream_tools = self._refresh_upstream_tools(timeout_sec=5.0)
            except Exception:
                upstream_tools = list(self._cached_upstream_tools)
        merged = list(BRIDGE_TOOLS)
        seen = set(BRIDGE_TOOL_NAMES)
        for tool in upstream_tools:
            name = str(tool.get("name") or "")
            if name and name not in seen:
                merged.append(tool)
                seen.add(name)
        return merged

    def _handle_colab_status(self) -> dict[str, Any]:
        ok, err = self.ensure_started()
        upstream_tools: list[dict[str, Any]] = []
        if ok:
            try:
                upstream_tools = self._refresh_upstream_tools(timeout_sec=5.0)
            except Exception as exc:
                err = str(exc)
        unlocked = self._unlocked_tools_from(upstream_tools)
        payload = {
            "upstream_running": ok and self._is_proc_alive(),
            "upstream_cmd": self.upstream_cmd,
            "connected": len(unlocked) > 0,
            "unlocked_tool_count": len(unlocked),
            "unlocked_tools": [t["name"] for t in unlocked],
            "all_upstream_tools": [t["name"] for t in upstream_tools],
            "error": err or self._last_start_error,
        }
        return {
            "isError": not ok,
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
        }

    def _handle_colab_list_tools(self) -> dict[str, Any]:
        ok, err = self.ensure_started()
        if not ok:
            return {"isError": True, "content": [{"type": "text", "text": err}]}
        try:
            upstream_tools = self._refresh_upstream_tools(timeout_sec=10.0)
        except Exception as exc:
            return {"isError": True, "content": [{"type": "text", "text": f"获取 Colab 工具列表失败: {exc}"}]}
        unlocked = self._unlocked_tools_from(upstream_tools)
        payload = {
            "connected": len(unlocked) > 0,
            "unlocked_tool_count": len(unlocked),
            "tools": [self._summarize_tool(t) for t in upstream_tools],
            "hint": (
                "已连接 Colab，可使用 colab_call_tool(name=..., arguments=...) 调用上述任意工具。"
                if unlocked
                else "当前尚未连接 Colab 浏览器会话，请先调用 colab_connect。"
            ),
        }
        return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}]}

    def _handle_colab_connect(self, args: dict[str, Any]) -> dict[str, Any]:
        ok, err = self.ensure_started()
        if not ok:
            return {"isError": True, "content": [{"type": "text", "text": err}]}

        raw_timeout = args.get("timeout_sec", 75)
        try:
            timeout_sec = max(15.0, min(180.0, float(raw_timeout)))
        except (TypeError, ValueError):
            timeout_sec = 75.0

        self._list_changed_event.clear()
        try:
            resp = self._rpc_upstream(
                "tools/call",
                {"name": "open_colab_browser_connection", "arguments": {}},
                timeout_sec=timeout_sec,
            )
        except Exception as exc:
            return {"isError": True, "content": [{"type": "text", "text": f"连接 Colab 失败: {exc}"}]}

        if "error" in resp:
            return {"isError": True, "content": [{"type": "text", "text": f"open_colab_browser_connection 返回错误: {resp['error']}"}]}

        call_result = resp.get("result") or {}
        # Give the browser frontend a brief moment to emit list_changed if needed.
        self._list_changed_event.wait(timeout=1.0)
        upstream_tools: list[dict[str, Any]] = []
        try:
            upstream_tools = self._refresh_upstream_tools(timeout_sec=8.0)
        except Exception:
            upstream_tools = list(self._cached_upstream_tools)

        unlocked = self._unlocked_tools_from(upstream_tools)
        raw_text = ""
        for item in call_result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                raw_text += str(item.get("text") or "")
        structured = call_result.get("structuredContent") or {}
        reported_ok = (structured.get("result") is True) or (raw_text.strip().lower() == "true")
        connected = len(unlocked) > 0 or reported_ok

        payload = {
            "connected": connected,
            "message": (
                f"已连接浏览器中的 Google Colab 会话，共解锁 {len(unlocked)} 个 Notebook/GPU 工具。"
                "可直接用 colab_call_tool(name=..., arguments=...) 调用。"
                if connected
                else "未能在超时时间内完成 Colab 浏览器连接。请在刚打开的 Colab 标签页中登录 Google 账号并点击允许连接，然后重新调用 colab_connect。"
            ),
            "unlocked_tool_count": len(unlocked),
            "tools": [self._summarize_tool(t) for t in unlocked],
        }
        return {
            "isError": not connected,
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
        }

    def _handle_colab_call_tool(self, args: dict[str, Any]) -> dict[str, Any]:
        tool_name = str(args.get("name") or "").strip()
        if not tool_name:
            return {"isError": True, "content": [{"type": "text", "text": "缺少必填参数 name（上游 Colab 工具名）。"}]}
        if tool_name in BRIDGE_TOOL_NAMES:
            return {"isError": True, "content": [{"type": "text", "text": f"不能通过 colab_call_tool 递归调用桥接工具 {tool_name}。"}]}

        tool_args = args.get("arguments")
        if tool_args is None:
            tool_args = {}
        if not isinstance(tool_args, dict):
            return {"isError": True, "content": [{"type": "text", "text": "参数 arguments 必须是 JSON 对象。"}]}

        raw_timeout = args.get("timeout_sec", 300)
        try:
            timeout_sec = max(5.0, min(1800.0, float(raw_timeout)))
        except (TypeError, ValueError):
            timeout_sec = 300.0

        return self._forward_upstream_tool(tool_name, tool_args, timeout_sec=timeout_sec)

    def _forward_upstream_tool(self, tool_name: str, tool_args: dict[str, Any], timeout_sec: float = 300.0) -> dict[str, Any]:
        ok, err = self.ensure_started()
        if not ok:
            return {"isError": True, "content": [{"type": "text", "text": err}]}
        try:
            resp = self._rpc_upstream(
                "tools/call",
                {"name": tool_name, "arguments": tool_args},
                timeout_sec=timeout_sec,
            )
        except Exception as exc:
            return {"isError": True, "content": [{"type": "text", "text": f"调用上游工具 {tool_name} 失败: {exc}"}]}

        if "error" in resp:
            err_msg = resp["error"].get("message") if isinstance(resp["error"], dict) else str(resp["error"])
            return {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"调用上游工具 {tool_name} 失败：{err_msg}\n"
                            "提示：若尚未连接浏览器或标签页已断开，请先调用 colab_connect，再用 colab_list_tools 确认可用工具名。"
                        ),
                    }
                ],
            }
        result = resp.get("result")
        if isinstance(result, dict):
            return result
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        method = req.get("method")
        req_id = req.get("id")
        params = req.get("params") or {}

        if method == "notifications/initialized" or req_id is None:
            return None

        if method == "initialize":
            # Best-effort warm startup; never crash initialize if colab-mcp binary is not yet installed.
            self.ensure_started()
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": True}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": self._merged_tools_list()},
            }

        if method == "tools/call":
            name = str(params.get("name") or "")
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                args = {}

            if name == "colab_connect":
                res = self._handle_colab_connect(args)
            elif name == "colab_status":
                res = self._handle_colab_status()
            elif name == "colab_list_tools":
                res = self._handle_colab_list_tools()
            elif name == "colab_call_tool":
                res = self._handle_colab_call_tool(args)
            elif name:
                # Native pass-through for dynamic clients (Claude Code / Gemini CLI / Windsurf).
                t_sec = 75.0 if name == "open_colab_browser_connection" else 300.0
                res = self._forward_upstream_tool(name, args, timeout_sec=t_sec)
            else:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Missing tool name"}}
            return {"jsonrpc": "2.0", "id": req_id, "result": res}

        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> int:
    bridge = ColabMCPBridge()

    def _on_signal(_signum, _frame):
        bridge.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    try:
        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                bridge._emit_client({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}})
                continue
            resp = bridge.handle_request(req)
            if resp is not None:
                bridge._emit_client(resp)
    finally:
        bridge.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
