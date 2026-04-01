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


class MainAgent:
    def __init__(self, model_strategy=DeepSeekStrategy()):
        # ===================== 主Agent =====================
        self.agent = ModelScheduler(name="主Agent")
        self.agent.set_strategy(model_strategy)

        # ===================== 子Agent =====================
        self.sub_agent = ModelScheduler(name="子Agent")
        self.sub_agent.set_strategy(DeepSeekStrategy())

        # ===================== 技能加载 =====================
        self.skill_loader = SkillLoader(Config.SKILLS_DIR)

        # ===================== 上下文管理 =====================
        self.context_manager = ContextManager(model=model_strategy)

        # ===================== 系统提示词 =====================
        self.SYSTEM = f"""
        You are the main task-scheduling agent working in {Tools.WORKDIR}.

        CORE ROLE: Task scheduling + Conversation context management
        核心职责：任务调度 + 对话上下文管理

        YOUR ONLY JOBS:
        1. Understand the user’s goal
        2. Break it into clear sequential subtasks
        3. Assign tasks to subagents using the "task" tool
        4. PROACTIVELY MANAGE CONVERSATION LENGTH:
        - When dialogue history becomes too long, use your built-in "compact" ability
        - Compress history while preserving task progress & key information

        BUILT-IN ABILITIES:
        - task: Create a subagent to execute work
        - compact: Built-in ability to compress conversation history (NO external tool)

        The subagent capabilities you can assign:
        {Tools.get_subagent_capabilities()}
        """

        self.SUBAGENT_SYSTEM = self.SUBAGENT_SYSTEM_TEMPLATE.format(
            workdir=Tools.WORKDIR,
            skills=self.skill_loader.get_descriptions()
        )

        # ===================== 父Agent工具 =====================
        self.PARENT_TOOLS = [
            {
                "name": "task",
                "description": "Spawn a subagent with fresh context. It shares the filesystem but not conversation history.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string", "description": "Detailed instructions for the subagent to execute"},
                        "description": {"type": "string", "description": "Short description of the task"}
                    },
                    "required": ["prompt"]
                }
            },
            {
                "name": "compact", 
                "description": "Trigger manual conversation compression.",
                "input_schema": {
                    "type": "object", 
                    "properties": {
                        "focus": {"type": "string", "description": "What to preserve in the summary"}
                    }
                }
            }
        ]

    SUBAGENT_SYSTEM_TEMPLATE = """You are a dedicated coding SUBAGENT working in {workdir}.
    You operate in an isolated context, execute tools to complete tasks, and return a concise summary.

    Core Rules:
    1. Use 'load_skill' FIRST to load specialized knowledge for unfamiliar topics.
    2. Use file/bash tools to complete the assigned task.
    3. Return only a clear final summary to the parent agent.

    Available Skills (load via load_skill):
    {skills}
    """

    def agent_loop(self, messages: list):
        while True:
            # Layer 1: micro_compact before each LLM call
            messages = self.context_manager.micro_compact(messages)
            # Layer 2: auto_compact if token estimate exceeds threshold
            if self.context_manager.estimate_tokens(messages) > self.context_manager.THRESHOLD:
                print("[auto_compact triggered]")
                messages[:] = self.context_manager.auto_compact(messages)
            # 模型对话
            response = self.agent.chat(
                system=self.SYSTEM,
                messages=messages,
                tools=self.PARENT_TOOLS,
                max_tokens=Config.MAX_TOKENS,
            )
            messages.append({"role": "assistant", "content": response.content})

            # 结束条件
            if response.stop_reason != "tool_use":
                return

            # 工具执行
            results = []
            manual_compact = False
            for block in response.content:
                if block.type == "tool_use":
                    if block.name == "task":
                        desc = block.input.get("description", "subtask")
                        print(f"> task ({desc}): {block.input['prompt'][:80]}")
                        output = Tools.run_subagent(block.input["prompt"], self.sub_agent)
                    elif block.name == "compact":
                        manual_compact = True
                        output = "Compressing..."
                    else:
                        handler = Tools.TOOL_HANDLERS.get(block.name)
                        output = handler(**block.input) if handler else f"Unknown tool: {block.name}"

                    print(f"  {str(output)[:200]}")
                    results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": str(output)
                    })

            messages.append({"role": "user", "content": results})
            # Layer 3: manual compact triggered by the compact tool
            # manual_compact标志llm自己是不是想要压缩一下，如果是，就调用auto_compact进行压缩
            if manual_compact:
                print("[manual compact]")
                messages[:] = self.context_manager.auto_compact(messages)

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