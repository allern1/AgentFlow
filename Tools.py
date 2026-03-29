import os
from config import Config
from skillLoader import SkillLoader
import subprocess
from pathlib import Path
from model_scheduler import ModelScheduler  # 导入模型调度器


class Tools:
    skillLoader = SkillLoader(Config.SKILLS_DIR)
    WORKDIR = Path.cwd()
    SUBAGENT_SYSTEM = f"You are a coding subagent at {WORKDIR}. Complete the given task, then summarize your findings."

    TOOL_HANDLERS = {
        "bash":       lambda **kw: Tools.run_bash(kw["command"]),
        "read_file":  lambda **kw: Tools.run_read(kw["path"], kw.get("limit")),
        "write_file": lambda **kw: Tools.run_write(kw["path"], kw["content"]),
        "edit_file":  lambda **kw: Tools.run_edit(kw["path"], kw["old_text"], kw["new_text"]),
        "load_skill": lambda **kw: Tools.skillLoader.get_content(kw["name"])
    }
        
    CHILD_TOOLS = [
        {"name": "bash", "description": "Run a shell command.",
        "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
        {"name": "read_file", "description": "Read file contents.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["path"]}},
        {"name": "write_file", "description": "Write content to file.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}},
        {"name": "edit_file", "description": "Replace exact text in file.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}}, "required": ["path", "old_text", "new_text"]}},
        {"name": "load_skill", "description": "Load specialized knowledge by name.",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string", "description": "Skill name to load"}}, "required": ["name"]}},
    ]

    

    # ==================== 【主Agent专用】获取技能能力描述 ====================
    # 👉 这就是你需要的：告诉主Agent子Agent会什么！
    @staticmethod
    def get_subagent_capabilities() -> str:
        """
            整合：基础工具能力 + 可加载的全部技能
            主Agent System Prompt 直接调用这个方法即可
        """
        base_capabilities = """
        子Agent基础能力：
        • 执行 Bash 终端命令
        • 读取、查看文件内容
        • 创建、写入文件
        • 精确替换文件内容
        • 根据名称加载专业技能（load_skill）
        """.strip()

        skill_list = Tools.skillLoader.get_descriptions()

        return f"""{base_capabilities}

        可加载的专业技能列表（加载后获得对应专业能力）：
        {skill_list}
        """
    
    @staticmethod
    # -- Tool implementations shared by parent and child --
    def safe_path(p: str) -> Path:
        path = (Tools.WORKDIR / p).resolve()
        if not path.is_relative_to(Tools.WORKDIR):
            raise ValueError(f"Path escapes workspace: {p}")
        return path
    
    @staticmethod
    def run_bash(command: str) -> str:
        dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
        if any(d in command for d in dangerous):
            return "Error: Dangerous command blocked"
        try:
            r = subprocess.run(
                command, 
                shell=True, 
                cwd=Tools.WORKDIR,
                capture_output=True, 
                text=True,
                encoding='utf-8',      # 解决编码问题
                errors='replace',      # 替换无法解码的字符
                timeout=120
            )
            stdout = r.stdout if r.stdout is not None else ""
            stderr = r.stderr if r.stderr is not None else ""
            out = (stdout + stderr).strip()
            return out[:50000] if out else "(no output)"
        except subprocess.TimeoutExpired:
            return "Error: Timeout (120s)"
        except Exception as e:
            return f"Error: {e}"
            
    @staticmethod
    def run_read(path: str, limit: int = None) -> str:
        try:
            # 修复：指定 utf-8 编码
            content = Tools.safe_path(path).read_text(encoding='utf-8')
            lines = content.splitlines()
            
            if limit and limit < len(lines):
                lines = lines[:limit] + [f"... ({len(lines) - limit} more)"]
            
            return "\n".join(lines)[:50000]
        except Exception as e:
            return f"Error: {e}"
        
    @staticmethod
    def run_write(path: str, content: str) -> str:
        try:
            fp = Tools.safe_path(path)
            fp.parent.mkdir(parents=True, exist_ok=True)
            # 核心修复：强制指定 UTF-8 编码
            fp.write_text(content, encoding='utf-8')
            return f"Wrote {len(content)} bytes"
        except Exception as e:
            return f"Error: {e}"
        
    @staticmethod
    def run_edit(path: str, old_text: str, new_text: str) -> str:
        try:
            fp = Tools.safe_path(path)
            content = fp.read_text()
            if old_text not in content:
                return f"Error: Text not found in {path}"
            fp.write_text(content.replace(old_text, new_text, 1))
            return f"Edited {path}"
        except Exception as e:
            return f"Error: {e}"


    # # ===================== 子Agent执行函数（主Agent只调用这个入口） =====================
    # -- Subagent: fresh context, filtered tools, summary-only return --
    @staticmethod
    def run_subagent(
            prompt: str, 
            scheduler: ModelScheduler,        # 由主Agent传入
        ) -> str:
        sub_messages = [{"role": "user", "content": prompt}]  # fresh context
        for _ in range(30):  # safety limit
            response = scheduler.chat(
                system=Tools.SUBAGENT_SYSTEM, messages=sub_messages,
                tools=Tools.CHILD_TOOLS, max_tokens=Config.MAX_TOKENS,
            )
            sub_messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason != "tool_use":
                break
            results = []
            for block in response.content:
                if block.type == "tool_use":
                    handler = Tools.TOOL_HANDLERS.get(block.name)
                    output = handler(**block.input) if handler else f"Unknown tool: {block.name}"
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)[:50000]})
            sub_messages.append({"role": "user", "content": results})
        # Only the final text returns to the parent -- child context is discarded
        return "".join(b.text for b in response.content if hasattr(b, "text")) or "(no summary)"

