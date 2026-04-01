# agent.py
from model_strategies import ModelStrategy

class ModelScheduler:
    def __init__(self, name: str = "模型调度器"):
        # 初始不绑定模型，必须手动设置
        self._strategy: ModelStrategy | None = None
        self.name = name

    # 核心：动态切换任意模型（运行时随时换）
    def set_strategy(self, strategy: ModelStrategy):
        self._strategy = strategy
        print(f"[{self.name}] 模型已切换至: {strategy.__class__.__name__}")

    # 统一对话入口，对外屏蔽所有模型细节
    def chat(self, system: str, messages: list, tools: list = None, max_tokens: int = None):
        if not self._strategy:
            raise ValueError("请先通过 set_strategy() 设置模型！")
        
        return self._strategy.chat(
            system=system,
            messages=messages,
            tools=tools,
            max_tokens=max_tokens
        )