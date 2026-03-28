# config.py
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()  # 读取 .env 文件 → 把变量塞进 os.environ

# 必须要有 → os.environ[],可选配置 → os.getenv()（少了返回 None，不崩）
class Config:
    WORKDIR = Path.cwd()  # 全局工作目录（相对路径也会被解析为绝对路径）
    # ================ 核心敏感配置 ================
    ANTHROPIC_API_KEY =os.environ["ANTHROPIC_API_KEY"]  # 唯一存放位置
    # ================ 模型全局配置 ================
    MAIN_AGENT_MODEL = os.environ["MODEL_ID"]  # 主模型（可与子模型相同或不同）
    SUB_AGENT_MODEL = os.getenv("SUBAGENT_MODEL_ID", MAIN_AGENT_MODEL)  # 可单独配置子模型

    ANTHROPIC_BASE_URL = os.getenv("ANTHROPIC_BASE_URL")  # 可选自定义URL（如本地部署）

    # ================ 全局参数 ================
    MAX_TOKENS = 8000
    SUBAGENT_MAX_STEPS = 30
    BASH_TIMEOUT = 120

    # ================ SKILLS配置 ================
    SKILLS_DIR = WORKDIR / "skills"