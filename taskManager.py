import json
from pathlib import Path

# 只用一个update，AI绝对稳定输出
class TaskManager:
    def __init__(self, tasks_dir: Path):
        self.dir = tasks_dir
        self.dir.mkdir(exist_ok=True)

    # 内部：加载所有任务
    def _load_all(self) -> list[dict]:
        tasks = []
        for f in sorted(self.dir.glob("task_*.json")):
            try:
                raw = f.read_text(encoding='utf-8')
                if not raw.strip():
                    # skip empty files
                    continue
                tasks.append(json.loads(raw))
            except Exception:
                # 忽略无法解析的文件（可能是部分写入），防止阻塞整个流程
                continue
        return tasks

    # 内部：保存单个任务
    def _save(self, task: dict):
        path = self.dir / f"task_{task['id']}.json"
        path.write_text(json.dumps(task, indent=2), encoding='utf-8')

    # 更新单个任务状态与可选结果
    def set_status(self, task_id: int, status: str, result: str = None) -> None:
        """Set a single task's status and optionally attach a result string."""
        p = self.dir / f"task_{task_id}.json"
        if not p.exists():
            return
        task = json.loads(p.read_text(encoding='utf-8', errors='replace'))
        task["status"] = status
        if result is not None:
            task["result"] = result
            # 同步保存完整日志到独立文件，便于调试与归档
            try:
                self.save_log(task_id, result)
            except Exception:
                pass
        # 如果标记为 completed，则清理依赖
        if status == "completed":
            self._clear_dependency(task_id)
        self._save(task)

    def save_log(self, task_id: int, text: str) -> None:
        """将任务完整输出写入到任务日志文件（覆盖写）。"""
        try:
            p = self.dir / f"task_{task_id}_log.txt"
            p.write_text(text or "", encoding="utf-8")
        except Exception:
            pass

    # 内部：清理依赖
    def _clear_dependency(self, completed_id: int):
        for f in self.dir.glob("task_*.json"):
            task = json.loads(f.read_text(encoding='utf-8', errors='replace'))
            if completed_id in task.get("blockedBy", []):
                task["blockedBy"].remove(completed_id)
                self._save(task)

    # ====================  唯一对外方法：update ====================
    def update(self, items: list) -> str:
        # 1. 校验（和你原版Todo规则一模一样）
        if len(items) > 20:
            raise ValueError("Max 20 todos allowed")
        
        in_progress_count = 0
        for item in items:
            text = item.get("subject", "") or item.get("text", "")
            status = item.get("status", "pending").lower()
            
            if not text:
                raise ValueError("Task text required")
            if status not in ("pending", "in_progress", "completed"):
                raise ValueError(f"Invalid status: {status}")
            if status == "in_progress":
                in_progress_count += 1
        
        if in_progress_count > 1:
            raise ValueError("Only one in_progress task allowed")

        # 2. 全量保存（新增/更新自动处理）
        existing_ids = {int(f.stem.split("_")[1]) for f in self.dir.glob("task_*.json")}
        current_ids = set()

        for item in items:
            task_id = int(item.get("id", max(existing_ids, default=0) + 1))
            current_ids.add(task_id)
            # preserve both subject (title) and text (full prompt/body)
            subject_field = item.get("subject", "")
            text_field = item.get("text", "")
            status = item.get("status", "pending")

            # 加载或新建任务
            try:
                task = json.loads((self.dir / f"task_{task_id}.json").read_text(encoding='utf-8', errors='replace'))
            except:
                task = {
                    "id": task_id,
                    "subject": subject_field or text_field,
                    "text": text_field,
                    "description": "",
                    "status": "pending",
                    "blockedBy": [],
                    "blocks": [],
                    "owner": "",
                    "result": None,
                    "attempts": 0,
                    "max_attempts": item.get("max_attempts", 3)
                }

            # 更新 subject/text/status 并自动清理依赖
            if subject_field:
                task["subject"] = subject_field
            elif text_field and not task.get("subject"):
                task["subject"] = text_field
            if text_field:
                task["text"] = text_field

            # 更新 blockedBy（若 LLM 提供结构化依赖，则会包含该字段）
            task["blockedBy"] = item.get("blockedBy", task.get("blockedBy", []))
            task["status"] = status
            if status == "completed":
                self._clear_dependency(task_id)

            # 保存任务（新增或更新）
            self._save(task)

        # 3. 删除不存在的任务
        for old_id in existing_ids - current_ids:
            (self.dir / f"task_{old_id}.json").unlink(missing_ok=True)

        # 4. 强制返回清单（永远稳定输出）
        return self.list_all()

    # ==================== 固定美化清单 ====================
    def list_all(self) -> str:
        tasks = self._load_all()
        if not tasks:
            return "No todos."
        
        lines = []
        for t in tasks:
            marker = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}.get(t["status"], "[?]")
            lines.append(f"{marker} #{t['id']}: {t['subject']}")
        
        done = sum(1 for t in tasks if t["status"] == "completed")
        lines.append(f"\n({done}/{len(tasks)} completed)")
        return "\n".join(lines)

    # ==================== 依赖图相关 ====================
    def build_dependency_graph(self) -> dict:
        """返回依赖图的节点和边。

        nodes: {id: subject}
        edges: list of (from_id, to_id) 表示 from -> to
        """
        tasks = self._load_all()
        nodes = {int(t["id"]): (t.get("subject") or t.get("text") or "") for t in tasks}
        edges = []
        for t in tasks:
            tid = int(t["id"])
            for b in t.get("blockedBy", []):
                try:
                    bid = int(b)
                except Exception:
                    continue
                edges.append((bid, tid))
        return {"nodes": nodes, "edges": edges}

    def dependency_graph_dot(self) -> str:
        """生成 DOT 格式的有向图字符串。"""
        g = ["digraph G {", "  rankdir=LR;"]
        dg = self.build_dependency_graph()
        for nid, label in dg["nodes"].items():
            safe_label = str(label).replace('"', '\\"')
            g.append(f'  "{nid}" [label="{safe_label}"];')
        for a, b in dg["edges"]:
            g.append(f'  "{a}" -> "{b}";')
        g.append("}")
        return "\n".join(g)

    def dependency_ascii(self) -> str:
        """生成一个简单的 ASCII 依赖列表表示，显示每个任务及其 `blockedBy`（前置任务）。"""
        tasks = self._load_all()
        if not tasks:
            return ""
        lines = []
        for t in sorted(tasks, key=lambda x: int(x.get("id"))):
            tid = int(t.get("id"))
            label = (t.get("subject") or t.get("text") or "").strip()
            blocked = t.get("blockedBy") or []
            if blocked:
                lines.append(f"{tid} ({label}) -> {', '.join(str(b) for b in blocked)}")
            else:
                lines.append(f"{tid} ({label}) -> <none>")
        return "\n".join(lines)

    # ==================== 任务辅助方法 ====================
    def get_task(self, task_id: int) -> dict | None:
        p = self.dir / f"task_{task_id}.json"
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding='utf-8', errors='replace'))

    def increment_attempts(self, task_id: int) -> int:
        p = self.dir / f"task_{task_id}.json"
        if not p.exists():
            return 0
        task = json.loads(p.read_text(encoding='utf-8', errors='replace'))
        task["attempts"] = int(task.get("attempts", 0)) + 1
        p.write_text(json.dumps(task, indent=2), encoding='utf-8')
        return task["attempts"]