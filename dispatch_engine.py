from model_strategies import (
    DeepSeekStrategy,
    KimiStrategy,
    MiniMaxStrategy,
    GLMStrategy,
    StepStarStrategy
)
from background_tasks import BackgroundManager
from taskManager import TaskManager
from pathlib import Path
import sys
import threading
import time
from typing import Optional

class DispatchEngine:
    """下层执行者：负责持久化任务并使用 BackgroundManager 并发处理可运行的子任务。

    设计原则：MainAgent 只负责规划；所有写文件、启动进程由 DispatchEngine 处理。
    """
    def __init__(self, workdir: Path, subagent_strategy=None):
        self.workdir = Path(workdir)
        self.bg = BackgroundManager(default_workdir=self.workdir)
        self.tm = TaskManager(self.workdir / "tasks")
        # 期望传入策略类（非实例），便于在子进程中 import 并实例化
        self.subagent_strategy = subagent_strategy or DeepSeekStrategy
        # track currently running task manager ids to avoid duplicate launches
        self._running_tasks: set[int] = set()
        self._running_lock = threading.Lock()
        # 并发控制（并发子进程数量上限）
        self.max_concurrent = 4
        self._concurrency_sem = threading.Semaphore(self.max_concurrent)
        # 使用回调机制处理完成通知，无需额外 watcher 线程

    def dispatch_plan(self, items: list) -> str:
        """保存任务清单并把可并发执行的子任务交给 BackgroundManager。

        返回 TaskManager.list_all() 的字符串表示。
        """
        # 持久化（由 TaskManager 负责写文件）
        summary = self.tm.update(items)
        # 生成依赖图并保存为 DOT，返回给用户以展示
        try:
            dot = self.tm.dependency_graph_dot()
            ascii_graph = self.tm.dependency_ascii()
            dot_path = self.workdir / "tasks" / "dependency_graph.dot"
            dot_path.write_text(dot, encoding="utf-8")
            graph_info = f"Dependency graph (ASCII):\n{ascii_graph}\n\nDOT saved to: {dot_path.relative_to(self.workdir)}"
        except Exception as e:
            graph_info = f"(Failed to build dependency graph: {e})"

        # 试图启动任何已解锁且可运行的任务（受并发限制）
        try:
            self._maybe_launch_ready_tasks()
        except Exception:
            pass

        # 返回当前最新持久化清单（包含已标记为 in_progress 的项）与依赖图展示信息
        final_summary = self.tm.list_all()
        return final_summary + "\n\n" + graph_info
    # helper: launch a subagent in background for a given task item
    def _launch_subagent(self, item: dict) -> Optional[str]:
        """Compose prompt (inject predecessor outputs), increment attempts, and schedule a background subagent process.

        Returns bg task id or None.
        """
        tid = int(item.get("id"))
        prompt = item.get("text") or item.get("subject") or item.get("description") or ""

        # inject outputs from predecessors
        preds = item.get("blockedBy") or []
        injected_parts = []
        for pid in preds:
            parent = self.tm.get_task(int(pid))
            if parent:
                out = parent.get("result") or parent.get("output") or ""
                if out:
                    injected_parts.append(f"# {pid} output:\n{out}\n")

        if injected_parts:
            prompt_injected = "\n\n".join(["Previous task outputs:"] + injected_parts + ["Original prompt:\n" + prompt])
        else:
            prompt_injected = prompt

        # increment attempt count
        try:
            attempts = self.tm.increment_attempts(tid)
        except Exception:
            attempts = 1

        # If prompt is a direct background command (prefix 'bg:'), execute via BackgroundManager
        timeout = int(item.get("timeout", 300))

        if isinstance(prompt_injected, str) and prompt_injected.startswith("bg:"):
            body = prompt_injected[3:]
            if body.strip() == "ls":
                if sys.platform.startswith("win"):
                    cmd = ["cmd", "/c", "dir"]
                else:
                    cmd = ["ls", "-la"]
            elif body.startswith("py:"):
                py_code = body[3:]
                cmd = [sys.executable, "-c", py_code]
            else:
                if sys.platform.startswith("win"):
                    cmd = ["cmd", "/c", body]
                else:
                    cmd = ["/bin/sh", "-c", body]

            # 已在上层确保并发许可：在调用此方法前会先获取信号量
            # 使用回调将结果写入 taskManager 并释放信号量
            def _cb(bgid, status, result, _tid=tid):
                # callback: remove from running set, process result, release semaphore
                try:
                    with self._running_lock:
                        try:
                            self._running_tasks.remove(_tid)
                        except KeyError:
                            pass
                    self._on_bg_done(_tid, status, result, bgid)
                finally:
                    try:
                        self._concurrency_sem.release()
                    except Exception:
                        pass

            try:
                _ret = self.bg.run(cmd, timeout=timeout, callback=_cb)
                try:
                    self.tm.set_status(tid, "in_progress")
                except Exception:
                    pass
                with self._running_lock:
                    self._running_tasks.add(tid)
                return _ret
            except Exception:
                try:
                    self._concurrency_sem.release()
                except Exception:
                    pass
                return None

        # otherwise run a child subagent process (ModelScheduler -> Tools.run_subagent)
        strategy_name = self.subagent_strategy.__name__ if hasattr(self.subagent_strategy, "__name__") else "DeepSeekStrategy"
        cmd = [
            sys.executable,
            "-c",
            (
                f"from model_scheduler import ModelScheduler;"
                f"from model_strategies import {strategy_name};"
                f"from tools import Tools;"
                f"sched=ModelScheduler(); sched.set_strategy({strategy_name}());"
                f"print(Tools.run_subagent({repr(prompt_injected)}, sched))"
            ),
        ]

        def _cb2(bgid, status, result, _tid=tid):
            try:
                with self._running_lock:
                    try:
                        self._running_tasks.remove(_tid)
                    except KeyError:
                        pass
                self._on_bg_done(_tid, status, result, bgid)
            finally:
                try:
                    self._concurrency_sem.release()
                except Exception:
                    pass

        try:
            _ret = self.bg.run(cmd, timeout=timeout, callback=_cb2)
            try:
                self.tm.set_status(tid, "in_progress")
            except Exception:
                pass
            with self._running_lock:
                self._running_tasks.add(tid)
            return _ret
        except Exception:
            try:
                self._concurrency_sem.release()
            except Exception:
                pass
            return None

    # (旧的 watcher/轮询逻辑已移除，使用 BackgroundManager 的回调机制来接收完成通知)

    def _on_bg_done(self, tid: int, status, result: str, bgid: str | None = None):
        """统一在子任务回调中处理结果：写日志、设置状态、释放资源并尝试启动下一个任务。"""
        # status may be TaskStatus enum or string
        status_name = status.name if hasattr(status, "name") else str(status)

        # Ensure running set cleaned up (callback normally does this, but be defensive)
        try:
            with self._running_lock:
                try:
                    self._running_tasks.remove(tid)
                except KeyError:
                    pass
        except Exception:
            pass

        # 保存完整日志到文件
        try:
            self.tm.save_log(tid, result)
        except Exception:
            pass

        # 决定任务最终状态（兼容旧逻辑）
        try:
            if status_name == "COMPLETED":
                self.tm.set_status(tid, "completed", result)
            elif status_name in ("TIMEOUT", "ERROR", "CANCELED"):
                task = self.tm.get_task(tid)
                attempts = int(task.get("attempts", 0)) if task else 0
                max_attempts = int(task.get("max_attempts", 3)) if task else 3
                if attempts < max_attempts:
                    # allow retry
                    self.tm.set_status(tid, "pending", result)
                else:
                    self.tm.set_status(tid, "failed", result)
            else:
                # 默认当成 completed
                self.tm.set_status(tid, "completed", result)
        except Exception:
            pass

        # 任务完成后，尝试启动任何已解锁的任务
        try:
            self._maybe_launch_ready_tasks()
        except Exception:
            pass

    def _maybe_launch_ready_tasks(self):
        # 加载所有任务并启动尚未开始且无依赖的任务
        tasks = self.tm._load_all()
        for t in tasks:
            tid = int(t.get("id"))
            with self._running_lock:
                if tid in self._running_tasks:
                    continue
            status = t.get("status", "pending")
            if status in ("completed", "in_progress"):
                continue
            blocked = t.get("blockedBy") or []
            if blocked:
                continue
            # 若正在运行（信号量用完时，in_progress 会被设置），跳过
            # 我们用状态判断覆盖 bg_map 的需要
            if status == "in_progress":
                continue
            prompt = t.get("subject") or t.get("text") or t.get("description") or ""
            if not prompt:
                continue
            # 尝试获取并发许可；若未获得，保留为 pending
            got = self._concurrency_sem.acquire(blocking=False)
            if not got:
                continue

            # 若获得许可则启动任务（_launch_subagent 内部会在回调中释放信号量）
            try:
                self._launch_subagent(t)
            except Exception:
                try:
                    self._concurrency_sem.release()
                except Exception:
                    pass

    def wait_for_completion(self, poll_interval: float = 1.0, timeout: float | None = None, show_progress: bool = True) -> str:
        """等待当前所有任务完成，返回汇总结果。

        poll_interval: 轮询间隔（秒）
        timeout: 总超时（秒），为 None 则无限等待
        show_progress: 是否输出点状进度提示
        """
        start = time.time()
        tasks = []
        last_done = -1
        try:
            while True:
                tasks = self.tm._load_all()
                total = len(tasks)
                done = sum(1 for t in tasks if t.get("status") == "completed")

                if show_progress and done != last_done:
                    print(f"Progress: {done}/{total} tasks completed")
                    last_done = done

                if total == 0:
                    # nothing to wait for
                    return "No tasks."

                if done == total:
                    break

                if timeout is not None and (time.time() - start) > timeout:
                    return f"Timeout after {timeout}s. Completed: {done}/{total}.\n\n" + self.tm.list_all()

                try:
                    time.sleep(poll_interval)
                except KeyboardInterrupt:
                    return f"Interrupted by user. Partial results: {done}/{total} completed.\n\n" + self.tm.list_all()
        except KeyboardInterrupt:
            return f"Interrupted by user. Partial results: {last_done}/{len(tasks)} completed.\n\n" + self.tm.list_all()

        # 完成后生成结果报告（包含每个任务的输出摘录）
        final_summary = self.tm.list_all()
        details = []
        for t in tasks:
            out = t.get("result") or t.get("output") or ""
            if out:
                details.append(f"Task {t['id']} output:\n{out}")

        if details:
            return final_summary + "\n\n" + "\n\n".join(details)
        return final_summary

    def wait_for_completion_stream(self, poll_interval: float = 1.0, timeout: float | None = None):
        """流式生成任务状态快照。当清单或完成数发生变化时 yield 一次字符串。

        - 每次 yield 是 `TaskManager.list_all()` 或超时/中断信息。
        - 在完成后 yield 最终汇总并返回。
        """
        start = time.time()
        last_snapshot = None
        # pre-check: if there are no tasks, immediately yield and return
        tasks = self.tm._load_all()
        total = len(tasks)
        if total == 0:
            yield "No tasks."
            return

        try:
            while True:
                tasks = self.tm._load_all()
                total = len(tasks)
                done = sum(1 for t in tasks if t.get("status") == "completed")

                snapshot = self.tm.list_all()
                # 当快照变化或初次出现时，流式输出
                if snapshot != last_snapshot:
                    yield snapshot
                    last_snapshot = snapshot

                if done == total:
                    # final outputs
                    final = self.tm.list_all()
                    details = []
                    for t in tasks:
                        out = t.get("result") or t.get("output") or ""
                        if out:
                            details.append(f"Task {t['id']} output:\n{out}")
                    if details:
                        yield final + "\n\n" + "\n\n".join(details)
                    else:
                        yield final
                    return

                if timeout is not None and (time.time() - start) > timeout:
                    yield f"Timeout after {timeout}s. Completed: {done}/{total}.\n\n" + self.tm.list_all()
                    return

                try:
                    time.sleep(poll_interval)
                except KeyboardInterrupt:
                    yield f"Interrupted by user. Partial results: {done}/{total} completed.\n\n" + self.tm.list_all()
                    return
        except Exception:
            yield "Error while streaming task status."