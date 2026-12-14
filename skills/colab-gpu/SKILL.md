---
name: colab-gpu
description: 通过官方 googlecolab/colab-mcp 与 GeminiDock 桥接层，将 Python 数据分析、GPU/TPU 模型训练、微调、评测、批量 ASR/OCR 或音视频处理任务卸载到 Google Colab Notebook 中执行。
---

# 用 Google Colab 当 GPU 算力工作节点（`colab-mcp`）

当用户需要把重算力 Python 脚本、PyTorch/JAX 实验、数据分析、批量媒体处理或需要 NVIDIA GPU / TPU 的任务卸载到 Google Colab 运行时，使用已配置的 `colab-mcp` 工具。

## 适用范围与合规红线

- **适用**：
  - 需要云端 GPU/TPU 的 Python 脚本执行、训练、微调、推理评测与 Benchmark；
  - 大体量数据处理、批量 OCR / 语音转写 / 音视频转码；
  - 交互式 Notebook 编写、逐 Cell 调试与图表产出。
- **禁止（违反 Google Colab 服务条款，会导致封号）**：
  - 不要在 Colab 上搭建常驻对外暴露的 LLM API 反代（如用 ngrok / cloudflared 把 Ollama / vLLM 暴露给外部调用）；
  - 不要编写绕过空闲断开的保活脚本（keep-alive / 模拟点击）。

## 标准操作流程（兼容所有 MCP 宿主）

`colab-mcp` 通过 GeminiDock 桥接层同时暴露 4 个静态工具和原生动态工具。即使当前宿主客户端不支持 `notifications/tools/list_changed` 自动刷新工具列表，也始终可以通过静态工具稳定完成全流程：

1. **检查或建立 Colab 连接**：
   - 先调用 `colab_status` 看是否已连上浏览器中的 Colab 会话；
   - 若 `connected` 为 `false`，调用 `colab_connect`（会打开系统默认浏览器访问 Colab 授权页并等待最多 60 秒）。
   - 如果超时未连接，提示用户在刚打开的浏览器标签页登录 Google 账号并点击「允许连接」，确认后再重新调用 `colab_connect`。

2. **确认运行时与工具参数**：
   - `colab_connect` 成功后会直接返回已解锁的全部 Colab 工具及其 `inputSchema`（随时也可调用 `colab_list_tools` 重新获取）。
   - 如任务需要 GPU/TPU，提醒用户在 Colab 网页右上角「代码执行程序 → 更改运行时类型」切换到目标 GPU/TPU，或先跑一个检测 cell（`!nvidia-smi`）确认显卡就绪。

3. **写入并运行 Cell**：
   - 通过 `colab_call_tool(name=..., arguments=...)` 调用已解锁的 Notebook 工具（常见如 `add_code_cell`、`run_code_cell`、`get_cells`、`update_cell`、`delete_cell`、`add_text_cell`，具体以 `colab_list_tools` 返回为准）。
   - 耗时较长的训练或批处理 cell，调大 `colab_call_tool` 的 `timeout_sec`（默认 `300` 秒，最高 `1800` 秒）。
   - 执行完毕后读取输出并整理关键指标、报错堆栈或产物路径返回给用户。

## 常见排查

- **`colab_status` 报未找到 `colab-mcp`**：提示用户运行 `bash setup-colab.sh`。
- **浏览器关闭或切走后报错断开**：重新调用 `colab_connect` 重新建立本地 WebSocket 握手。
- **GPU 不可用**：检查 Colab 页面当前运行时类型是否为 GPU（默认新建空白笔记本常为 CPU）。
