from tools import Tools
from config import Config
from skillLoader import SkillLoader

from model_scheduler import ModelScheduler
from model_strategies import (
    DeepSeekStrategy,
    KimiStrategy,
    MiniMaxStrategy,
    GLMStrategy,
    StepStarStrategy
)


# ===================== 1. 创建主Agent =====================
agent = ModelScheduler()

# ===================== 1. 创建子Agent =====================
sub_agent_scheduler = ModelScheduler()

# 【设置子Agent用的模型】想换哪个就换哪个！
sub_agent_scheduler.set_strategy(DeepSeekStrategy())

# ===================== 2. 切换你想用的模型 =====================
# 想用哪个就开哪个，注释掉其他

agent.set_strategy(DeepSeekStrategy())
# agent.set_strategy(KimiStrategy())
# agent.set_strategy(MiniMaxStrategy())
# agent.set_strategy(GLMStrategy())
# agent.set_strategy(StepStarStrategy())

skillLoader = SkillLoader(Config.SKILLS_DIR)

SYSTEM = f"""
You are the main task-scheduling agent working in {Tools.WORKDIR}.

Your only job:
- Understand the user’s goal
- Break it into clear, sequential subtasks
- Assign tasks to subagents
- DO NOT run any tools yourself

The subagent capabilities you can assign:
{Tools.get_subagent_capabilities()}
"""

SUBAGENT_SYSTEM_TEMPLATE = """You are a dedicated coding SUBAGENT working in {workdir}.
You operate in an isolated context, execute tools to complete tasks, and return a concise summary.

Core Rules:
1. Use 'load_skill' FIRST to load specialized knowledge for unfamiliar topics.
2. Use file/bash tools to complete the assigned task.
3. Return only a clear final summary to the parent agent.

Available Skills (load via load_skill):
{skills}
"""

SUBAGENT_SYSTEM = SUBAGENT_SYSTEM_TEMPLATE.format(
    workdir=Tools.WORKDIR,
    skills=skillLoader.get_descriptions()
)


# -- Parent tools: base tools + task dispatcher --
PARENT_TOOLS = [
    {"name": "task", "description": "Spawn a subagent with fresh context. It shares the filesystem but not conversation history.",
     "input_schema": {"type": "object", "properties": {"prompt": {"type": "string", "description": "Detailed instructions for the subagent to execute"}, "description": {"type": "string", "description": "Short description of the task"}}, "required": ["prompt"]}},
]


def agent_loop(messages: list):
    while True:
        response = agent.chat(
            system=SYSTEM, messages=messages,
            tools=PARENT_TOOLS, max_tokens=Config.MAX_TOKENS,
        )
        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason != "tool_use":
            return
        results = []
        for block in response.content:
            if block.type == "tool_use":
                if block.name == "task":
                    desc = block.input.get("description", "subtask")
                    print(f"> task ({desc}): {block.input['prompt'][:80]}")
                    output = Tools.run_subagent(block.input["prompt"], sub_agent_scheduler)
                else:
                    handler = Tools.TOOL_HANDLERS.get(block.name)
                    output = handler(**block.input) if handler else f"Unknown tool: {block.name}"
                print(f"  {str(output)[:200]}")
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)})
        messages.append({"role": "user", "content": results})


if __name__ == "__main__":
    history = []
    while True:
        try:
            query = input("\033[36m我是你的助手，有什么需要我帮忙的吗？ >> \033[0m")
        except (EOFError, KeyboardInterrupt):
            break
        if query.strip().lower() in ("q", "exit", ""):
            break
        history.append({"role": "user", "content": query})
        agent_loop(history)
        response_content = history[-1]["content"]
        if isinstance(response_content, list):
            for block in response_content:
                if hasattr(block, "text"):
                    print(block.text)
        print()
