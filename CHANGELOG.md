# 变更日志 (Changelog)

本项目所有重要变更均记录于此。

## [1.2.0] - 2026-12-14

### 新增
- **Google Colab GPU 算力扩展（可选）**：基于 Google 官方 `googlecolab/colab-mcp` 新增一键安装脚本 `setup-colab.sh`、通用 stdio 桥接层 `colab_mcp_bridge.py`、`colab-gpu` Skill 与说明文档 `docs/colab-mcp.md`。
  - 使用 `uv` 在 `~/.local/share/geminidock/colab-mcp/.venv` 隔离安装 Python 3.13 运行时，避免 GUI 宿主找不到 `uvx` 与冷启动超时。
  - 透传官方原生工具及 `notifications/tools/list_changed`，同时静态暴露 `colab_connect`、`colab_status`、`colab_list_tools`、`colab_call_tool`，兼容不支持动态工具刷新的宿主（Antigravity / Codex / Cursor 等）。
  - `scripts/doctor.sh` 新增第 8 项可选 Colab GPU 扩展健康检查，`install.sh` / `uninstall.sh` 与 CI 同步集成并补充单元测试 `test_colab_mcp_bridge.py`。

## [1.1.2] - 2026-12-13

### 修复与改进
- **主动预防重启保护输入框草稿**：扩展 `composer-ready` 只读检测输入框未发送文本（不激活窗口、不碰剪贴板）；触发 20h 主动预防重启前若检测到草稿则直接跳过；慢速故障强制重启前将草稿自动落盘备份至 `/tmp/gemini-app-run-state/draft-backup-*.txt`（`0600` 权限）。
- **修复 `prepare-pool` 建槽后立即派活误判「进行中」与串话回退**：`prepare-pool-slot` 新增初始化完成后等待槽位真正进入空闲状态（最长 `25s`，可用 `GEMINI_APP_RUN_PREPARE_IDLE_WAIT_SEC` 调整），`cmd_prepare_pool` 同步兜底轮询；同时加固 `selectReusableMountedConversation`，切会话前严格等待目标侧栏项选中且未登记候选必须满足正文含完整挂载路径（与 `continue-conv` 防串话护栏一致）。
- **细化首次建槽文件夹菜单报错**：明确区分「目录已授权但菜单为空（Gemini.app 冷启动/窗口未唤醒）」「目录已授权但菜单不匹配」与「目录未授权」三种失败原因，减少误导。

## [1.1.1] - 2026-12-12

### 修复与改进
- **多账号已连接目录隔离**（PR #1）：无依赖解析 Gemini.app `account_config`（protobuf field 4 `active_user_alias`），按当前激活账号严格隔离读取 `<user_alias>_connected_folders_bookmarks`，支持 `GEMINI_APP_RUN_USER_ALIAS` / `GEMINI_APP_RUN_ACCOUNT_CONFIG` 环境变量覆盖，并在 `check`、`resolve-mount`、`doctor.sh` 中展示当前账号。
- **修正硬件与系统最低要求**：对齐官方 `/Applications/Gemini.app` 限制，明确仅支持 Apple Silicon (`arm64`) 与 macOS 15 (Sequoia)+；在 `install.sh` 与 `doctor.sh` 中加入架构与系统版本强校验。
- **补全核心文档与 FAQ**：在 `README.md` 与 `README.en.md` 新增工作原理与风控合规说明（明确非反代、不抓包）、模型思考强度限制与推荐分工表，并补齐合盖保活、多账号、默认模型切换、命令自动授权、并发与代理等高频 FAQ。
- **CI 稳定性与仓库卫生**：放宽 `test_conv_not_found_marks_app_state_lost_after_threshold` 的总超时窗口消除云端 Runner 抖动；将本地 `input/` 加入 `.gitignore`。

## [1.1.0] - 2026-12-12

### 新增
- **Agent 配置脚本**（`scripts/setup-agent.sh`）：自动配置 Antigravity、Codex（CLI & ChatGPT 桌面端）、Claude Code 与 Cursor，修改前自动备份 `.bak` 并锁定绝对路径 `python3` 与完整 `PATH`。
- **环境检查脚本**（`scripts/doctor.sh`）：检查 macOS 版本、CPU 架构、Python/`swiftc`、Gatekeeper 隔离属性、Gemini.app 状态、当前宿主应用 TCC 权限、已连目录、会话复用池、各宿主 MCP 实时握手以及可选 `desktop-commander` 网关。
- **一键干净卸载脚本**（`uninstall.sh`）：支持 `--dry-run` 与 `--all`。
- **GitHub Actions macOS CI**（`.github/workflows/ci.yml`）：自动校验 Swift 编译、Shell 语法与 Bash 3.2 UTF-8 安全、系统 Python 3.9 MCP 握手与全量单元测试。
- **完整中文优先文档体系**：默认中文 `README.md`、英文 `README.en.md`、四篇专题手册（`docs/setup.md`、`docs/agents.md`、`docs/network-mcp.md`、`docs/reference.md`）及 `examples/`。

### 修复
- **兼容 macOS 系统自带 Python 3.9**：为 `gemini-app-run`、`mcp_server.py`、`run_status.py` 补充 `from __future__ import annotations`，解决系统 `/usr/bin/python3`（3.9.6）报 `TypeError` 的问题。
- **修复 GUI 宿主极简 `PATH` 问题**：`mcp_server.py` 子进程自动补齐 `/opt/homebrew/bin`、`/usr/local/bin` 与 `~/.local/bin`。
- **跨架构（Apple Silicon / Intel）与 Gatekeeper 兼容**：`install.sh` 与 `gemini-app-run` 新增 `lipo -archs` 架构校验与临时文件原子重编，彻底规避下载包继承 `com.apple.quarantine` 弹窗。
- **修复 `ax_helper.swift` macOS 14+ 废弃警告**，实现 0 警告编译。
- **修复 macOS Bash 3.2 `set -u` 隐患**：修复 `install.sh` 中 `$CHECK_RC` 紧跟中文标点触发 `unbound variable` 的问题，并全量加固所有 Shell 脚本。
- **修复 `desktop-commander` 触发 `RegisterDevice code=13`**：在 `setup-mcp.sh` 内置 Schema 清洗包装器（17 核心工具、~9.6KB）并生成 `dc-bridge.sh`。

## [1.0.0] - 2026-12-11

### 新增
- 初始版本：零弹窗复用会话池派发引擎（`gemini-app-run`）、原生 Swift 辅助功能助手（`ax_helper.swift`）、stdio MCP 服务（`mcp_server.py`）、安装脚本（`install.sh`）与 `desktop-commander` 网关脚本（`setup-mcp.sh`）。
