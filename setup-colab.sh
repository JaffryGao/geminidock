#!/usr/bin/env bash
set -euo pipefail

AGENT="all"
DRY_RUN=0
UPGRADE=0
UNINSTALL=0
INSTALL_UV=0
INSTALL_DIR="${GEMINIDOCK_DIR:-${GEMINI_APP_KIT_DIR:-$HOME/.local/share/geminidock}}"
COLAB_REPO_URL="${GEMINIDOCK_COLAB_MCP_REPO:-git+https://github.com/googlecolab/colab-mcp}"

usage() {
  cat <<'EOF'
用法 / Usage: bash setup-colab.sh [OPTIONS]

安装并接入可选的 Google Colab GPU 算力扩展（基于官方 googlecolab/colab-mcp + GeminiDock 通用桥接层）。
用于把 Python 数据分析、模型训练/微调、批量 ASR/OCR、音视频处理等重算力任务合规卸载到 Colab GPU/TPU 执行。

选项 / Options:
  --agent <target>   接入的宿主 Agent（默认 all，自动检测本机已安装宿主）
                     可选：antigravity | codex | claude | cursor | all | none
  --prefix <dir>     指定 GeminiDock 安装目录（默认 ~/.local/share/geminidock）
  --upgrade          重新拉取并升级官方 googlecolab/colab-mcp
  --install-uv       若本机未安装 uv，自动执行官方脚本安装 uv
  --dry-run          仅演练并打印将执行的操作，不写入磁盘
  --uninstall        移除本地 Colab MCP 环境及各宿主中的 colab-mcp 配置与 Skill
  -h, --help         显示帮助
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --agent)
      if [[ $# -lt 2 ]]; then echo "错误：--agent 需要指定目标" >&2; exit 2; fi
      AGENT="$2"; shift 2 ;;
    --prefix)
      if [[ $# -lt 2 ]]; then echo "错误：--prefix 需要指定目录" >&2; exit 2; fi
      INSTALL_DIR="$2"; shift 2 ;;
    --upgrade) UPGRADE=1; shift ;;
    --install-uv) INSTALL_UV=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1（使用 --help 查看用法）" >&2; exit 2 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COLAB_DIR="$INSTALL_DIR/colab-mcp"
VENV_DIR="$COLAB_DIR/.venv"
COLAB_BIN="$VENV_DIR/bin/colab-mcp"
BRIDGE_SRC="$SCRIPT_DIR/colab_mcp_bridge.py"
BRIDGE_DST="$INSTALL_DIR/colab_mcp_bridge.py"
SKILL_SRC="$SCRIPT_DIR/skills/colab-gpu"
if [[ ! -d "$SKILL_SRC" && -d "$INSTALL_DIR/skills/colab-gpu" ]]; then
  SKILL_SRC="$INSTALL_DIR/skills/colab-gpu"
fi
if [[ ! -f "$BRIDGE_SRC" && -f "$BRIDGE_DST" ]]; then
  BRIDGE_SRC="$BRIDGE_DST"
fi

resolve_python3() {
  for p in "/opt/homebrew/bin/python3" "/usr/local/bin/python3" "$(command -v python3 2>/dev/null || true)" "/usr/bin/python3"; do
    if [[ -n "$p" && -x "$p" ]]; then
      echo "$p"
      return 0
    fi
  done
  echo "错误：未找到可用的 python3" >&2
  exit 1
}

resolve_uv() {
  for p in "$HOME/.local/bin/uv" "/opt/homebrew/bin/uv" "/usr/local/bin/uv" "$HOME/.cargo/bin/uv" "$(command -v uv 2>/dev/null || true)"; do
    if [[ -n "$p" && -x "$p" ]]; then
      echo "$p"
      return 0
    fi
  done
  return 1
}

PYTHON_BIN="$(resolve_python3)"
MCP_PATH_ENV="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

if [[ "$UNINSTALL" -eq 1 ]]; then
  echo "=== 卸载 GeminiDock Colab GPU 扩展 (colab-mcp) ==="
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] 将删除目录: $COLAB_DIR"
    echo "[dry-run] 将删除桥接脚本: $BRIDGE_DST"
    echo "[dry-run] 将清理 ~/.agents/skills/colab-gpu、~/.codex/skills/colab-gpu、~/.claude/skills/colab-gpu"
    echo "[dry-run] 将从 Antigravity / Codex / Claude Code / Cursor 移除 colab-mcp 配置"
    exit 0
  fi

  rm -rf "$COLAB_DIR"
  rm -f "$BRIDGE_DST"
  rm -rf "$HOME/.agents/skills/colab-gpu" "$HOME/.codex/skills/colab-gpu" "$HOME/.claude/skills/colab-gpu"

  for jf in "$HOME/.gemini/config/mcp_config.json" "$HOME/.cursor/mcp.json"; do
    if [[ -f "$jf" ]]; then
      "$PYTHON_BIN" - "$jf" <<'PY'
import json, shutil, sys
from pathlib import Path
p = Path(sys.argv[1])
try:
    d = json.loads(p.read_text(encoding="utf-8"))
except Exception:
    sys.exit(0)
if isinstance(d, dict) and isinstance(d.get("mcpServers"), dict) and "colab-mcp" in d["mcpServers"]:
    shutil.copy2(p, p.with_suffix(".json.bak"))
    del d["mcpServers"]["colab-mcp"]
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY
    fi
  done

  if [[ -f "$HOME/.codex/config.toml" ]]; then
    "$PYTHON_BIN" - "$HOME/.codex/config.toml" <<'PY'
import re, shutil, sys
from pathlib import Path
p = Path(sys.argv[1])
t = p.read_text(encoding="utf-8")
nt = re.sub(r"(?ms)\n?\[mcp_servers\.colab-mcp\]\s*\n.*?(?=^\[|\Z)", "", t)
if nt != t:
    shutil.copy2(p, p.with_suffix(".toml.bak"))
    p.write_text(nt.rstrip() + "\n", encoding="utf-8")
PY
  fi

  if command -v claude >/dev/null 2>&1; then
    claude mcp remove colab-mcp >/dev/null 2>&1 || true
  fi

  echo "✓ 已完成 Colab GPU 扩展 (colab-mcp) 卸载与清理"
  exit 0
fi

echo "=== GeminiDock Colab GPU 扩展安装 (googlecolab/colab-mcp) ==="
echo "安装目录: $COLAB_DIR"
echo "宿主 Python: $PYTHON_BIN"

UV_BIN=""
if UV_BIN="$(resolve_uv)"; then
  echo "✓ 检测到 uv: $UV_BIN ($("$UV_BIN" --version 2>/dev/null || echo 'unknown'))"
else
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] 未检测到 uv（正式安装需先装 uv，或传入 --install-uv）"
  elif [[ "$INSTALL_UV" -eq 1 ]]; then
    echo "未检测到 uv，正在通过官方脚本安装 uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    UV_BIN="$(resolve_uv || true)"
    if [[ -z "$UV_BIN" ]]; then
      echo "错误：安装 uv 后仍未找到可执行文件，请检查 PATH 后重试。" >&2
      exit 1
    fi
    echo "✓ uv 安装完成: $UV_BIN"
  else
    echo "错误：未检测到 uv（官方 googlecolab/colab-mcp 需要 uv 来管理 Python 3.13 运行时）。" >&2
    echo "请先安装 uv（任选一种），或加 --install-uv 重跑本脚本：" >&2
    echo "  brew install uv" >&2
    echo "  # 或官方脚本：" >&2
    echo "  curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
    exit 1
  fi
fi

if [[ ! -f "$BRIDGE_SRC" ]]; then
  echo "错误：未找到桥接脚本 $BRIDGE_SRC" >&2
  exit 1
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "[dry-run] 将在 $VENV_DIR 创建 Python 3.13 独立虚拟环境并安装: $COLAB_REPO_URL"
  echo "[dry-run] 将复制桥接脚本到: $BRIDGE_DST"
  echo "[dry-run] 将生成包装脚本: $COLAB_DIR/run-colab-mcp.sh"
  echo "[dry-run] 将实测 colab_mcp_bridge.py stdio MCP 握手"
else
  mkdir -p "$INSTALL_DIR" "$COLAB_DIR"
  if [[ "$BRIDGE_SRC" != "$BRIDGE_DST" ]]; then
    cp -f "$BRIDGE_SRC" "$BRIDGE_DST"
  fi
  chmod +x "$BRIDGE_DST"

  if [[ "$UPGRADE" -eq 1 || ! -x "$COLAB_BIN" ]]; then
    echo "正在创建隔离环境并安装官方 googlecolab/colab-mcp（首次需下载 Python 3.13 与依赖，约 20-40 秒）..."
    if [[ ! -x "$VENV_DIR/bin/python" ]]; then
      "$UV_BIN" venv --python 3.13 "$VENV_DIR"
    fi
    if [[ "$UPGRADE" -eq 1 ]]; then
      "$UV_BIN" pip install --python "$VENV_DIR/bin/python" --upgrade --reinstall-package colab-mcp "$COLAB_REPO_URL"
    else
      "$UV_BIN" pip install --python "$VENV_DIR/bin/python" "$COLAB_REPO_URL"
    fi
  else
    echo "✓ 已检测到本地 colab-mcp 运行时（跳过重装；如需升级请加 --upgrade）: $COLAB_BIN"
  fi

  if [[ ! -x "$COLAB_BIN" ]]; then
    echo "错误：安装完成后未找到 $COLAB_BIN" >&2
    exit 1
  fi

  cat > "$COLAB_DIR/run-colab-mcp.sh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PATH="${MCP_PATH_ENV}:\${PATH:-}"
export GEMINIDOCK_COLAB_MCP_BIN="${COLAB_BIN}"
exec "${PYTHON_BIN}" "${BRIDGE_DST}" "\$@"
EOF
  chmod +x "$COLAB_DIR/run-colab-mcp.sh"
  echo "✓ 本地 Colab MCP 运行时与桥接脚本就绪"

  echo "正在验证 colab-mcp 桥接层 stdio 握手..."
  VERIFY_OUT="$("$PYTHON_BIN" - "$PYTHON_BIN" "$BRIDGE_DST" "$COLAB_BIN" <<'PY'
import json, os, subprocess, sys

py_bin, bridge_path, colab_bin = sys.argv[1], sys.argv[2], sys.argv[3]
env = os.environ.copy()
env["GEMINIDOCK_COLAB_MCP_BIN"] = colab_bin
p = subprocess.Popen(
    [py_bin, bridge_path],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    env=env,
)
try:
    def rpc(obj):
        p.stdin.write(json.dumps(obj) + "\n")
        p.stdin.flush()
        return json.loads(p.stdout.readline())

    r1 = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "setup-colab", "version": "1.0"}}})
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    p.stdin.flush()
    r2 = rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    r3 = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "colab_status", "arguments": {}}})
    tools = [t["name"] for t in r2["result"]["tools"]]
    status = json.loads(r3["result"]["content"][0]["text"])
    if not status.get("upstream_running"):
        raise RuntimeError(f"upstream not running: {status.get('error')}")
    print(",".join(tools))
finally:
    p.terminate()
    try:
        p.wait(timeout=3)
    except Exception:
        p.kill()
PY
)"
  echo "✓ stdio MCP 握手通过，暴露工具: ${VERIFY_OUT}"
fi

install_shared_colab_skill() {
  local dest="$HOME/.agents/skills/colab-gpu"
  if [[ ! -d "$SKILL_SRC" ]]; then
    return
  fi
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] 将安装 Skill 到 ${dest}"
    return
  fi
  mkdir -p "$dest"
  cp -R "$SKILL_SRC/." "$dest/"
  echo "✓ 已安装通用 Skill: $dest/SKILL.md"
}

setup_antigravity() {
  echo ""
  echo "--- 配置 Antigravity (colab-mcp) ---"
  install_shared_colab_skill
  local cfg="$HOME/.gemini/config/mcp_config.json"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] 将合并写入 $cfg -> mcpServers.colab-mcp"
    return
  fi
  mkdir -p "$(dirname "$cfg")"
  "$PYTHON_BIN" - "$cfg" "$PYTHON_BIN" "$BRIDGE_DST" "$MCP_PATH_ENV" "$COLAB_BIN" <<'PY'
import json, shutil, sys
from pathlib import Path
cfg_path, py_bin, bridge_path, env_path, colab_bin = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
data = {}
if cfg_path.is_file():
    shutil.copy2(cfg_path, cfg_path.with_suffix(".json.bak"))
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        data = {}
servers = data.setdefault("mcpServers", {})
servers["colab-mcp"] = {
    "command": py_bin,
    "args": [bridge_path],
    "env": {
        "PATH": env_path,
        "GEMINIDOCK_COLAB_MCP_BIN": colab_bin,
    },
}
cfg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY
  echo "✓ 已写入 Antigravity MCP: ${cfg}（重启 Antigravity 生效）"
}

setup_codex() {
  echo ""
  echo "--- 配置 Codex (CLI / ChatGPT Desktop) (colab-mcp) ---"
  install_shared_colab_skill
  local cfg="$HOME/.codex/config.toml"
  local skill_link="$HOME/.codex/skills/colab-gpu"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] 将创建软链 $skill_link -> $HOME/.agents/skills/colab-gpu"
    echo "[dry-run] 将幂等写入 [mcp_servers.colab-mcp] 到 $cfg"
    return
  fi
  if [[ -d "$HOME/.agents/skills/colab-gpu" ]]; then
    mkdir -p "$HOME/.codex/skills"
    ln -sfn "$HOME/.agents/skills/colab-gpu" "$skill_link"
    echo "✓ 已创建 Codex Skill 软链: $skill_link"
  fi
  mkdir -p "$(dirname "$cfg")"
  "$PYTHON_BIN" - "$cfg" "$PYTHON_BIN" "$BRIDGE_DST" "$MCP_PATH_ENV" "$COLAB_BIN" <<'PY'
import re, shutil, sys
from pathlib import Path

cfg_path, py_bin, bridge_path, env_path, colab_bin = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
block = (
    "[mcp_servers.colab-mcp]\n"
    f'command = "{py_bin}"\n'
    f'args = ["{bridge_path}"]\n'
    "startup_timeout_sec = 30\n"
    "tool_timeout_sec = 300\n"
    f'env = {{ PATH = "{env_path}", GEMINIDOCK_COLAB_MCP_BIN = "{colab_bin}" }}\n'
)

if cfg_path.is_file():
    shutil.copy2(cfg_path, cfg_path.with_suffix(".toml.bak"))
    text = cfg_path.read_text(encoding="utf-8")
else:
    text = ""

pattern = re.compile(r"(?ms)^\[mcp_servers\.colab-mcp\]\s*\n.*?(?=^\[|\Z)")
if pattern.search(text):
    new_text = pattern.sub(block + "\n", text, count=1)
else:
    sep = "\n\n" if text and not text.endswith("\n\n") else ("\n" if text and not text.endswith("\n") else "")
    new_text = text + sep + block

cfg_path.write_text(new_text, encoding="utf-8")
PY
  echo "✓ 已写入 Codex MCP: ${cfg}（重启 Codex / ChatGPT 桌面端生效）"
}

setup_claude() {
  echo ""
  echo "--- 配置 Claude Code (colab-mcp) ---"
  local dest="$HOME/.claude/skills/colab-gpu"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] 将安装 Skill 到 $dest"
    echo "[dry-run] 将执行: claude mcp add -s user colab-mcp -- $COLAB_DIR/run-colab-mcp.sh"
    return
  fi
  if [[ -d "$SKILL_SRC" ]]; then
    mkdir -p "$dest"
    cp -R "$SKILL_SRC/." "$dest/"
    echo "✓ 已安装 Claude Code Skill: $dest/SKILL.md"
  fi
  if command -v claude >/dev/null 2>&1; then
    claude mcp remove colab-mcp >/dev/null 2>&1 || true
    claude mcp add -s user colab-mcp -- "$COLAB_DIR/run-colab-mcp.sh"
    echo "✓ 已通过 claude CLI 注册 user 级 MCP: colab-mcp"
  else
    echo "提示：未检测到 claude CLI，安装 Claude Code 后可运行："
    echo "  claude mcp add -s user colab-mcp -- $COLAB_DIR/run-colab-mcp.sh"
  fi
}

setup_cursor() {
  echo ""
  echo "--- 配置 Cursor (colab-mcp) ---"
  local cfg="$HOME/.cursor/mcp.json"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] 将合并写入 $cfg -> mcpServers.colab-mcp"
    return
  fi
  mkdir -p "$(dirname "$cfg")"
  "$PYTHON_BIN" - "$cfg" "$PYTHON_BIN" "$BRIDGE_DST" "$MCP_PATH_ENV" "$COLAB_BIN" <<'PY'
import json, shutil, sys
from pathlib import Path
cfg_path, py_bin, bridge_path, env_path, colab_bin = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
data = {}
if cfg_path.is_file():
    shutil.copy2(cfg_path, cfg_path.with_suffix(".json.bak"))
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        data = {}
servers = data.setdefault("mcpServers", {})
servers["colab-mcp"] = {
    "command": py_bin,
    "args": [bridge_path],
    "env": {
        "PATH": env_path,
        "GEMINIDOCK_COLAB_MCP_BIN": colab_bin,
    },
}
cfg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY
  echo "✓ 已写入 Cursor MCP: ${cfg}（重启 Cursor 生效）"
}

case "$AGENT" in
  antigravity) setup_antigravity ;;
  codex) setup_codex ;;
  claude) setup_claude ;;
  cursor) setup_cursor ;;
  none)
    echo ""
    echo "已按 --agent none 跳过宿主 MCP 写入，可直接调用: $COLAB_DIR/run-colab-mcp.sh"
    ;;
  all)
    FOUND=0
    if [[ -d "/Applications/Antigravity.app" || -d "$HOME/.gemini/config" ]]; then
      setup_antigravity; FOUND=1
    fi
    if [[ -d "$HOME/.codex" ]] || command -v codex >/dev/null 2>&1; then
      setup_codex; FOUND=1
    fi
    if [[ -d "$HOME/.claude" ]] || command -v claude >/dev/null 2>&1; then
      setup_claude; FOUND=1
    fi
    if [[ -d "/Applications/Cursor.app" || -d "$HOME/.cursor" ]]; then
      setup_cursor; FOUND=1
    fi
    if [[ "$FOUND" -eq 0 ]]; then
      echo ""
      echo "未自动检测到 Antigravity / Codex / Claude Code / Cursor。"
      echo "本地运行时已就绪，可手动将其接入任何 MCP 客户端："
      echo "  命令: $COLAB_DIR/run-colab-mcp.sh"
    fi
    ;;
  *)
    echo "错误：不支持的 --agent 值 '${AGENT}'（可选：antigravity | codex | claude | cursor | all | none）" >&2
    exit 2
    ;;
esac

echo ""
echo "=== Colab GPU 扩展配置完成 ==="
echo "下一步："
echo "1. 重启对应的宿主应用（Antigravity / ChatGPT 桌面端 / Cursor）以加载 colab-mcp。"
echo "2. 在对话中对 Agent 说：「连接 Google Colab，检查 GPU 型号并运行我的脚本」。"
echo "3. 首次连接时会自动打开 Colab 浏览器标签页，登录 Google 账号并点击允许即可。"
echo "4. 合规提醒：仅用于交互式 Notebook/GPU 算力计算，请勿在 Colab 搭建常驻公网 LLM 反代服务。"
