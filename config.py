# config.py
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()  # 读取 .env 文件 → 把变量塞进 os.environ

class Config:
    # 全局工作目录（相对路径也会被解析为绝对路径）
    WORKDIR = Path.cwd()

    # ================ SKILLS配置 ================
    SKILLS_DIR = WORKDIR / "skills"

    # 各个模型的 base_url 和 model 名
    DEEPSEEK_BASE_URL = "https://api.deepseek.com/anthropic"
    DEEPSEEK_MODEL = "deepseek-chat"
    DEEPSEEK_API_KEY = os.environ["DEEPSEEK_API_KEY"]

    MINIMAX_BASE_URL = "https://api.minimaxi.com/anthropic"
    MINIMAX_MODEL = "MiniMax-M2.5"
    MINIMAX_API_KEY = os.environ["MINIMAX_API_KEY"]

    GLM_BASE_URL = "https://open.bigmodel.cn/api/anthropic"
    GLM_MODEL = "glm-5"
    GLM_API_KEY = os.environ["GLM_API_KEY"]

    KIMI_BASE_URL = "https://api.moonshot.cn/anthropic"
    KIMI_MODEL = "kimi-k2.5"
    KIMI_API_KEY = os.environ["KIMI_API_KEY"]


    STEP_STAR_BASE_URL = "https://api.stepchat.com/v1/anthropic"
    STEP_STAR_MODEL = "step-1.5-pro"
    STEP_STAR_API_KEY = os.environ["STEP_STAR_API_KEY"]

    # 通用
    MAX_TOKENS = 1024
