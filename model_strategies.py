# model_strategies.py
from anthropic import Anthropic
from config import Config
from abc import ABC, abstractmethod

class ModelStrategy(ABC):
    @abstractmethod
    def chat(self, system, messages, tools=None, max_tokens=None):
        raise NotImplementedError()

class MiniMaxStrategy(ModelStrategy):
    def chat(self, system, messages, tools=None, max_tokens=None):
        client = Anthropic(
            api_key=Config.MINIMAX_API_KEY,
            base_url=Config.MINIMAX_BASE_URL
        )
        return client.messages.create(
            model=Config.MINIMAX_MODEL,
            system=system,
            messages=messages,
            tools=tools or [],
            max_tokens=max_tokens or Config.MAX_TOKENS
        )

class GLMStrategy(ModelStrategy):
    def chat(self, system, messages, tools=None, max_tokens=None):
        client = Anthropic(
            api_key=Config.GLM_API_KEY,
            base_url=Config.GLM_BASE_URL
        )
        return client.messages.create(
            model=Config.GLM_MODEL,
            system=system,
            messages=messages,
            tools=tools or [],
            max_tokens=max_tokens or Config.MAX_TOKENS
        )

class KimiStrategy(ModelStrategy):
    def chat(self, system, messages, tools=None, max_tokens=None):
        client = Anthropic(
            api_key=Config.KIMI_API_KEY,
            base_url=Config.KIMI_BASE_URL
        )
        return client.messages.create(
            model=Config.KIMI_MODEL,
            system=system,
            messages=messages,
            tools=tools or [],
            max_tokens=max_tokens or Config.MAX_TOKENS
        )

class DeepSeekStrategy(ModelStrategy):
    def chat(self, system, messages, tools=None, max_tokens=None):
        client = Anthropic(
            api_key=Config.DEEPSEEK_API_KEY,
            base_url=Config.DEEPSEEK_BASE_URL
        )
        return client.messages.create(
            model=Config.DEEPSEEK_MODEL,
            system=system,
            messages=messages,
            tools=tools or [],
            max_tokens=max_tokens or Config.MAX_TOKENS
        )
    
class StepStarStrategy(ModelStrategy):
    def chat(self, system, messages, tools=None, max_tokens=None):
        client = Anthropic(
            api_key=Config.STEP_STAR_API_KEY,
            base_url=Config.STEP_STAR_BASE_URL
        )
        return client.messages.create(
            model=Config.STEP_STAR_MODEL,
            system=system,
            messages=messages,
            tools=tools or [],
            max_tokens=max_tokens or Config.MAX_TOKENS
        )