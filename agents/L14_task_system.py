#!/usr/bin/env python3
"""
L14_task_system.py — 持久化任务系统
=====================================

本课目标：
  - 理解为什么"对话内"状态不够用
  - 掌握将任务持久化到文件系统的设计
  - 理解任务依赖图（blockedBy / blocks）的概念

★ 本课新增（对比 L10 的 TodoManager）：
  1. 任务持久化：每个任务是 .tasks/task_N.json 文件（上下文压缩后依然存在）
  2. 依赖图：任务 A 可以"阻塞"任务 B（B 必须等 A 完成后才能开始）
  3. 自动解阻：任务完成时，自动从其他任务的 blockedBy 列表中移除

L10 TodoManager vs L14 TaskManager：
  ┌───────────────┬──────────────────────┬──────────────────────┐
  │               │ L10 TodoManager      │ L14 TaskManager      │
  ├───────────────┼──────────────────────┼──────────────────────┤
  │ 存储位置      │ 内存（对话中）       │ .tasks/ JSON 文件    │
  │ 上下文压缩后  │ 丢失                 │ 保留                 │
  │ 依赖关系      │ 无                   │ blockedBy / blocks   │
  │ 跨会话        │ 不支持               │ 支持                 │
  └───────────────┴──────────────────────┴──────────────────────┘

任务文件示例（.tasks/task_1.json）：
    {
      "id": 1,
      "subject": "读取并理解代码结构",
      "description": "扫描所有 Python 文件",
      "status": "completed",
      "blockedBy": [],
      "blocks": [2],
      "owner": ""
    }

依赖图示例：
    [ 任务 1 完成 ] → 解锁 [ 任务 2 ] → 解锁 [ 任务 3 ]

状态流转：pending → in_progress → completed

关键洞察："对话之外的状态不会随上下文压缩而消失。"
"""

import json
import locale
import os
import platform
import subprocess
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

WORKDIR = Path.cwd()
client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]
TASKS_DIR = WORKDIR / ".tasks"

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
    "使用 task_create/task_update/task_list/task_get 工具规划和跟踪工作。"
    "开始任务时将状态改为 in_progress，完成时改为 completed。"
    + _os_hint
)


# ── ★ TaskManager：带依赖图的持久化任务管理器 ────────────────────────────
class TaskManager:
    """
    任务以 JSON 文件形式保存在 .tasks/ 目录。
    任务结构：{id, subject, description, status, blockedBy, blocks, owner}
    """

    def __init__(self, tasks_dir: Path):
        self.dir = tasks_dir
        self.dir.mkdir(exist_ok=True)
        self._next_id = self._max_id() + 1

    def _max_id(self) -> int:
        ids = [int(f.stem.split("_")[1]) for f in self.dir.glob("task_*.json") if "_" in f.stem]
        return max(ids) if ids else 0

    def _load(self, task_id: int) -> dict:
        path = self.dir / f"task_{task_id}.json"
        if not path.exists():
            raise ValueError(f"任务 #{task_id} 不存在")
        return json.loads(path.read_text(encoding="utf-8"))

    def _save(self, task: dict):
        path = self.dir / f"task_{task['id']}.json"
        path.write_text(json.dumps(task, indent=2, ensure_ascii=False), encoding="utf-8")

    def create(self, subject: str, description: str = "") -> str:
        """创建新任务，返回任务 JSON 字符串。"""
        task = {
            "id": self._next_id,
            "subject": subject,
            "description": description,
            "status": "pending",
            "blockedBy": [],
            "blocks": [],
            "owner": "",
        }
        self._save(task)
        self._next_id += 1
        return json.dumps(task, indent=2, ensure_ascii=False)

    def get(self, task_id: int) -> str:
        return json.dumps(self._load(task_id), indent=2, ensure_ascii=False)

    def update(self, task_id: int, status: str = None,
               add_blocked_by: list = None, add_blocks: list = None) -> str:
        """
        更新任务状态或依赖关系。
        任务完成时（status="completed"），自动从其他任务的 blockedBy 中移除。
        """
        task = self._load(task_id)
        if status:
            if status not in ("pending", "in_progress", "completed"):
                raise ValueError(f"无效状态：{status}")
            task["status"] = status
            # ★ 自动解阻：完成的任务从所有其他任务的 blockedBy 中移除
            if status == "completed":
                self._clear_dependency(task_id)
        if add_blocked_by:
            task["blockedBy"] = list(set(task["blockedBy"] + add_blocked_by))
        if add_blocks:
            task["blocks"] = list(set(task["blocks"] + add_blocks))
            # 双向绑定：同时更新被阻塞任务的 blockedBy
            for blocked_id in add_blocks:
                try:
                    blocked = self._load(blocked_id)
                    if task_id not in blocked["blockedBy"]:
                        blocked["blockedBy"].append(task_id)
                        self._save(blocked)
                except ValueError:
                    pass
        self._save(task)
        return json.dumps(task, indent=2, ensure_ascii=False)

    def _clear_dependency(self, completed_id: int):
        """从所有任务的 blockedBy 列表中移除已完成任务的 ID。"""
        for f in self.dir.glob("task_*.json"):
            task = json.loads(f.read_text(encoding="utf-8"))
            if completed_id in task.get("blockedBy", []):
                task["blockedBy"].remove(completed_id)
                self._save(task)

    def list_all(self) -> str:
        """列出所有任务，显示状态和阻塞关系。"""
        tasks = []
        for f in sorted(self.dir.glob("task_*.json")):
            tasks.append(json.loads(f.read_text(encoding="utf-8")))
        if not tasks:
            return "暂无任务。"
        lines = []
        for t in tasks:
            marker = {"pending": "[ ]", "in_progress": "[→]", "completed": "[✓]"}.get(t["status"], "[?]")
            blocked = f" ⛔被阻塞（等待：{t['blockedBy']}）" if t.get("blockedBy") else ""
            owner = f" @{t['owner']}" if t.get("owner") else ""
            lines.append(f"{marker} #{t['id']}: {t['subject']}{blocked}{owner}")
        done = sum(1 for t in tasks if t["status"] == "completed")
        lines.append(f"\n进度：{done}/{len(tasks)} 完成")
        return "\n".join(lines)


TASKS = TaskManager(TASKS_DIR)


# ── 工具实现 ──────────────────────────────────────────────────────────────

def safe_path(p: str) -> Path:
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
        raise ValueError(f"路径越界，禁止访问工作目录之外：{p}")
    return path


def run_bash(command: str) -> str:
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
    "bash":        lambda **kw: run_bash(kw["command"]),
    "read_file":   lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file":  lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file":   lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
    "task_create": lambda **kw: TASKS.create(kw["subject"], kw.get("description", "")),
    "task_update": lambda **kw: TASKS.update(
        kw["task_id"], kw.get("status"),
        kw.get("addBlockedBy"), kw.get("addBlocks"),
    ),
    "task_list":   lambda **kw: TASKS.list_all(),
    "task_get":    lambda **kw: TASKS.get(kw["task_id"]),
}

TOOLS = [
    {
        "name": "bash",
        "description": "在系统 shell 中执行命令。",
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
        "name": "task_create",
        "description": "创建新任务，返回任务详情。",
        "input_schema": {
            "type": "object",
            "properties": {
                "subject": {"type": "string", "description": "任务标题"},
                "description": {"type": "string", "description": "任务详细描述（可选）"},
            },
            "required": ["subject"],
        },
    },
    {
        "name": "task_update",
        "description": "更新任务状态或依赖关系。",
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer", "description": "任务 ID"},
                "status": {
                    "type": "string",
                    "enum": ["pending", "in_progress", "completed"],
                    "description": "新状态",
                },
                "addBlockedBy": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "添加阻塞此任务的任务 ID 列表",
                },
                "addBlocks": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "添加被此任务阻塞的任务 ID 列表",
                },
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "task_list",
        "description": "列出所有任务及状态。",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "task_get",
        "description": "按 ID 获取任务完整详情。",
        "input_schema": {
            "type": "object",
            "properties": {"task_id": {"type": "integer"}},
            "required": ["task_id"],
        },
    },
]


# ── Agent 循环 ────────────────────────────────────────────────────────────
def agent_loop(messages: list):
    while True:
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
            print(f"\033[33m[{block.name}]\033[0m {str(output)[:300]}")
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)})
        messages.append({"role": "user", "content": results})


if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print(f"任务目录：{TASKS_DIR}")
    existing = list(TASKS_DIR.glob("task_*.json")) if TASKS_DIR.exists() else []
    if existing:
        print(f"发现 {len(existing)} 个已有任务（上轮会话保留的）：")
        print(TASKS.list_all())
    print("本节演示持久化任务系统（带依赖图）。输入 q 退出。")
    print("建议输入：")
    print('  • 帮我把"分析代码→写文档→发布"分解为有依赖关系的任务')
    print("  • 列出当前所有任务")
    print("  • 把任务 1 标记为完成，看看阻塞关系如何变化")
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
        if q == "/tasks":
            print(TASKS.list_all())
            continue
        history.append({"role": "user", "content": q})
        agent_loop(history)
        print()
