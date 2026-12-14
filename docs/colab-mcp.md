# Google Colab GPU 算力扩展指南（`colab-mcp`）

[← 返回中文 README](../README.md) | [English README](../README.en.md)

本扩展基于 Google 官方开源的 **[googlecolab/colab-mcp](https://github.com/googlecolab/colab-mcp)**，配合 GeminiDock 零依赖桥接层 [colab_mcp_bridge.py](../colab_mcp_bridge.py) 与一键安装脚本 [setup-colab.sh](../setup-colab.sh)，让 **Antigravity**、**Codex（CLI 与 ChatGPT 桌面端）**、**Claude Code**、**Cursor** 等本地宿主 Agent 可以把重算力 Python / GPU / TPU 任务卸载到 Google Colab Notebook 运行。

---

## 1. 定位与合规红线

> [!IMPORTANT]
> **本扩展定位为「交互式 Colab GPU 算力节点」，不提供也不支持把 Colab 当作常驻公网 LLM API 反代。**

| 推荐场景（合规且高效） | 不建议 / 禁止场景（违反 Colab 条款） |
| :--- | :--- |
| 需要 NVIDIA GPU / TPU 的 PyTorch / JAX 训练、微调、推理评测 | 用 ngrok / cloudflared 把 Ollama / vLLM 暴露成对外常驻 API |
| 大体量 Python 数据分析、图表绘制、特征工程 | 编写绕过空闲断开的保活脚本（keep-alive / 模拟点击） |
| 批量 ASR 语音转写、OCR、音视频处理与模型 Benchmark | 挖矿或与交互式 Notebook 无关的常驻后台代理服务 |

此外，`setup-colab.sh` 不依赖 `/Applications/Gemini.app` 或 macOS 辅助功能权限，除 Apple Silicon Mac 外，在 **Intel Mac** 与 **Linux** 上同样可以单独运行。

---

## 2. 相比直连原始 `uvx colab-mcp`，桥接层解决了哪 3 个坑？

1. **解决 GUI 宿主 `PATH` 缺失与冷启动超时**：
   - 官方文档推荐配置 `"command": "uvx", "args": ["git+https://github.com/googlecolab/colab-mcp"]`；在 Antigravity / Codex / Cursor 等 GUI 应用中常因默认极简 `PATH` 找不到 `uvx`，或首次下载 Python 3.13 与 115 个依赖耗时近 30 秒直接触发启动超时，且每次重启都会联网解析 Git HEAD。
   - `setup-colab.sh` 在 `~/.local/share/geminidock/colab-mcp/.venv` 创建独立隔离的 Python 3.13 环境，离线秒级启动，并以绝对路径写入各宿主配置。
2. **解决严苛客户端不支持 `notifications/tools/list_changed` 导致“工具隐身”**：
   - 官方 `colab-mcp` 启动时只注册 1 个工具（`open_colab_browser_connection`），等浏览器连上后再通过 `notifications/tools/list_changed` 动态推送 `add_code_cell` / `run_code_cell` 等工具；对在启动时缓存工具列表的宿主，连接成功后依然看不到后续工具。
   - `colab_mcp_bridge.py` 一方面透传原生工具与 `list_changed` 通知（Claude Code / Gemini CLI / Windsurf 直接用原生工具），另一方面从启动起就静态暴露 4 个通用工具（`colab_connect` / `colab_status` / `colab_list_tools` / `colab_call_tool`），确保所有 MCP 宿主都能调通全部 Colab 工具。
3. **单次连接即返回完整 Schema + 长时 GPU Cell 超时控制**：
   - 调用 `colab_connect` 完成浏览器握手后，会立即返回已解锁工具及其完整 `inputSchema`，省去额外探索轮次；`colab_call_tool` 支持按需指定 `timeout_sec`（默认 `300` 秒，最高 `1800` 秒），避免跑 GPU 代码单元被提前掐断。

---

## 3. 一键安装与接入

### 前置依赖

只需安装 [`uv`](https://docs.astral.sh/uv/)（用于管理隔离的 Python 3.13 运行时，不影响系统 Python）：

```bash
brew install uv
# 或官方脚本：curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 安装并自动接入已检测到的宿主 Agent

```bash
bash setup-colab.sh
```

常用参数：

```bash
bash setup-colab.sh --dry-run                # 仅演练，不写入磁盘
bash setup-colab.sh --agent antigravity      # 仅接入 Antigravity
bash setup-colab.sh --agent codex            # 仅接入 Codex（CLI / ChatGPT 桌面端）
bash setup-colab.sh --agent claude           # 仅接入 Claude Code
bash setup-colab.sh --agent cursor           # 仅接入 Cursor
bash setup-colab.sh --agent none             # 仅安装本地运行时，不改宿主配置
bash setup-colab.sh --upgrade                # 升级上游 googlecolab/colab-mcp
bash setup-colab.sh --install-uv             # 若缺少 uv 则自动安装
bash setup-colab.sh --uninstall              # 彻底卸载本地环境及宿主配置
```

安装完成后：
1. 重启对应宿主应用（Antigravity / ChatGPT 桌面端 / Cursor）以加载 `colab-mcp`；
2. 可运行 `bash scripts/doctor.sh` 验证第 8 项 `colab-mcp` 运行时与 stdio 握手均显示 `[OK]`。

---

## 4. 日常使用示例

重启宿主后，直接在对话框里说即可（已自动安装 `colab-gpu` Skill）：

- *「帮我连接 Google Colab，先跑一个 `!nvidia-smi` 看一下当前显卡型号。」*
- *「连上 Colab，把 `experiments/eval.py` 的评测逻辑放到 Colab GPU 里跑一遍，把指标汇总回来。」*
- *「查看一下 Colab 当前连接状态和可用工具。」*

### 首次浏览器握手流程

1. Agent 调用 `colab_connect`（底层调用官方 `open_colab_browser_connection`）；
2. 系统默认浏览器会自动打开一个带本地回环 Token 的 `https://colab.research.google.com/...` 标签页；
3. 在浏览器中登录 Google 账号并点击页面上的「允许连接」提示（60 秒内完成）；
4. 若需要 GPU / TPU，在 Colab 网页右上角 **代码执行程序 → 更改运行时类型** 切换到目标硬件；
5. Agent 收到已解锁的工具列表后，即可通过 `colab_call_tool`（或原生工具）自动新建 Cell、写入代码、执行并读取输出。

---

## 5. 桥接层暴露的工具一览

| 工具名 | 参数 | 说明 |
| :--- | :--- | :--- |
| `colab_connect` | `timeout_sec`（可选，默认 `75`） | 打开 Colab 浏览器连接并等待授权，成功后直接返回所有已解锁工具及 Schema |
| `colab_status` | 无 | 查看上游 `colab-mcp` 子进程存活状态、是否已连接浏览器及已解锁工具名 |
| `colab_list_tools` | 无 | 实时拉取上游 `colab-mcp` 当前全部工具及其完整参数 Schema |
| `colab_call_tool` | `name`（必填）、`arguments`（对象）、`timeout_sec`（默认 `300`） | 调用任意已解锁的上游 Colab 工具（如 `add_code_cell`、`run_code_cell`、`get_cells`） |
| *原生透传工具* | 随上游会话动态变化 | 自动透传 `open_colab_browser_connection` 及连接后动态解锁的全部官方工具 |

---

## 6. 常见问题排查

- **连接超时（`connected: false`）**：确认浏览器已登录 Google 账号且在 Colab 标签页点击了允许连接，然后让 Agent 重新调用一次 `colab_connect`。
- **中途关掉了 Colab 标签页**：浏览器端 WebSocket 会断开，重新调用 `colab_connect` 即可恢复，无需重启宿主应用。
- **`!nvidia-smi` 报错找不到 GPU**：Colab 空白笔记本默认常为 CPU 运行时，在浏览器里切换运行时类型为 GPU（如 T4 / L4 / A100）后再运行即可。
- **Codex 中调用耗时较长的 Cell 被提前中断**：`setup-colab.sh` 默认已为 `[mcp_servers.colab-mcp]` 写入 `tool_timeout_sec = 300`，如跑更长训练任务可在 `~/.codex/config.toml` 中调大该值。
