# AgentFlow 详细设计与使用文档

此文档对项目 AgentFlow 做非常详细的拆解与说明，帮助开发者、维护者与集成方快速理解系统架构、关键模块、数据流、并发与错误处理策略、扩展点与调试方法。

> 版本说明：基于仓库当前代码结构（主 Agent: `main_agent.py`、调度引擎: `dispatch_engine.py`、任务持久化: `taskManager.py`、后台执行: `background_tasks.py`、模型策略: `model_strategies.py` / `model_scheduler.py`、工具集: `tools.py`、技能目录: `skills/`）。

---

## 目录

- 概要
- 设计目标与约束
- 高层架构（组件与责任）
- 关键模块逐文件深度拆解
  - `main_agent.py`
  - `dispatch_engine.py`
  - `taskManager.py`
  - `background_tasks.py`
  - `model_strategies.py`
  - `model_scheduler.py`
  - `tools.py`
  - `context_manager.py`
  - `skillLoader.py` 与 `skills/`
- 任务生命周期与数据模型
- 并发、重试与错误处理策略
- 流式输出支持
- 扩展点与接入指南
- 部署、运行与日常运维
- 调试与常见问题定位流程
- 示例：端到端计划（`todo`）与执行示例
- 附录：术语与文件索引

---

## 概要

AgentFlow 是一个将“规划（思考）”与“执行（运行）”解耦的智能代理框架。典型使用场景是：用户发出自然语言请求，主 Agent 负责将请求分解为若干原子任务（以 `todo` 工具形式返回），调度引擎将这些任务持久化并并发执行子代理或 shell 命令，最后将汇总结果返回给主 Agent / 用户。

主要特点：
- 明确职责边界：主 Agent 只做“脑力”工作（规划、推理、生成任务），实际执行交给 `DispatchEngine` 与 `BackgroundManager`。
- 文件级持久化：每个任务写入 `tasks/task_<id>.json`，并保存日志 `task_<id>_log.txt`，提高可靠性与可观测性。
- 并发控制：并发任务上限可配置（信号量控制），支持重试与超时处理。
- 可扩展的模型策略：多个 `ModelStrategy` 支持流式输出与非流式调用。
- 技能插件化：`skills/` 下的模块可被子代理按需加载。

---

## 设计目标与约束

- 可观察性：任务、状态、输出、日志均持久化到磁盘，便于回溯与审计。
- 可恢复性：若调度或子代理崩溃，运行时信息较少，仍可由持久化文件重构任务清单并继续执行（依赖 `task_*.json`）。
- 最小权限执行：命令与文件访问限制在工作目录（WORKDIR）之内，避免越界操作。
- 易扩展：添加新工具或新策略应尽量少改动核心代码。

---

## 高层架构（组件与责任）

- 主 Agent（MainAgent）
  - 文件：[main_agent.py](main_agent.py)
  - 责任：与 LLM 交互；要求输出 THINK 块与可选结构化依赖 JSON；调用 `todo` 工具将计划发送给 `DispatchEngine`；显示流式模型输出。

- 调度引擎（DispatchEngine）
  - 文件：[dispatch_engine.py](dispatch_engine.py)
  - 责任：接收计划并持久化（调用 `TaskManager.update`）；扫描可执行任务并根据并发许可启动子任务；通过 `BackgroundManager` 启动后台进程并处理回调、更新任务状态、实施重试逻辑。

- 任务管理（TaskManager）
  - 文件：[taskManager.py](taskManager.py)
  - 责任：把每个任务写为 `task_<id>.json`，提供 `list_all()`、`dependency_graph_dot()`、`dependency_ascii()`、`get_task()`、`increment_attempts()` 等方法；负责保存任务日志 `task_<id>_log.txt`。

- 后台执行（BackgroundManager / background_tasks.py）
  - 文件：[background_tasks.py](background_tasks.py)
  - 责任：封装子进程启动、超时、输出截断与自动回调通知；提供 `run()`、`cancel()`、`check()`、`drain_notifications()` 等接口。

- 模型策略与流式（model_strategies.py / model_scheduler.py）
  - `ModelStrategy`：封装不同模型的 client 配置与 `chat()` 接口；实现 `_stream_chat()` 用于基于 Anthropic 客户端的流式 token 回调。
  - `ModelScheduler`：策略的运行时封装，透传 `stream` 与 `stream_callback` 参数给策略。

- 工具层（tools.py）
  - 文件：[tools.py](tools.py)
  - 责任：提供子智能体运行辅助、文件/进程/权限相关的 helper，供 `ModelScheduler` 或子进程使用。

- 技能系统
  - 目录：`skills/`
  - 说明：按目录分组的独立技能包，每个技能包含 `SKILL.md` 与参考脚本，主 Agent / 子 Agent 可以按需加载。

---

### 架构图（Mermaid）

下面的 Mermaid 图表展示了主 Agent、调度引擎、后台执行器与任务持久化之间的交互流程：

```mermaid
flowchart LR
  U[用户] -->|请求| MA[MainAgent]
  MA -->|生成 plan (todo)| DE[DispatchEngine]
  DE --> TM[TaskManager]
  DE --> BM[BackgroundManager]
  BM -->|子进程| Worker[Subagent / Shell]
  Worker -->|回调(result)| DE
  DE --> TM
  MA -->|流式模型输出| Model[ModelScheduler / Strategy]
  Model -->|stream| MA
  subgraph Storage
    TM
    TasksDir[(tasks/ task_*.json, logs)]
  end
  DE --> Storage
```

该图有助于快速理解消息与控制流：主 Agent 不直接执行任务，而是把计划交给 `DispatchEngine`；调度引擎负责启动后台执行并把结果写回到任务存储。

---

## 关键模块：逐文件责任与实现细节（更细）

下面列出每个核心文件的更细粒度职责、主要函数、交互示例与常见变更点，便于维护与二次开发。

### `main_agent.py`
- 主要职责：
  - 构造 SYSTEM 提示，驱动 LLM 输出 THINK 与可选的结构化依赖 JSON。
  - 接收模型响应（支持流式显示），解析 `tool_use`（尤其是 `todo`）并把计划交给 `DispatchEngine`。
  - 提供依赖回退推断 `_infer_and_apply_dependencies()`，以处理非结构化输出。
- 主要函数：
  - `agent_loop(messages)`：主流程；包含流式回调 `on_token`。
  - `_apply_structured_dependencies(plan, json_deps)`：把 JSON 依赖映射到 plan。
  - `_infer_and_apply_dependencies(plan, think_text)`：启发式依赖推断（文件名、测试任务等）。
- 注意点与扩展：
  - 若需严格保证依赖正确，可把 `todo` 的 JSON 模式改为必需且在模型未遵守时返回错误提示。
  - 流式输出回调应足够轻量（只做打印或小范围缓冲），避免阻塞模型的流。

### `dispatch_engine.py`
- 主要职责：
  - 持久化 `plan`（`TaskManager.update()`），并根据 `blockedBy` 启动就绪任务。
  - 控制并发（Semaphore）、维护 `_running_tasks`，通过 `BackgroundManager.run()` 启动后台任务并注册回调。
  - 在回调 `_on_bg_done()` 中实现日志保存、状态更新、重试/失败判断与触发后续任务。
- 主要函数：
  - `dispatch_plan(items)`、`_maybe_launch_ready_tasks()`、`_launch_subagent(item)`、`_on_bg_done(...)`、`wait_for_completion_stream(...)`。
- 常见改动点：
  - 将 `bg:py` 的短脚本改写成写临时文件并执行以避免引号换行问题。
  - 将调度器改为支持队列（优先级/速率限制）或持久化待办队列以支持重启恢复。

### `taskManager.py`
- 主要职责：任务的磁盘持久化与查询接口。
- 主要函数：`update(items)`, `_load_all()`, `_save(task)`, `list_all()`, `dependency_graph_dot()`, `dependency_ascii()`, `get_task()`, `increment_attempts()`。
- 实践建议：
  - 若需要原子更新，可在写入时先写入临时文件再原子重命名（`os.replace()`）。
  - 定期压缩或归档旧日志，例如 `tasks/archive/`。

### `background_tasks.py`（BackgroundManager）
- 主要职责：管理子进程生命周期、超时、输出截断及回调机制。
- 主要函数：`run(command, timeout, workdir, callback)`, `_execute()`, `_finalize_task()`。
- 实践建议：
  - 对可能产生大量输出的子进程，使用流式写入日志文件而非完整读取到内存。
  - 若需在容器或远程执行环境运行，替换 `_execute` 的实现为调用容器 API（Docker/Kubernetes）。

### `model_strategies.py` / `model_scheduler.py`
- 主要职责：抽象模型调用与流式消费逻辑。
- 主要函数：`ModelStrategy.chat(...)`, `ModelStrategy._stream_chat(...)`, `ModelScheduler.chat(...)`。
- 测试要点：
  - 提供 MockStrategy 在 CI 中替代真实 API，确保流式逻辑正确触发回调。

### `tools.py`
- 主要职责：为子智能体提供安全的文件与命令操作接口，以及 `Tools.run_subagent()` 的入口。
- 实践建议：
  - 将危险命令检查集中到工具层，所有执行入口必须调用工具层验证。

---

## 任务生命周期（精细步骤、示例与时序）

下面为更精细的时序说明，包含示例 Payload、磁盘状态变化和回调时序：

1. 主 Agent 生成 plan（`items`）并调用 `DispatchEngine.dispatch_plan(items)`。
   - 在磁盘上新增 `tasks/task_<id>.json`（status 初值 `pending`）。
2. `DispatchEngine` 调用 `_maybe_launch_ready_tasks()`：
   - 扫描 `tasks/`，挑选 `status==pending` 且 `blockedBy==[]` 的任务。
   - 若并发许可可得，调用 `_launch_subagent()`。
3. `_launch_subagent()`：
   - 根据 `text` 决定执行模式：`bg:` -> 直接 shell/python 命令；否则构造子智能体命令（`Tools.run_subagent`）。
   - 调用 `BackgroundManager.run(cmd, timeout, callback)` 并将任务 `status` 写为 `in_progress`，把 `tid` 加入 `_running_tasks`。
4. `BackgroundManager` 在守护线程执行子进程，完成后执行回调并把精简通知放入通知队列（兼容旧逻辑）。
5. `DispatchEngine._on_bg_done()`：
   - 保存完整日志 `task_<id>_log.txt`，更新 `task_<id>.json`（`result`、`status`）。
   - 若失败且 `attempts < max_attempts`，将 status 置回 `pending`（等待重试）；否则置 `failed`。
   - 触发 `_maybe_launch_ready_tasks()` 以启动后续可运行任务。

状态迁移图（简化）:

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> in_progress: start
  in_progress --> completed: success
  in_progress --> pending: retry (attempts < max)
  in_progress --> failed: attempts >= max
```

---

## 并发、重试与错误处理（详细策略）

- 并发控制：
  - `DispatchEngine._concurrency_sem`（Semaphore）控制同时启动的子进程数。
  - 获取许可在 `_maybe_launch_ready_tasks()`，释放许可在回调（成功/失败/异常路径）中统一释放，避免泄露。
- 重试策略：
  - 每次启动前 `TaskManager.increment_attempts()` 增加 `attempts`。
  - 回调中若 `status` 为 `TIMEOUT/ERROR/CANCELED` 且 `attempts < max_attempts`，则把任务标记为 `pending`；否则 `failed`。
- 错误隔离：
  - 子进程异常不会抛到主线程，所有异常和 stderr 被捕获并写入 `task_<id>_log.txt`。
  - `_load_all()` 忽略无法解析/半写入的 JSON 文件，避免单个文件导致系统不可用。

性能优化建议：
  - 使用就绪队列（priority queue）替代全表扫描以提高 `_maybe_launch_ready_tasks()` 的效率。
  - 对大量任务场景，考虑把任务队列存入轻量级数据库（SQLite/Redis），以便查询与并发调度更高效。

---

## 调试与运维检查表（实用步骤）

1. 环境与依赖
   - 确认 Python 虚拟环境已激活且 `pip install -r requirements.txt` 完成。
   - 检查 `config.py` / `.env` 中的模型 key 是否配置正确。

2. 运行时检查
   - `tasks/` 目录下是否有 `task_*.json` 文件；查看 `status` 字段。
   - `tasks/task_<id>_log.txt` 包含子进程完整输出。
   - `background_tasks.BackgroundManager.check()` 输出当前后台任务状态。

3. 常见故障定位
   - 任务长时间 Pending：查看 `blockedBy` 是否为非空；检查是否有环形依赖。
   - 子进程无输出或乱码：查看 `task_<id>_log.txt`，注意编码并用 `errors='replace'` 查看。
   - 模型输出解析失败：在 `main_agent` 增加打印 raw `response.content` 的日志以便回放。

4. 复现与回放
   - 保留 `tasks/` 快照后，可手工触发 `DispatchEngine._maybe_launch_ready_tasks()` 进行重放调试。

---

## 扩展范例（快速示例）

- 将 `bg:py` 多行脚本改为临时文件执行：

```python
from tempfile import NamedTemporaryFile
from pathlib import Path
code = """
print('multi line')
print('hello')
"""
with NamedTemporaryFile('w', suffix='.py', delete=False, encoding='utf-8') as f:
    f.write(code)
    tmp = Path(f.name)
cmd = [sys.executable, str(tmp)]
```

- 使用 Mock 策略进行 CI 测试：实现 `MockStrategy(ModelStrategy)` 返回静态回复或模拟流式调用（通过调用 `stream_callback(chunk)`）。

---

## 下一步（建议优先级）

1. 将 `bg:py` 写入临时文件再执行（高）。
2. 提供一个轻量 API（HTTP）用于运维查询 `DispatchEngine` 状态（中）。
3. 为 `ModelStrategy` 添加 Mock 实现以便 CI 验证（中）。

---

## 附录：命令与快速脚本

启动（Windows）:

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python main_agent.py
```

清理任务目录示例:

```bash
rm tasks/task_*.json tasks/task_*_log.txt
```

---

**文档已扩展：包含架构图、逐文件详解、生命周期、并发重试策略与运维检查表。**


## 关键模块逐文件深度拆解

下面对每个核心文件逐一说明实现要点、关键函数与注意事项。

### `main_agent.py`

核心职责：
- 构造系统提示（SYSTEM），强制模型在调用 `todo` 之前输出 `[THINK]...[/THINK]` 描述和（可选）结构化 `dependencies` JSON。
- 调用模型（通过 `ModelScheduler`），支持流式 token 打印（回调 `stream_callback`）。
- 解析模型输出：从 `response.content` 中提取 `tool_use` 块（`todo`），读取 `items`，尝试先解析结构化 JSON 依赖并应用到计划；若无结构化 JSON，则回退使用启发式 `_infer_and_apply_dependencies()`。
- 将 plan 提交给 `DispatchEngine.dispatch_plan()`，然后通过 `wait_for_completion_stream()` 实时打印执行进度并最终汇总结果。

注意点/弱点：
- 主 Agent 不执行任何文件 I/O 或命令（职责分离），但会读取模型输出并写入对话历史（`messages`）。
- 依赖推断策略 `_infer_and_apply_dependencies()` 是启发式的，复杂场景下可能识别错误，需要人工复核或更严格的 JSON 规则。

关键函数：
- `agent_loop(messages)`：主循环；处理流式输出、解析 `todo`，提交计划。
- `_apply_structured_dependencies(plan, json_deps)`：将模型返回的结构化依赖应用到 `plan`。
- `_infer_and_apply_dependencies(plan, think_text)`：启发式依赖推断（基于文件名、测试任务命名等）。

---

### `dispatch_engine.py`

核心职责：
- 接收计划并持久化到 `tasks/`（通过 `TaskManager.update()`）。
- 扫描 `tasks/` 中的任务，挑选 `pending` 且 `blockedBy` 为空的任务，遵循并发许可（信号量）启动。
- 启动逻辑通过 `BackgroundManager.run(cmd, callback=...)` 启动后台任务，并在回调中执行 `self._on_bg_done()`：保存日志、设置状态、判断重试或失败并触发后续可执行任务。

实现要点：
- 并发控制使用 `threading.Semaphore(self.max_concurrent)`，在获取许可后启动任务，回调中释放许可。
- 维护 `_running_tasks` 集合以避免重复启动同一任务（任务可能在文件系统中仍为 `pending`，但实际已被启动）。
- 支持两类命令：以 `bg:` 前缀的直接后台命令（可以是 shell 或短 Python 片段），以及“子智能体”模式（构建一个 `python -c '...'` 命令，调用 `Tools.run_subagent(...)`）。

重试与失败策略：
- 每个任务有 `attempts` 与 `max_attempts` 字段。
- 在回调中根据 `status` 判断：`COMPLETED` -> `completed`；`TIMEOUT/ERROR/CANCELED` -> 如果 `attempts < max_attempts` 则 `pending`（重试），否则 `failed`。

注意点：
- `bg:py` 使用 `python -c` 执行短片段脚本；若脚本多行或复杂，建议先写到临时文件再以 `python file.py` 执行以避免引号/换行问题。
- `BackgroundManager.run()` 返回的是一个后台任务 id 字符串（task_id），`DispatchEngine` 当前将其作为回调上下文使用；回调中负责移除 `_running_tasks` 并释放信号量。

关键函数：
- `dispatch_plan(items)` — 持久化计划并触发 `_maybe_launch_ready_tasks()`。
- `_maybe_launch_ready_tasks()` — 扫描、获取信号量、调用 `_launch_subagent()`。
- `_launch_subagent(item)` — 构造命令（bg: 或 子智能体），启动 `BackgroundManager`，注册回调并将 tid 加入 `_running_tasks`。
- `_on_bg_done(tid, status, result, bgid)` — 统一处理回调中的状态更新、日志写入、重试逻辑，并触发后续任务。

---

### `taskManager.py`

职责与实现：
- 每个任务以 `task_<id>.json` 存储，结构包含常用字段：`id, subject, text, status, blockedBy, result, attempts, max_attempts` 等。
- 读取文件使用 `read_text(encoding='utf-8', errors='replace')` 来避免编码错误造成的中断。
- `_load_all()` 跳过空文件或无法解析的部分文件，避免磁盘写入竞争导致的全局失败。
- `update(items)`：接收主 Agent 的全部计划并全量写入（新增/更新/删除不在列表中的任务），保证 `task_*.json` 与 `items` 同步。
- 提供 `dependency_graph_dot()` 和 `dependency_ascii()` 以便生成可视化/文本化的依赖视图（DOT + ASCII）。

设计注意：
- `update()` 的实现以“覆盖式”保存为主：主 Agent 应提供完整计划以避免半更新状态。
- 日志保存通过 `save_log(task_id, text)` 将完整输出写入 `task_<id>_log.txt`。

---

### `background_tasks.py`（BackgroundManager）

职责与实现：
- `run(command, timeout, workdir, callback)`：生成一个短 task_id 并在守护线程中执行 `subprocess.Popen`。执行完成后调用 `_finalize_task()` 更新任务信息并触发回调（若提供）。
- `_finalize_task()`：在更新内部 `_tasks` 字典后先触发回调（推模式），同时把一条精简通知写入 `_notifications` 队列以兼容旧的轮询逻辑。
- 支持 `cancel(task_id)` 和 `check()` 等查询与管理方法。

实现亮点：
- 回调由框架内捕获并执行异常保护，避免回调异常导致进程管理失效。
- `TaskInfo` 记录 `process`、`start_time`、`end_time`、`result` 等，便于监控与清理。

---

### `model_strategies.py` 与 `model_scheduler.py`

职责：
- `ModelStrategy` 抽象不同提供商/实例的模型调用（DeepSeek、Kimi、MiniMax、GLM、StepStar）。
- 在基类实现 `_stream_chat()`，基于 Anthropic 的 streaming 接口实现 token 增量回调（`stream_callback(chunk)`），并在工具调用块开始时回调友好提示 `[🔧 使用工具: name]`。
- 每个具体策略在 `chat(..., stream=False/True, stream_callback=...)` 中根据 `stream` 选择调用 `_stream_chat()` 或 `client.messages.create()`。
- `ModelScheduler.chat(...)` 透传 `stream` 与 `stream_callback` 给当前策略。

注意：若要在无网络或本地测试流式逻辑，可创建策略 mock 或使用本地 stub 服务。

---

### `tools.py`

职责：
- 封装常用工具函数：文件读写、子智能体运行入口 `Tools.run_subagent()`（构造子进程的命令、环境、模型策略继承等）、安全检查、路径解析等。
- `tools.py` 也是子 Agent 在 `python -c` 子进程中常会 import 的模块，因此要确保其中的 API 兼容被子进程直接调用的场景（简单、纯函数化、少外部副作用）。

---

### `context_manager.py`

职责：
- 管理消息历史、估算 token、实现 `micro_compact()` / `auto_compact()` 等压缩策略以控制 prompt 长度，防止超出 token 上限。

实现要点：
- 应提供可配置的阈值 `THRESHOLD` 与压缩策略，使主 Agent 在与模型互动前压缩历史记录。

---

### `skillLoader.py` 与 `skills/`

职责：
- `SkillLoader` 负责扫描 `skills/` 目录、解析 `SKILL.md` 并将技能以可加载模块或配置注入到子 Agent 的执行环境中。
- 每个技能应包含易于解析的元数据（YAML 前端）与可执行脚本或示例。

扩展注意：
- 技能应尽量避免修改全局状态；以函数或类导出功能供子 Agent 在隔离环境中调用。

---

## 任务生命周期（详细）

1. 主 Agent 生成 `plan`（一个 `items` 数组）并调用 `DispatchEngine.dispatch_plan(items)`。
2. `DispatchEngine.dispatch_plan()` 调用 `TaskManager.update(items)`，将每项保存为 `tasks/task_<id>.json`。
3. `DispatchEngine._maybe_launch_ready_tasks()` 扫描 `task_*.json`，挑选 `status` 为 `pending` 且 `blockedBy` 列表为空的任务，尝试获取并发许可（信号量）。
4. 获取许可后，调用 `_launch_subagent(item)`：
   - 若 `text` 以 `bg:` 前缀，则直接构造 shell/python 命令并调用 `BackgroundManager.run(cmd, callback=...)`。
   - 否则构造一个子智能体执行命令（例如 `python -c 'Tools.run_subagent(...)'`）并通过 `BackgroundManager.run()` 启动。
   - 在启动成功后，将任务 `id` 加入 `_running_tasks` 并将任务标记为 `in_progress`（写回 `task_<id>.json`）。
5. `BackgroundManager` 在线程中执行子进程，完成后通过回调将 `status`、`result` 返回给 `DispatchEngine._on_bg_done()`，并把完整输出写入 `task_<id>_log.txt`。
6. `_on_bg_done()` 根据 `status` 和 `attempts/max_attempts` 决定：将任务标记为 `completed` / `pending`（重试） / `failed`，并触发 `_maybe_launch_ready_tasks()` 以继续调度后续可运行任务。
7. `DispatchEngine.wait_for_completion_stream()` 提供流式的任务清单快照，主 Agent 在等待时可逐步打印更新。

---

## 数据模型与磁盘布局

- 任务文件：`tasks/task_<id>.json`
  - 示例字段：
    ```json
    {
      "id": 1,
      "subject": "create demo file",
      "text": "bg:py:open('demo_out.txt','w',encoding='utf-8').write('hello')",
      "status": "completed",
      "blockedBy": [],
      "result": "hello",
      "attempts": 1,
      "max_attempts": 3
    }
    ```
- 日志文件：`tasks/task_<id>_log.txt`，包含任务完整输出（用于审计与调试）。
- 依赖图：`tasks/dependency_graph.dot`（DOT 格式）与 `TaskManager.dependency_ascii()` 的文本视图。

---

## 并发、重试与错误处理策略

- 并发：使用信号量限制最大并发子进程（`DispatchEngine.max_concurrent`），防止系统过载。
- 重试：每个任务包含 `attempts` 与 `max_attempts`，失败/超时时 `attempts` 增加，低于 `max_attempts` 则回到 `pending` 重试。
- 超时：`BackgroundManager.run()` 支持 `timeout` 参数，超时触发 `TIMEOUT` 状态。
- 错误隔离：子进程执行异常不会影响主进程；所有 I/O 操作在 `try/except` 中保护并写入日志。
- 编码容错：文件读取使用 `encoding='utf-8', errors='replace'`，避免部分写入或编码异常中断流程。

---

## 流式输出支持

- `ModelStrategy._stream_chat()` 封装了基于 Anthropic 客户端的流式结果消费：实时把 `text_delta` 发送给 `stream_callback`，并在 `content_block_start` 检测到 `tool_use` 时回调友好提示。
- 主 Agent 在调用 `ModelScheduler.chat(..., stream=True, stream_callback=on_token)` 时会实时打印模型的生成，提升交互体验。

注意：若在无网络或没有 API key 的环境下测试，可用 stub 策略替换真实策略以验证流式处理逻辑。

---

## 扩展点与接入指南

- 新的模型策略：实现新的 `ModelStrategy` 子类，按 `chat(system, messages, tools, max_tokens, stream, stream_callback)` 签名实现；注册到 `ModelScheduler.set_strategy()`。
- 新工具：在 `tools.py` 中添加 helper 并在技能或子 Agent 中导入使用。
- 新技能：在 `skills/` 下新建目录并以 `SKILL.md` 描述元数据与使用示例；在 `SkillLoader` 中注册加载逻辑。
- 替换子智能体实现：将 `DispatchEngine._launch_subagent()` 中的子智能体命令改为调用你自己的运行时或容器化执行器（例如 Docker / Kubernetes Job）。

---

## 部署、运行与日常运维

- 运行环境：建议使用受控主机或容器，确保 Python 虚拟环境、API Key 与磁盘空间充足。
- 日志与监控：
  - `tasks/` 目录为主观测点，包含任务 JSON 与日志。
  - 可定期清理超过保留期的 `task_*` 文件（`BackgroundManager.clear_completed()` 可辅助）。
- 热重载/升级：更新代码后重启主 Agent 与调度引擎进程；任务持久化文件将继续被识别并执行。

---

## 调试与常见问题定位流程

1. 任务未执行：检查 `tasks/task_<id>.json` 的 `status` 字段；若为 `pending`，检查 `blockedBy` 是否为空；检查 `DispatchEngine._running_tasks` 与 `BackgroundManager.check()` 输出。
2. 子进程没有生成文件/输出：从 `tasks/task_<id>_log.txt` 读取完整输出，检查是否有 `TimeoutExpired` / 权限错误 / 命令不存在等错误。
3. 模型未生成结构化依赖：引导模型输出 JSON（SYSTEM prompt 已包含示例），或在 `main_agent` 中通过人工交互修正 `blockedBy`。
4. Unicode / 文件编码错误：检查日志/读取处是否使用 `encoding='utf-8', errors='replace'`，改为统一处理。
5. 多行 Python (`bg:py:`) 报错：改为将脚本写入临时文件并执行 `python tmpfile.py`，避免 `-c` 引号与换行问题。

---

## 示例：端到端 `todo` 计划与执行示例

1. 主 Agent 生成 plan：

```json
{
  "items": [
    {"id":1, "text":"bg:py:open('out.txt','w',encoding='utf-8').write('hi')", "status":"pending", "blockedBy":[]},
    {"id":2, "text":"bg:py:print(open('out.txt',encoding='utf-8').read())", "status":"pending", "blockedBy":[1]}
  ]
}
```

2. `DispatchEngine` 持久化并尝试启动任务 1（获得信号量且 `blockedBy` 为空），调用 `BackgroundManager.run()` 执行 `python -c "..."`。
3. 任务 1 完成回调触发，`task_1.json` 标记 `completed` 并写入 `task_1_log.txt`，随后任务 2 解除依赖并被调度执行。
4. `wait_for_completion_stream()` 在主 Agent 处返回流式快照，主 Agent 将其打印到控制台给最终用户。

---

## 附录：术语与文件索引

- Planner / 主 Agent：`main_agent.py`
- Dispatch / 调度引擎：`dispatch_engine.py`
- TaskManager：`taskManager.py`
- BackgroundManager / runner：`background_tasks.py`
- ModelStrategy：`model_strategies.py`
- ModelScheduler：`model_scheduler.py`
- 工具：`tools.py`
- 技能目录：`skills/`
- 运行时任务目录：`tasks/`

---

## 下一步建议

- 将 `bg:py` 的多行脚本执行路径改为：写入临时文件并执行，以降低 -c 的引号/换行失败率。
- 添加一个 `health` 或 `status` HTTP 接口用于运维查询当前任务数、并发量、最后错误等简要指标。
- 为 `ModelStrategy` 增加 Mock 策略用以 CI 测试流式与非流式行为。

---

> 以上文档旨在为贡献者与运维人员提供一份详尽的系统理解材料。如需我把该文档导出为 Word (`.docx`) 或生成更图形化的架构图（Mermaid / PNG），我可以继续生成。