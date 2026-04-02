# 逐文件详解

此文件列出仓库内核心模块及其主要职责、关键函数与注意事项（便于维护）。

- `main_agent.py`: 主 Agent，负责规划、解析模型输出并提交 `todo`。
- `dispatch_engine.py`: 调度引擎，负责持久化任务、调度就绪任务并启动后台进程。
- `taskManager.py`: 任务持久化、依赖图生成、日志保存。
- `background_tasks.py`: 后台执行器，启动子进程并回调通知。
- `model_strategies.py`: 不同模型策略的封装与流式支持。
- `model_scheduler.py`: 策略运行时封装，透传 `stream` 参数。
- `tools.py`: 子智能体/工具辅助函数，安全检查与子进程封装。
- `context_manager.py`: 对话压缩、token 估算策略。
- `skillLoader.py` 与 `skills/`: 技能加载器与技能包。

每个文件请参阅仓库中的源码与 `docs/AgentFlow_Detailed_Documentation.md` 以获取更细节内容。