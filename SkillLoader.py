import re
from pathlib import Path
import yaml

# -- SkillLoader: scan skills/<name>/SKILL.md with YAML frontmatter --
class SkillLoader:
    def __init__(self, skills_dir: Path):
        self.skills_dir = skills_dir
        self.skills = {}
        self._load_all()


    def _load_all(self):
        if not self.skills_dir.exists():
            return
        for f in sorted(self.skills_dir.rglob("SKILL.md")):
            text = f.read_text()
            meta, body = self._parse_frontmatter(text)
            name = meta.get("name", f.parent.name)
            self.skills[name] = {"meta": meta, "body": body, "path": str(f)}

    def _parse_frontmatter(self, text: str) -> tuple[dict, str]:
        """【全平台兼容+防崩溃】解析YAML头部元数据"""
        # 1. 超级兼容的正则：适配所有换行、所有空白
        pattern = r"^\s*---\r?\n(.*?)\r?\n---\s*\n?(.*)$"
        match = re.match(pattern, text, re.DOTALL)
        
        # 2. 无头部元数据 → 返回空字典+正文
        if not match:
            return {}, text.strip()
        
        # 3. 异常捕获：YAML解析失败也不崩
        try:
            # 安全解析YAML（你的description带冒号也完全没问题）
            meta = yaml.safe_load(match.group(1)) or {}
        except Exception:
            # 解析失败 → 返回空元数据，程序继续运行
            meta = {}
        
        # 4. 返回干净的元数据+正文
        return meta, match.group(2).strip()

    def get_descriptions(self) -> str:
        """Layer 1: short descriptions for the system prompt."""
        if not self.skills:
            return "(no skills available)"
        lines = []
        for name, skill in self.skills.items():
            desc = skill["meta"].get("description", "No description")
            tags = skill["meta"].get("tags", "")
            line = f"  - {name}: {desc}"
            if tags:
                line += f" [{tags}]"
            lines.append(line)
        return "\n".join(lines)
    

    def get_content(self, name: str) -> str:
        # 1. 空值判断
        if not name:
            return f"Error: Skill name cannot be empty. Available: {', '.join(self.skills.keys())}"

        # 2. 清洗名称（统一格式）
        clean_name = name.strip().lower().replace(" ", "")

        # 3. 智能匹配：容错 + 自动纠错
        best_match = None
        min_distance = float('inf')
        original_key = None

        for key in self.skills:
            key_clean = key.lower().replace(" ", "")

            # 完全匹配（最优先）
            if clean_name == key_clean:
                best_match = self.skills[key]
                original_key = key
                break

            # 编辑距离 = 错别字容错（可选）
            distance = self.levenshtein_distance(clean_name, key_clean)
            if distance < min_distance and distance <= 2:  # 最多错2个字符
                min_distance = distance
                best_match = self.skills[key]
                original_key = key

        # 4. 找不到 → 返回错误+技能列表
        if not best_match:
            return f"Error: Unknown skill '{name}'.\nAvailable skills: {', '.join(self.skills.keys())}"

        # 5. 返回正确格式
        return f"<skill name=\"{original_key}\">\n{best_match['body']}\n</skill>"
    
    def levenshtein_distance(self, s1, s2):
        if len(s1) < len(s2):
            return self.levenshtein_distance(s2, s1)
        if len(s2) == 0:
            return len(s1)
        previous = range(len(s2) + 1)
        for i, c1 in enumerate(s1):
            current = [i + 1]
            for j, c2 in enumerate(s2):
                insert = previous[j + 1] + 1
                delete = current[j] + 1
                replace = previous[j] + (c1 != c2)
                current.append(min(insert, delete, replace))
            previous = current
        return previous[-1]