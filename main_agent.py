from tools import Tools
from config import Config
from skillLoader import SkillLoader
from context_manager import ContextManager  # 导入上下文管理器
from model_scheduler import ModelScheduler
from model_strategies import (
    DeepSeekStrategy,
    KimiStrategy,
    MiniMaxStrategy,
    GLMStrategy,
    StepStarStrategy
)
from dispatch_engine import DispatchEngine
import re



class MainAgent:
    def __init__(self, model_strategy=DeepSeekStrategy()):
        # ===================== 主Agent =====================
        self.agent = ModelScheduler(name="主Agent")
        self.agent.set_strategy(model_strategy)

        # ===================== 技能加载 =====================
        self.skill_loader = SkillLoader(Config.SKILLS_DIR)

        # ===================== 上下文管理 =====================
        self.context_manager = ContextManager(model=model_strategy)

        # DispatchEngine（调度引擎）：接收 LLM 生成的 DAG 并负责调度与执行
        self.dispatcher = DispatchEngine(workdir=Config.WORKDIR, subagent_strategy=DeepSeekStrategy)

        
        # ==================== SYSTEM Prompt ====================
        self.SYSTEM = """
        ### 角色定义
        你是一个任务调度与规划智能体。你的唯一职责是拆解用户请求，输出带依赖关系的任务清单。

        ### 工作流程
        1. **THINK（思考）**：先输出一段 `[THINK]...[/THINK]` 文本，分析任务之间的依赖关系（例如“必须先创建文件才能测试”）。
        2. **PLAN（规划）**：在 THINK 之后调用 `todo` 工具，每个任务的 `blockedBy` 必须根据上一步的思考填写。
        3. 系统会自动在后台执行所有任务，你不需要调用其他工具。

        ### 可用工具
        - **`todo`**：唯一的规划工具。参数 items 为任务列表，每个任务需包含 id, text, status, blockedBy。

        ### 核心规则
        - 只输出 `todo` 工具调用，不要尝试执行任何操作。
        - 每个任务项应该是原子化的，系统会为每个任务启动一个独立的子智能体进程。
        - 依赖关系通过 `blockedBy` 数组指定（前置任务 id 列表）。
        
        ### 示例：
        [THINK]
        用户需要创建两个 Python 文件并分别测试。
        - 测试 hello.py 必须先创建 hello.py → 任务3 依赖任务1。
        - 测试 calculator.py 必须先创建 calculator.py → 任务4 依赖任务2。
        - 创建任务之间没有依赖，可以并行。
        [/THINK]
        然后调用 todo 工具，其中任务3 的 `blockedBy: [1]`，任务4 的 `blockedBy: [2]`。
        
                ### 规划格式要求（强制结构化）
                在调用 `todo` 工具之前，必须先输出一个 JSON 格式的依赖分析，格式示例：
                ```json
                {
                    "reasoning": "任务2 需要先创建文件，所以依赖任务1",
                    "dependencies": {"1": [], "2": [1]}
                }
                ```
                然后调用 `todo` 工具；`todo` 中每个任务的 `blockedBy` 必须与上一步 `dependencies` 一致。
        """

        # 主 Agent 仅暴露 `todo` 与 `compact`
        self.TOOLS = [
            {
                "name": "todo",
                "description": "Output a task plan with dependencies. System will auto-execute all tasks in background.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "items": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "integer"},
                                    "text": {"type": "string"},
                                    "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]},
                                    "blockedBy": {"type": "array", "items": {"type": "integer"}}
                                },
                                "required": ["id", "text", "status"]
                            }
                        }
                    },
                    "required": ["items"]
                }
            },
            {
                "name": "compact",
                "description": "Trigger manual conversation compression.",
                "input_schema": {"type": "object", "properties": {"focus": {"type": "string"}}}
            }
        ]

    def agent_loop(self, messages: list):
        while True:
            messages = self.context_manager.micro_compact(messages)
            if self.context_manager.estimate_tokens(messages) > self.context_manager.THRESHOLD:
                messages[:] = self.context_manager.auto_compact(messages)

            response = self.agent.chat(
                system=self.SYSTEM,
                messages=messages,
                tools=self.TOOLS,
                max_tokens=Config.MAX_TOKENS,
            )
            messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason != "tool_use":
                return

            results = []
            manual_compact = False
            for block in response.content:
                if getattr(block, "type", "") != "tool_use":
                    continue

                tool_name = block.name
                params = block.input

                print(f"> {tool_name}")

                if tool_name == "todo":
                    plan = params["items"]

                    # 如果 assistant 输出中包含 THINK 区块，展示给用户并尝试推断依赖
                    assistant_text = ""
                    for b in response.content:
                        if getattr(b, "type", "") == "tool_use":
                            continue
                        txt = getattr(b, "text", None) or getattr(b, "content", None) or ""
                        assistant_text += str(txt) + "\n"

                    think_match = re.search(r"\[THINK\](.*?)\[/THINK\]", assistant_text, re.DOTALL)
                    # 首先尝试解析结构化 JSON 依赖（```json ... ``` 或直接 JSON 对象）
                    json_deps = None
                    m_json = re.search(r"```json\s*(\{.*?\})\s*```", assistant_text, re.DOTALL)
                    if not m_json:
                        # 尝试非 code-fence 情形直接匹配 JSON 对象
                        m_json = re.search(r"(\{\s*\"reasoning\".*?\})", assistant_text, re.DOTALL)

                    if m_json:
                        try:
                            import json as _json
                            json_deps = _json.loads(m_json.group(1))
                            print("\n🧠 依赖分析（结构化 JSON）：\n" + _json.dumps(json_deps, ensure_ascii=False, indent=2) + "\n")
                            # 应用结构化依赖到 plan
                            try:
                                self._apply_structured_dependencies(plan, json_deps)
                            except Exception:
                                pass
                        except Exception:
                            json_deps = None

                    # 若没有结构化 JSON，再回退展示自由文本 THINK
                    think_match = re.search(r"\[THINK\](.*?)\[/THINK\]", assistant_text, re.DOTALL)
                    if think_match and not json_deps:
                        think_text = think_match.group(1).strip()
                        print("\n🧠 思考过程：\n" + think_text + "\n")
                        try:
                            self._infer_and_apply_dependencies(plan, think_text)
                        except Exception:
                            pass

                    # 把计划提交给 DispatchEngine（负责持久化与后台执行）
                    print("📋 Plan submitted, executing tasks...")
                    summary = self.dispatcher.dispatch_plan(plan)
                    # 立即显示计划清单，便于用户看到任务明细
                    print("> todo")
                    print(summary)

                    # 流式等待并打印更新
                    try:
                        last_chunk = None
                        for chunk in self.dispatcher.wait_for_completion_stream(poll_interval=1.0, timeout=300):
                            print(chunk)
                            last_chunk = chunk
                        output = last_chunk or "No updates."
                    except Exception as e:
                        output = f"Error while waiting for tasks: {e}"

                elif tool_name == "compact":
                    messages[:] = self.context_manager.auto_compact(messages)
                    output = "Conversation compressed."

                else:
                    output = f"Unknown tool: {block.name}"

                print(f" {str(output)[:200]}")
                results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": str(output)
                })

            messages.append({"role": "user", "content": results})

            if manual_compact:
                print("[manual compact]")
                messages[:] = self.context_manager.auto_compact(messages)

    def _infer_and_apply_dependencies(self, plan: list, think_text: str):
        """根据 THINK 文本与任务描述做启发式依赖推断，并修改传入的 plan（就地修改）。

        两种启发规则：
        1) 文本中显式写出 "任务3 依赖 任务1" 的语句 -> 直接设置 blockedBy
        2) 基于文件名匹配：若某任务为测试（含关键词 '测试' 或以 test_ 开头），且测试任务引用了某个 .py 文件名，则将引用的文件创建任务 id 加为依赖。
        """
        # 建立 id->task map 和 file->id 索引
        id_map = {int(t.get('id')): t for t in plan}
        file_map = {}
        task_is_test = {}
        # 先收集每个任务是否为测试，以及建立文件->任务的启发式映射（优先非测试任务）
        for t in plan:
            tid = int(t.get('id'))
            text = (t.get('text') or '') + ' ' + (t.get('subject') or '')
            is_test = ('测试' in text) or ('test_' in text) or ('Test' in text)
            task_is_test[tid] = is_test

        for t in plan:
            tid = int(t.get('id'))
            text = (t.get('text') or '') + ' ' + (t.get('subject') or '')
            # 找到文件名映射（只接受以英数字或下划线开头的文件名，过滤乱码）
            for m in re.findall(r"([\w\-]+\.py)", text):
                if not re.match(r"^[A-Za-z0-9_\-]+\.py$", m):
                    continue
                # 若已有映射，优先非测试任务作为创建者
                prev = file_map.get(m)
                if prev is None:
                    file_map[m] = tid
                else:
                    if task_is_test.get(prev, False) and not task_is_test.get(tid, False):
                        file_map[m] = tid

    def _apply_structured_dependencies(self, plan: list, json_deps: dict):
        """Apply a structured dependencies dict to the plan in-place.

        Expected format:
        {
          "reasoning": "...",
          "dependencies": {"1": [], "2": [1]}
        }
        """
        deps = json_deps.get("dependencies") if isinstance(json_deps, dict) else None
        if not deps:
            return

        # normalize keys to int and apply
        for k, v in deps.items():
            try:
                kid = int(k)
            except Exception:
                continue
            # find task in plan
            for t in plan:
                if int(t.get('id')) == kid:
                    # ensure list of ints
                    try:
                        t['blockedBy'] = [int(x) for x in (v or [])]
                    except Exception:
                        t['blockedBy'] = []
                    break
    def run(self):
        """启动主程序入口"""
        history = []
        while True:
            try:
                query = input("\033[36m我是你的助手，有什么需要我帮忙的吗？ >> \033[0m")
            except (EOFError, KeyboardInterrupt):
                break

            query = query.strip()
            if query.lower() in ("q", "exit", ""):
                break

            history.append({"role": "user", "content": query})
            self.agent_loop(history)

            # 输出结果
            response_content = history[-1]["content"]
            if isinstance(response_content, list):
                for block in response_content:
                    if hasattr(block, "text"):
                        print(block.text)
            print()


if __name__ == "__main__":
    # 一行启动，干净优雅
    main_agent = MainAgent()
    main_agent.run()