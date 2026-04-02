## AgentFlow — 智能代理工作流框架

AgentFlow 是一个轻量级、模块化的 Python 智能代理框架，采用“主代理（Planner）+ 调度引擎（Dispatch）+ 子代理（Worker）”的分层设计。主 Agent 负责规划与生成任务清单，调度引擎负责持久化与并发执行，子 Agent 在受控环境中运行工具并返回结果。

本仓库的核心实现文件：

- [main_agent.py](main_agent.py) — 主 Agent（规划、解析 THINK/JSON、提交 `todo`）。
- [dispatch_engine.py](dispatch_engine.py) — 调度引擎：持久化任务、调度并发执行、处理回调与重试。
- [taskManager.py](taskManager.py) — 任务持久化与依赖图生成（JSON 文件存储每个任务）。
- [background_tasks.py](background_tasks.py) — 后台任务执行器（subprocess 管理、回调与通知队列）。
- [model_strategies.py](model_strategies.py) — 各模型策略与通用流式能力实现。
- [model_scheduler.py](model_scheduler.py) — 策略调度封装（透传 stream 参数）。
- [tools.py](tools.py) — 项目工具封装（文件/子进程/子智能体 helper）。
- [context_manager.py](context_manager.py) — 上下文压缩与 token 预算管理。
- [skillLoader.py](skillLoader.py) — 动态技能加载器（skills/ 目录）。

目录（简要）
```
.
├─ main_agent.py
├─ dispatch_engine.py
├─ taskManager.py
├─ background_tasks.py
├─ model_scheduler.py
├─ model_strategies.py
├─ tools.py
├─ context_manager.py
├─ skillLoader.py
├─ skills/
└─ tasks/    # 运行时产生的 task_*.json 与日志
```

## 快速开始

1. 克隆仓库并进入目录

```bash
git clone <repo-url>
cd AgentFlow
```

2. 创建并激活虚拟环境

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate
```

3. 安装依赖

```bash
pip install -r requirements.txt
```

4. 配置（参考 `config.py` 与 `.env.example`）

复制并编辑 `.env`，填写 Anthropic API Key 或其它模型 key：

```env
ANTHROPIC_API_KEY=your_api_key
# 子智能体可选不同 key / base_url 在 config.py 中配置
```

5. 运行主 Agent

```bash
python main_agent.py
```

在交互提示中提交自然语言请求，主 Agent 会输出 THINK（/THINK）和结构化依赖，随后将 `todo` 计划提交给调度引擎执行。

## 主要工作流说明

- 主 Agent (`main_agent.py`)：仅负责“思考/规划/调用 `todo`”，鼓励模型在调用 `todo` 前输出 `[THINK]...[/THINK]` 并附带结构化 JSON 依赖（可选）。
- 调度引擎 (`dispatch_engine.py`)：读取并持久化任务（`tasks/task_<id>.json`），根据 `blockedBy` 启动子 Agent 或 shell 命令（`bg:` 前缀），并在后台通过回调更新状态与重试。
- 子 Agent / 后台任务：由 `background_tasks.py` 管理，支持回调通知、超时、输出截断与日志保存。

示例计划片段（由主 Agent 提交的 `todo` items）示例：

```json
{
  "items": [
    {"id":1, "text":"bg:py:open('out.txt','w',encoding='utf-8').write('hi')", "status":"pending", "blockedBy":[]},
    {"id":2, "text":"bg:py:print(open('out.txt',encoding='utf-8').read())", "status":"pending", "blockedBy":[1]}
  ]
}
```

## 流式输出（实时 token）

`model_strategies.py` 提供了基类的 `_stream_chat`，并在各策略中通过 `stream=True` 与 `stream_callback` 透传到 Anthropic 客户端。主 Agent 在交互时会把流式 token 实时打印到控制台，改善用户体验。

## 常见命令与调试

- 列出当前任务：查看 `tasks/` 目录或调用 `TaskManager.list_all()`。
- 清理旧任务：删除 `tasks/task_*.json` 与 `tasks/task_*_log.txt`。
- 查看后台任务状态：`background_tasks.BackgroundManager.check()`。

## 开发与扩展

- 添加技能：在 `skills/` 下创建新目录并添加 `SKILL.md`（参照现有技能目录结构）。
- 添加工具：编辑 `tools.py` 增加新的 helper 函数并在子 Agent 中使用。
- 调整子智能体策略：实现新的 `ModelStrategy` 子类并在 `model_scheduler.py` 中切换。

## 注意事项与安全

- 请勿将 `.env` 或敏感密钥提交到 Git。将 API key 存放在环境变量或受控配置中。
- `bg:` 前缀允许执行 shell 或短 Python 片段；请谨慎使用并优先在受控工作目录中运行。
- 子 Agent 的执行有超时与重试机制，但仍建议在生产时进一步约束可执行命令。

## 贡献

欢迎提交 Issue / PR。提 PR 前请保证：

1. 代码通过基本静态检查并保留项目风格
2. 提供可复现的测试或复现步骤

---

更多实现细节请查看核心文件：

- [main_agent.py](main_agent.py)
- [dispatch_engine.py](dispatch_engine.py)
- [taskManager.py](taskManager.py)
- [background_tasks.py](background_tasks.py)
- [model_strategies.py](model_strategies.py)
- [model_scheduler.py](model_scheduler.py)

**AgentFlow — 将规划与执行解耦，便于可控的自动化与协作式 AI 工作流**
