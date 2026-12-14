[简体中文](README.md) | **English**

# GeminiDock

[![macOS CI](https://github.com/hejingzhouai/geminidock/actions/workflows/ci.yml/badge.svg)](https://github.com/hejingzhouai/geminidock/actions/workflows/ci.yml)
[![Platform: macOS 15+ Apple Silicon](https://img.shields.io/badge/macOS-15%2B%20(Apple%20Silicon)-000000?logo=apple&logoColor=white)](docs/setup.md)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B%20(Zero%20Deps)-3776AB?logo=python&logoColor=white)](docs/setup.md)
[![Swift AX Helper](https://img.shields.io/badge/Swift-Native%20AX%20API-F05138?logo=swift&logoColor=white)](docs/reference.md)
[![MCP Ready](https://img.shields.io/badge/MCP-Stdio%20Server-10B981)](docs/agents.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Turn the native macOS **`/Applications/Gemini.app` (Task Mode)** into a zero-popup background CLI and MCP subagent — so **Antigravity**, **Codex (CLI & ChatGPT Desktop)**, **Claude Code**, **Cursor**, or **OpenClaw** can delegate coding, testing, docs, and repo research to Gemini App in the background, collect `result.md`, and follow up inside the same conversation without stealing focus or interrupting your desktop.

> [!IMPORTANT]
> **Platform Requirements**: Because Google's official `/Applications/Gemini.app` is an `arm64`-only macOS 15+ app, GeminiDock **only supports Apple Silicon Macs (M1–M4+) running macOS 15 (Sequoia)+**. Intel Macs and Windows are not supported (Windows users can look at Gemini Web-based workflows such as [GemLatch](https://github.com/DicSeek/gemlatch)).

---

## How It Works & Risk Notes

- **Not a reverse proxy / no traffic interception**: GeminiDock never intercepts traffic, extracts cookies/tokens, forwards API calls, or bypasses rate limits. It strictly uses macOS Accessibility APIs (`AXUIElement`) to submit prompts into pre-warmed background conversations in your locally signed-in `/Applications/Gemini.app` and polls `<project>/.gemini-task/<id>/result.md`.
- **Responsible usage**: Treat your subscription quota as a normal ceiling — do not rotate multiple accounts to evade limits or run abusive burst scripts. No automation tool can guarantee future vendor policy changes; use at your own discretion.
- **Model capability & recommended split**: Gemini.app Task Mode currently does **not** allow adjusting thinking effort. It works best for focused single-file or localized edits, unit tests, documentation, codebase exploration, and web lookup (`google:search` / `google:browse`). Keep large cross-file refactors, architecture design, high-effort debugging, and host network commands (`git push`, `npm install`) in your primary agent.
- **Multi-account safe**: Automatically reads `active_user_alias` from `~/Library/Application Support/com.google.GeminiMacOS/account_config` (or `GEMINI_APP_RUN_USER_ALIAS`) and strictly isolates connected folders per account.

---

## Quick Start (4 Steps)

```bash
# 1. Clone and install (Apple Silicon + macOS 15+, compiles native Swift AX helper locally)
git clone https://github.com/hejingzhouai/geminidock.git
cd geminidock
bash install.sh --add-path

# 2. Wire up Antigravity / Codex / Claude Code / Cursor automatically
bash scripts/setup-agent.sh --agent all

# 3. Grant Accessibility permission in System Settings -> Privacy & Security -> Accessibility
#    Add ~/.local/share/geminidock/gemini-ax-helper AND your host app(s):
#    Antigravity.app / ChatGPT.app (Codex) / Warp.app / Terminal.app / Cursor.app
#    (If a host app was updated, remove it with '-' and re-add with '+')

# 4. Add your parent folder (e.g. ~/projects) in Gemini App Settings -> Tasks -> Connected Folders,
#    then pre-warm 2 reusable slots and verify:
geminidock prepare-pool --dir ~/projects --count 2
bash scripts/doctor.sh
```

Restart your host app (`⌘Q` and reopen) to load the `gemini-app` MCP tools (`dispatch`, `followup`, `status`).

### Optional: Google Colab GPU Compute Extension (`colab-mcp`)

Offload heavy Python / GPU / TPU jobs (training, evaluation, data analysis, batch media processing) to interactive Google Colab notebooks via Google's official [googlecolab/colab-mcp](https://github.com/googlecolab/colab-mcp) + GeminiDock's universal stdio bridge (`colab_mcp_bridge.py`, which fixes GUI `PATH`/cold-start timeouts and strict clients that don't refresh `notifications/tools/list_changed`):

```bash
bash setup-colab.sh
```

See [docs/colab-mcp.md](docs/colab-mcp.md) for usage and ToS compliance notes (compute offload only — not for hosting public LLM reverse proxies).

---

## Documentation

- [README.md](README.md) — 简体中文完整指南（默认，含风控说明、分工表与完整 FAQ）
- [docs/setup.md](docs/setup.md) — macOS 安装、Gatekeeper、TCC 权限矩阵与卸载指南
- [docs/agents.md](docs/agents.md) — Antigravity、Codex、Claude Code、Cursor 接入指南
- [docs/network-mcp.md](docs/network-mcp.md) — 联网能力、`desktop-commander` 网关与 Gemini App v1.153+ 说明
- [docs/colab-mcp.md](docs/colab-mcp.md) — Google Colab GPU 算力扩展（`colab-mcp` + 通用桥接层）
- [docs/reference.md](docs/reference.md) — CLI 命令、退出码、MCP Schema 与零弹窗架构原理
- [examples/](examples/) — 任务书模板与各宿主配置示例

## License

Released under the [MIT License](LICENSE).
