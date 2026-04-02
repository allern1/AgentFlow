# 架构（Architecture）

本节展示 AgentFlow 的高层架构、组件交互以及关键控制/数据流。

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

架构图文件：`docs/architecture.png`（若文件不存在，请告诉我，我可以生成并保存）。
