#!/usr/bin/env python3
"""
L18_autonomous_agents.py — 自主 Agent：任务看板 & 空闲循环
===========================================================

本课目标：
  - 理解"反应式 Agent"（等待指令）与"主动 Agent"（自主轮询任务）的区别
  - 掌握 WORK/IDLE 状态循环：无任务时暂停，有任务时自动认领
  - 学会身份重注入（identity re-injection）防止压缩后 Agent 忘记自身角色

★ 本课新增（对比 L17）：
  1. TaskBoard（JSON 任务看板）：任务跨轮次持久化，多 Agent 可共享
  2. WORK/IDLE 循环：Agent 自主轮询；没任务时调用 idle 工具暂停
  3. 身份块（identity block）：每次 auto_compact 后重新注入，防止角色漂移
  4. 认领机制（claim）：避免多 Agent 重复认领同一任务

自主循环示意：
    while running:
        tasks = scan_unclaimed_tasks()
        if tasks:
            claim_task(tasks[0])  → 状态: claimed
            [执行任务]
            complete_task(id)     → 状态: done
        else:
            idle(seconds=5)       → 暂停 5 秒再轮询

身份重注入防止角色漂移：
    压缩前：[系统] 你是 Alice，专长后端开发...
    压缩后：[系统] 你是 Alice，专长后端开发...  ← 重新注入，不丢失

关键洞察："自主 Agent = 不需要人发号施令，自己找活干，做完再找下一件事。"
"""

import json
import locale
import os
import platform
import subprocess
import time
import uuid
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

WORKDIR = Path.cwd()
BOARD_DIR = WORKDIR / ".taskboard"
client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]

_os_hint = (
    "\n在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），"
    "避免使用仅 Linux 支持的命令（如 ls、cat）。"
    "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'。"
    if platform.system() == "Windows"
    else ""
)

# ── ★ TaskBoard：多 Agent 共享任务看板 ───────────────────────────────────
class TaskBoard:
    """
    任务存储在 .taskboard/<id>.json，每个文件一条任务。
    status 字段：unclaimed → claimed → done / failed
    
    设计要点：
    - 每个任务文件独立，避免并发写冲突
    - claimed_by 字段记录认领的 Agent 名称
    """

    def __init__(self, board_dir: Path):
        self._dir = board_dir
        self._dir.mkdir(parents=True, exist_ok=True)

    def add(self, title: str, description: str = "", priority: int = 1) -> str:
        """添加新任务，返回 task_id。"""
        tid = str(uuid.uuid4())[:8]
        task = {
            "id": tid, "title": title, "description": description,
            "priority": priority, "status": "unclaimed",
            "claimed_by": None, "result": None,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        (self._dir / f"{tid}.json").write_text(
            json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return f"任务已添加：[{tid}] {title}"

    def _load(self, tid: str) -> dict | None:
        fp = self._dir / f"{tid}.json"
        if not fp.exists():
            return None
        try:
            return json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _save(self, task: dict):
        (self._dir / f"{task['id']}.json").write_text(
            json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def scan_unclaimed(self) -> list:
        """返回所有 unclaimed 任务，按 priority 降序。"""
        tasks = []
        for fp in self._dir.glob("*.json"):
            try:
                t = json.loads(fp.read_text(encoding="utf-8"))
                if t.get("status") == "unclaimed":
                    tasks.append(t)
            except Exception:
                pass
        tasks.sort(key=lambda t: -t.get("priority", 1))
        return tasks

    def claim(self, tid: str, agent_name: str) -> str:
        """认领任务（原子性：仅 unclaimed 可认领）。"""
        task = self._load(tid)
        if not task:
            return f"错误：未知任务 {tid}"
        if task["status"] != "unclaimed":
            return f"任务 {tid} 当前状态 '{task['status']}'，无法认领"
        task["status"] = "claimed"
        task["claimed_by"] = agent_name
        self._save(task)
        return f"已认领任务 [{tid}]：{task['title']}"

    def complete(self, tid: str, result: str = "") -> str:
        task = self._load(tid)
        if not task:
            return f"错误：未知任务 {tid}"
        task["status"] = "done"
        task["result"] = result
        self._save(task)
        return f"任务 [{tid}] 已完成。"

    def fail(self, tid: str, reason: str = "") -> str:
        task = self._load(tid)
        if not task:
            return f"错误：未知任务 {tid}"
        task["status"] = "failed"
        task["result"] = reason
        self._save(task)
        return f"任务 [{tid}] 失败：{reason}"

    def list_all(self) -> str:
        tasks = []
        for fp in sorted(self._dir.glob("*.json")):
            try:
                t = json.loads(fp.read_text(encoding="utf-8"))
                agent = f" @{t['claimed_by']}" if t.get("claimed_by") else ""
                result_preview = f"\n      结果：{str(t.get('result',''))[:80]}" if t.get("result") else ""
                tasks.append(f"  [{t['id']}][{t['status']}]{agent} P{t.get('priority',1)} {t['title']}{result_preview}")
            except Exception:
                pass
        return "\n".join(tasks) if tasks else "  （看板为空）"

    def get(self, tid: str) -> str:
        task = self._load(tid)
        if not task:
            return f"未知任务 {tid}"
        return json.dumps(task, ensure_ascii=False, indent=2)


BOARD = TaskBoard(BOARD_DIR)


# ── ★ 身份块（identity re-injection） ─────────────────────────────────────
def make_identity_block(agent_name: str, role: str) -> str:
    """
    生成身份块文本，在压缩后重新注入对话历史。
    防止 Agent 经过多轮压缩后"忘记"自己是谁。
    """
    return (
        f"[IDENTITY BLOCK — 不可修改]\n"
        f"你是 Agent '{agent_name}'。\n"
        f"专长：{role}\n"
        f"工作目录：{WORKDIR}\n"
        f"操作系统：{platform.system()} {platform.release()}\n"
        f"当前任务循环：WORK/IDLE 自主模式，自动认领任务看板上的任务。\n"
        "[END IDENTITY BLOCK]"
    )


# ── 工具实现 ──────────────────────────────────────────────────────────────

def safe_path(p: str) -> Path:
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
        raise ValueError(f"路径越界：{p}")
    return path


def _run_bash(command: str) -> str:
    dangerous = ["rm -rf /", "format c:", "del /f /s /q c:\\"]
    if any(d in command.lower() for d in dangerous):
        return "错误：危险命令已拦截"
    try:
        r = subprocess.run(command, shell=True, cwd=WORKDIR,
                           capture_output=True, timeout=60)
        enc = locale.getpreferredencoding(False) or "utf-8"
        stdout = r.stdout.decode(enc, errors="replace") if r.stdout else ""
        stderr = r.stderr.decode(enc, errors="replace") if r.stderr else ""
        return (stdout + stderr).strip()[:20000] or "(无输出)"
    except subprocess.TimeoutExpired:
        return "超时（60秒）"
    except Exception as e:
        return f"错误：{e}"


def _read_file(path: str, limit: int = None) -> str:
    try:
        lines = safe_path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        if limit:
            lines = lines[:limit]
        return "\n".join(lines)[:20000]
    except Exception as e:
        return f"错误：{e}"


def _write_file(path: str, content: str) -> str:
    try:
        fp = safe_path(path)
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
        return f"已写入 {path}"
    except Exception as e:
        return f"错误：{e}"


# idle 标志：Agent 调用时设置，主循环检测后真正 sleep
_idle_seconds: float = 0.0


def do_idle(seconds: float = 5.0) -> str:
    global _idle_seconds
    _idle_seconds = max(0.0, min(seconds, 60.0))
    return f"进入 IDLE 状态 {_idle_seconds:.0f} 秒。"


TOOL_HANDLERS = {
    "bash":                 lambda **kw: _run_bash(kw["command"]),
    "read_file":            lambda **kw: _read_file(kw["path"], kw.get("limit")),
    "write_file":           lambda **kw: _write_file(kw["path"], kw["content"]),
    "task_add":             lambda **kw: BOARD.add(kw["title"], kw.get("description", ""), kw.get("priority", 1)),
    "scan_unclaimed_tasks": lambda **kw: (
        "\n".join(f"[{t['id']}] P{t.get('priority',1)} {t['title']}: {t.get('description','')[:60]}"
                  for t in BOARD.scan_unclaimed())
        or "没有待认领的任务。"
    ),
    "claim_task":           lambda **kw: BOARD.claim(kw["task_id"], kw.get("agent_name", "agent")),
    "complete_task":        lambda **kw: BOARD.complete(kw["task_id"], kw.get("result", "")),
    "fail_task":            lambda **kw: BOARD.fail(kw["task_id"], kw.get("reason", "")),
    "get_task":             lambda **kw: BOARD.get(kw["task_id"]),
    "idle":                 lambda **kw: do_idle(kw.get("seconds", 5.0)),
}

TOOLS = [
    {
        "name": "bash",
        "description": "执行 shell 命令。",
        "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
    },
    {
        "name": "read_file",
        "description": "读取文件内容。",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["path"]},
    },
    {
        "name": "write_file",
        "description": "写入文件。",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]},
    },
    {
        "name": "task_add",
        "description": "向任务看板添加新任务。",
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "description": {"type": "string"},
                "priority": {"type": "integer", "description": "优先级 1-5，越大越优先"},
            },
            "required": ["title"],
        },
    },
    {
        "name": "scan_unclaimed_tasks",
        "description": "扫描任务看板，返回所有未认领的任务（按优先级排序）。",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "claim_task",
        "description": "认领一个未认领的任务。agent_name 是自己的名字。",
        "input_schema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "agent_name": {"type": "string"},
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "complete_task",
        "description": "标记任务为完成，可附上结果摘要。",
        "input_schema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}, "result": {"type": "string"}},
            "required": ["task_id"],
        },
    },
    {
        "name": "fail_task",
        "description": "标记任务为失败，附上失败原因。",
        "input_schema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}, "reason": {"type": "string"}},
            "required": ["task_id"],
        },
    },
    {
        "name": "get_task",
        "description": "获取单个任务的详情。",
        "input_schema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
    },
    {
        "name": "idle",
        "description": "没有待处理任务时调用。进入 IDLE 状态，等待 seconds 秒后继续轮询。",
        "input_schema": {
            "type": "object",
            "properties": {"seconds": {"type": "number", "description": "等待秒数（1-60）"}},
        },
    },
]


# ── ★ 自主 Agent 循环（WORK/IDLE） ────────────────────────────────────────
def autonomous_agent_loop(agent_name: str, role: str, max_turns: int = 20):
    """
    自主模式：Agent 持续运行，扫描任务、认领、执行，直到用户退出或达到最大轮次。
    每次压缩后会重新注入身份块，避免角色漂移。
    """
    global _idle_seconds

    identity = make_identity_block(agent_name, role)
    system = (
        f"{identity}\n\n"
        "行为规范：\n"
        "1. 用 scan_unclaimed_tasks 查找可做的任务\n"
        "2. 如果有任务，用 claim_task 认领优先级最高的任务，然后执行它\n"
        "3. 做完后 complete_task，再回到步骤 1\n"
        "4. 如果没有任务，调用 idle 工具稍作等待\n"
        "5. 永远不要停止循环，除非看板一直为空超过 3 次以上"
        + _os_hint
    )

    messages = [{"role": "user", "content": "开始自主任务循环。"}]
    turn = 0

    while turn < max_turns:
        turn += 1

        # 处理 idle 暂停
        if _idle_seconds > 0:
            print(f"\033[90m[IDLE {_idle_seconds:.0f}s...]\033[0m")
            time.sleep(_idle_seconds)
            _idle_seconds = 0.0
            messages.append({
                "role": "user",
                "content": "IDLE 结束，继续扫描任务看板。",
            })

        response = client.messages.create(
            model=MODEL, system=system, messages=messages,
            tools=TOOLS, max_tokens=4000,
        )
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            for block in response.content:
                if hasattr(block, "text"):
                    print(f"\033[32m[{agent_name}] \033[0m{block.text}")
            break

        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            handler = TOOL_HANDLERS.get(block.name)
            try:
                output = handler(**block.input) if handler else f"未知工具：{block.name}"
            except Exception as e:
                output = f"错误：{e}"
            color = "\033[34m" if block.name in ("idle", "scan_unclaimed_tasks") else "\033[33m"
            print(f"{color}[{agent_name}/{block.name}]\033[0m {str(output)[:150]}")
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)})
        messages.append({"role": "user", "content": results})

    print(f"\n[{agent_name}] 自主循环结束（{turn} 轮）")


# ── 交互式主程序 ──────────────────────────────────────────────────────────
def agent_loop(messages: list, system: str):
    """普通对话模式，用于演示添加任务、查看看板等。"""
    while True:
        response = client.messages.create(
            model=MODEL, system=system, messages=messages,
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
            print(f"\033[33m[{block.name}]\033[0m {str(output)[:200]}")
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)})
        messages.append({"role": "user", "content": results})


if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("本节演示自主 Agent（任务看板 + WORK/IDLE 循环）。")
    print("命令：q=退出  /board=看板  /auto=启动自主 Agent")
    print("建议输入：")
    print("  • 添加三个任务到看板：分析代码、生成报告、检查依赖")
    print("  • /board  (查看任务看板)")
    print("  • /auto   (启动自主 Agent 自动认领并完成任务)")
    print()

    MAIN_SYSTEM = (
        f"你是一个任务管理助手，工作目录 {WORKDIR}。"
        f"用户操作系统：{platform.system()} {platform.release()}。"
        "帮用户管理任务看板：添加任务、查看状态、监控执行情况。"
        + _os_hint
    )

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
        if q == "/board":
            print(BOARD.list_all())
            continue
        if q == "/auto":
            name = input("Agent 名字 (默认 alice): ").strip() or "alice"
            role = input("专长 (默认 全栈工程师): ").strip() or "全栈工程师"
            print(f"\n启动自主 Agent '{name}'，按 Ctrl+C 打断...\n")
            try:
                autonomous_agent_loop(name, role, max_turns=30)
            except KeyboardInterrupt:
                print(f"\n[{name}] 自主循环被用户打断")
            continue
        history.append({"role": "user", "content": q})
        agent_loop(history, MAIN_SYSTEM)
        print()
