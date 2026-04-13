#!/usr/bin/env python3
"""
L15_background_tasks.py — 后台执行与通知队列
=============================================

本课目标：
  - 理解"阻塞等待"与"后台执行"的区别
  - 掌握用线程实现非阻塞命令执行
  - 理解通知队列如何把后台结果注入 Agent 循环

★ 本课新增（对比 L14）：
  1. BackgroundManager：在独立线程中执行命令，立即返回 task_id
  2. 通知队列（notification queue）：后台任务完成后推送结果
  3. 主循环在每次 LLM 调用前"排干"通知队列，注入结果

执行模式对比：
  ┌─────────────────────┬──────────────────────────────────────┐
  │ bash（阻塞）        │ background_run（非阻塞）             │
  ├─────────────────────┼──────────────────────────────────────┤
  │ 模型等待结果        │ 模型立即得到 task_id，继续其他工作   │
  │ 适合快速命令        │ 适合 pip install、编译、测试等       │
  │ 超时：30 秒         │ 超时：300 秒                         │
  └─────────────────────┴──────────────────────────────────────┘

时序图：
    Agent ──[spawn A]──[spawn B]──[其他工作]──
               │             │
               ↓             ↓
            [A 运行]      [B 运行]      （并行）
               │             │
               └── 通知队列 ──┘ → [结果在下一轮 LLM 调用前注入]

关键洞察："发射后不管——Agent 不需要等命令执行完。"
"""

import locale
import os
import platform
import subprocess
import threading
import uuid
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

WORKDIR = Path.cwd()
client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]

_os_hint = (
    "\n在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），"
    "避免使用仅 Linux 支持的命令（如 ls、cat）。"
    "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'（后者只搜当前层）。"
    if platform.system() == "Windows"
    else ""
)

SYSTEM = (
    f"你是一个编程助手，工作目录是 {WORKDIR}。"
    f"用户操作系统：{platform.system()} {platform.release()}。"
    "对于耗时较长的命令（如安装包、运行测试），使用 background_run 在后台执行，"
    "然后继续做其他工作，等通知到来再处理结果。"
    + _os_hint
)


# ── ★ BackgroundManager：线程执行 + 通知队列 ─────────────────────────────
class BackgroundManager:
    """
    在独立 daemon 线程中运行 shell 命令。
    执行完成后将结果推入通知队列（_notification_queue）。
    主循环在每次 LLM 调用前"排干"队列，把完成通知注入对话。
    """

    def __init__(self):
        self.tasks: dict = {}            # task_id → {status, result, command}
        self._notification_queue: list = []
        self._lock = threading.Lock()

    def run(self, command: str) -> str:
        """启动后台线程，立即返回 task_id（不等待执行完成）。"""
        task_id = str(uuid.uuid4())[:8]
        self.tasks[task_id] = {"status": "running", "result": None, "command": command}
        thread = threading.Thread(
            target=self._execute, args=(task_id, command), daemon=True
        )
        thread.start()
        return f"后台任务 {task_id} 已启动：{command[:80]}"

    def _execute(self, task_id: str, command: str):
        """线程执行体：运行命令，把结果推入通知队列。"""
        try:
            r = subprocess.run(
                command, shell=True, cwd=WORKDIR,
                capture_output=True, timeout=300,
            )
            enc = locale.getpreferredencoding(False) or "utf-8"
            stdout = r.stdout.decode(enc, errors="replace") if r.stdout else ""
            stderr = r.stderr.decode(enc, errors="replace") if r.stderr else ""
            output = (stdout + stderr).strip()[:50000]
            status = "completed"
        except subprocess.TimeoutExpired:
            output = "错误：超时（300秒）"
            status = "timeout"
        except Exception as e:
            output = f"错误：{e}"
            status = "error"

        self.tasks[task_id]["status"] = status
        self.tasks[task_id]["result"] = output or "(无输出)"

        # 推入通知队列
        with self._lock:
            self._notification_queue.append({
                "task_id": task_id,
                "status": status,
                "command": command[:80],
                "result": (output or "(无输出)")[:500],
            })

    def check(self, task_id: str = None) -> str:
        """查看单个任务状态，或列出所有任务。"""
        if task_id:
            t = self.tasks.get(task_id)
            if not t:
                return f"错误：未知任务 {task_id}"
            result_preview = t.get("result") or "(运行中)"
            return f"[{t['status']}] {t['command'][:60]}\n{result_preview}"
        lines = []
        for tid, t in self.tasks.items():
            lines.append(f"{tid}: [{t['status']}] {t['command'][:60]}")
        return "\n".join(lines) if lines else "暂无后台任务。"

    def drain_notifications(self) -> list:
        """取出并清空通知队列，返回所有待处理通知。"""
        with self._lock:
            notifs = list(self._notification_queue)
            self._notification_queue.clear()
        return notifs


BG = BackgroundManager()


# ── 工具实现 ──────────────────────────────────────────────────────────────

def safe_path(p: str) -> Path:
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
        raise ValueError(f"路径越界，禁止访问工作目录之外：{p}")
    return path


def run_bash(command: str) -> str:
    """同步（阻塞）执行命令，适合快速操作。"""
    dangerous = ["rm -rf /", "format c:", "del /f /s /q c:\\"]
    if any(d in command.lower() for d in dangerous):
        return "错误：危险命令已拦截"
    try:
        r = subprocess.run(command, shell=True, cwd=WORKDIR,
                           capture_output=True, timeout=30)
        enc = locale.getpreferredencoding(False) or "utf-8"
        stdout = r.stdout.decode(enc, errors="replace") if r.stdout else ""
        stderr = r.stderr.decode(enc, errors="replace") if r.stderr else ""
        out = (stdout + stderr).strip()
        return out[:10000] if out else "(无输出)"
    except subprocess.TimeoutExpired:
        return "错误：命令超时（30秒）"
    except Exception as e:
        return f"错误：{e}"


def run_read(path: str, limit: int = None) -> str:
    try:
        lines = safe_path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        if limit and limit < len(lines):
            lines = lines[:limit] + [f"... (还有 {len(lines) - limit} 行)"]
        return "\n".join(lines)[:50000]
    except Exception as e:
        return f"错误：{e}"


def run_write(path: str, content: str) -> str:
    try:
        fp = safe_path(path)
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
        return f"已写入 {len(content)} 字符 → {path}"
    except Exception as e:
        return f"错误：{e}"


def run_edit(path: str, old_text: str, new_text: str) -> str:
    try:
        fp = safe_path(path)
        content = fp.read_text(encoding="utf-8", errors="replace")
        if old_text not in content:
            return f"错误：在 {path} 中找不到要替换的文字"
        fp.write_text(content.replace(old_text, new_text, 1), encoding="utf-8")
        return f"已编辑 {path}"
    except Exception as e:
        return f"错误：{e}"


TOOL_HANDLERS = {
    "bash":             lambda **kw: run_bash(kw["command"]),
    "read_file":        lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file":       lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file":        lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
    "background_run":   lambda **kw: BG.run(kw["command"]),
    "check_background": lambda **kw: BG.check(kw.get("task_id")),
}

TOOLS = [
    {
        "name": "bash",
        "description": "同步执行 shell 命令（阻塞，适合快速操作，超时 30 秒）。",
        "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
    },
    {
        "name": "read_file",
        "description": "读取文件内容。",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}},
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "将内容写入文件（整体覆盖）。",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "精确替换文件中的某段文字。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_text": {"type": "string"},
                "new_text": {"type": "string"},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
    {
        "name": "background_run",
        "description": "在后台线程中执行命令（非阻塞，超时 300 秒）。立即返回 task_id，结果通过通知队列送达。",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string", "description": "要后台执行的命令"}},
            "required": ["command"],
        },
    },
    {
        "name": "check_background",
        "description": "查看后台任务状态。不传 task_id 时列出所有任务。",
        "input_schema": {
            "type": "object",
            "properties": {"task_id": {"type": "string", "description": "任务 ID（可选）"}},
        },
    },
]


# ── ★ Agent 循环（含通知队列注入） ───────────────────────────────────────
def agent_loop(messages: list):
    while True:
        # ★ 每次 LLM 调用前，先排干通知队列
        notifs = BG.drain_notifications()
        if notifs:
            notif_text = "\n".join(
                f"[后台:{n['task_id']}] {n['status']}: {n['result']}" for n in notifs
            )
            messages.append({
                "role": "user",
                "content": f"<后台任务完成通知>\n{notif_text}\n</后台任务完成通知>",
            })
            messages.append({
                "role": "assistant",
                "content": "收到后台任务结果。",
            })

        response = client.messages.create(
            model=MODEL, system=SYSTEM, messages=messages,
            tools=TOOLS, max_tokens=8000,
        )
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            for block in response.content:
                if hasattr(block, "text"):
                    print(f"\n\033[32mAI >> \033[0m{block.text}")
            return

        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            handler = TOOL_HANDLERS.get(block.name)
            try:
                output = handler(**block.input) if handler else f"未知工具：{block.name}"
            except Exception as e:
                output = f"错误：{e}"
            # 后台任务用蓝色，阻塞命令用黄色
            color = "\033[34m" if block.name == "background_run" else "\033[33m"
            print(f"{color}[{block.name}]\033[0m {str(output)[:200]}")
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)})
        messages.append({"role": "user", "content": results})


if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("本节演示非阻塞后台执行。输入 q 退出。")
    print("建议输入：")
    print("  • 后台执行 'ping -n 5 www.baidu.com'，同时告诉我今天日期")
    print("  • 同时后台运行两个命令，然后查看结果")
    print("  • 查看所有后台任务状态")
    print()

    history: list = []
    while True:
        try:
            q = input("\033[36m你 >> \033[0m").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break
        if q.lower() in ("q", "quit", "exit", ""):
            print("再见！")
            break
        if q == "/bg":
            print(BG.check())
            continue
        history.append({"role": "user", "content": q})
        agent_loop(history)
        print()
