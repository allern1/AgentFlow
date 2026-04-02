# AgentFlow — 概览

简短介绍与快速上手链接。参见其它章节获取细节。

- 主仓库入口：`main_agent.py`
- 调度引擎：`dispatch_engine.py`
- 任务持久化：`taskManager.py`
- 后台执行：`background_tasks.py`
- 模型策略：`model_strategies.py` / `model_scheduler.py`

快速启动：

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python main_agent.py
```

文档目录：
- `02_architecture.md` — 架构与图
- `03_files.md` — 逐文件详解
- `04_lifecycle.md` — 任务生命周期与数据模型
- `05_concurrency_and_errors.md` — 并发 / 重试 / 错误处理
- `06_operations.md` — 运维与调试检查表
- `07_examples.md` — 示例与扩展
