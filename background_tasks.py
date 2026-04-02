import subprocess
import threading
import uuid
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, Dict, List, Callable
from enum import Enum, auto
import time

# 常量配置
MAX_OUTPUT_FULL = 50000
MAX_OUTPUT_NOTIFY = 500
DEFAULT_TIMEOUT = 300
TASK_ID_LENGTH = 8


class TaskStatus(Enum):
    """状态枚举，用 Enum 防止拼写错误"""
    RUNNING = auto()
    COMPLETED = auto()
    TIMEOUT = auto()
    ERROR = auto()
    CANCELED = auto()


@dataclass
class TaskInfo:
    """任务数据：新增回调函数，支持主动通知"""
    status: TaskStatus
    command: str
    result: Optional[str] = None
    workdir: Path = field(default_factory=Path.cwd)
    process: Optional[subprocess.Popen] = None
    start_time: float = field(default_factory=time.time)
    end_time: Optional[float] = None
    # 🔥 核心新增：任务完成回调函数（Agent 传入，自动调用）
    callback: Optional[Callable[[str, TaskStatus, str], None]] = None
    
    @property
    def duration(self) -> float:
        """计算执行耗时"""
        end = self.end_time or time.time()
        return end - self.start_time


class BackgroundManager:
    def __init__(self, default_workdir: Path = Path.cwd()):
        self.default_workdir = default_workdir
        self._tasks: Dict[str, TaskInfo] = {}
        self._notifications: List[dict] = []
        # 两把锁：细粒度分离，避免死锁
        self._task_lock = threading.Lock()      # 保护 _tasks
        self._notify_lock = threading.Lock()   # 保护 _notifications

    def run(
        self,
        command: list[str],
        timeout: int = DEFAULT_TIMEOUT,
        workdir: Optional[Path] = None,
        # 🔥 核心新增：Agent 传入回调函数，任务完成自动通知
        callback: Optional[Callable[[str, TaskStatus, str], None]] = None
    ) -> str:
        """启动后台任务，支持自动回调通知"""
        if not command:
            raise ValueError("Command cannot be empty")
            
        task_id = str(uuid.uuid4())[:TASK_ID_LENGTH]
        target_dir = workdir or self.default_workdir
        
        # 传入回调函数到任务对象
        task = TaskInfo(
            status=TaskStatus.RUNNING,
            command=" ".join(command),
            workdir=target_dir,
            callback=callback
        )
        
        with self._task_lock:
            self._tasks[task_id] = task
            
        # 守护线程执行任务
        thread = threading.Thread(
            target=self._execute,
            args=(task_id, command, timeout, target_dir),
            daemon=True,
            name=f"Task-{task_id}"
        )
        thread.start()
        return f"任务 {task_id} 已启动: {task.command[:80]}"

    def _execute(self, task_id: str, command: list, timeout: int, workdir: Path):
        """执行逻辑：严格分层，异常隔离"""
        process = None
        status = TaskStatus.ERROR
        output = ""
        
        try:
            process = subprocess.Popen(
                command,
                cwd=workdir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )
            
            with self._task_lock:
                if task_id in self._tasks:
                    self._tasks[task_id].process = process
            
            try:
                stdout, _ = process.communicate(timeout=timeout)
                output = stdout.strip()[:MAX_OUTPUT_FULL]
                status = TaskStatus.COMPLETED if process.returncode == 0 else TaskStatus.ERROR
                
                if process.returncode != 0:
                    output = f"[Exit {process.returncode}] {output}"
                    
            except subprocess.TimeoutExpired:
                self._kill_process(process)
                output = f"错误：执行超时（{timeout}s）"
                status = TaskStatus.TIMEOUT
                
        except FileNotFoundError as e:
            output = f"错误：命令不存在 - {e}"
        except PermissionError as e:
            output = f"错误：权限不足 - {e}"
        except Exception as e:
            output = f"错误：{type(e).__name__} - {e}"
        finally:
            if process and process.poll() is None:
                self._kill_process(process)
            
            # 原子更新 + 🔥 自动触发回调
            self._finalize_task(task_id, status, output)

    def _kill_process(self, process: subprocess.Popen):
        """安全终止进程"""
        try:
            process.kill()
            process.wait(timeout=5)
        except Exception:
            pass

    def _finalize_task(self, task_id: str, status: TaskStatus, output: str):
        """原子更新任务 + 🔥 任务完成自动回调Agent（无需主动check）"""
        final_output = output or "(无输出)"
        now = time.time()
        callback = None  # 提前取出回调，避免锁内执行
        
        with self._task_lock:
            task = self._tasks.get(task_id)
            if not task:
                return
                
            task.status = status
            task.result = final_output
            task.end_time = now
            task.process = None
            callback = task.callback  # 取出回调函数
        
        # 🔥 核心：任务完成 → 自动调用Agent回调（推模式）
        if callback:
            try:
                callback(task_id, status, final_output)
            except Exception as e:
                # 回调异常不影响任务状态
                print(f"回调执行异常: {e}")
        
        # 原有通知队列保留（兼容旧逻辑）
        with self._notify_lock:
            self._notifications.append({
                "task_id": task_id,
                "status": status.name,
                "command": task.command[:80],
                "result": final_output[:MAX_OUTPUT_NOTIFY],
                "duration": round(task.duration, 2)
            })

    # 以下所有方法（cancel/check/drain_notifications等）完全不变，兼容原有代码
    def cancel(self, task_id: str) -> str:
        with self._task_lock:
            task = self._tasks.get(task_id)
            if not task:
                return f"错误：未知任务 {task_id}"
            if task.status != TaskStatus.RUNNING:
                return f"任务 {task_id} 无法终止（状态：{task.status.name}）"
            process = task.process
        
        if process and process.poll() is None:
            self._kill_process(process)
            
        self._finalize_task(task_id, TaskStatus.CANCELED, "已手动终止")
        return f"任务 {task_id} 已终止"

    def check(self, task_id: Optional[str] = None) -> str:
        with self._task_lock:
            if task_id:
                task = self._tasks.get(task_id)
                if not task:
                    return f"错误：未知任务 {task_id}"
                status_line = f"[{task.status.name}] {task.command[:60]}"
                if task.status == TaskStatus.RUNNING:
                    return f"{status_line}\n(已运行 {task.duration:.1f}s)"
                return f"{status_line}\n{task.result}"
            
            lines = []
            for tid, t in sorted(self._tasks.items(), key=lambda x: x[1].start_time):
                prefix = ">" if t.status == TaskStatus.RUNNING else " "
                lines.append(f"[{prefix}] {tid}: {t.status.name:10} {t.command[:50]} ({t.duration:.1f}s)")
                
        return "\n".join(lines) if lines else "无后台任务"

    def drain_notifications(self) -> List[dict]:
        with self._notify_lock:
            notifs = self._notifications
            self._notifications = []
        return notifs

    def clear_completed(self, max_age: float = 3600) -> str:
        now = time.time()
        with self._task_lock:
            before = len(self._tasks)
            self._tasks = {
                tid: t for tid, t in self._tasks.items()
                if t.status == TaskStatus.RUNNING 
                or (t.end_time and now - t.end_time < max_age)
            }
            after = len(self._tasks)
        return f"已清理 {before - after} 个任务，剩余 {after} 个"

    def get_stats(self) -> dict:
        with self._task_lock:
            stats = {
                "total": len(self._tasks),
                "running": sum(1 for t in self._tasks.values() if t.status == TaskStatus.RUNNING),
                "completed": sum(1 for t in self._tasks.values() if t.status == TaskStatus.COMPLETED),
                "pending_notifications": len(self._notifications)
            }
        return stats