#!/usr/bin/env python3
"""
L16_agent_teams.py — 多 Agent 团队协作
=======================================

本课目标：
  - 理解"Lead + Teammate"的主从 Agent 架构
  - 掌握基于 JSONL 收件箱的异步消息传递
  - 学会在独立线程中运行 Agent，使多个 Agent 并行工作

★ 本课新增（对比 L15）：
  1. MessageBus：为每个 Teammate 维护 JSONL 消息文件（收件箱）
  2. TeammateManager：管理 Teammate 配置，在独立线程中运行其 Agent 循环
  3. 8 个 Lead 工具：spawn_teammate / send_message / read_inbox / broadcast / 
     teammate_list / teammate_status / kick_teammate / team_bash

架构图：
    ┌─────────────────────────────────────────┐
    │             Lead Agent                  │
    │  tools: spawn | send | read | broadcast │
    └──────┬──────────────────────┬───────────┘
           │                      │
    [spawn + send]          [read_inbox]
           │                      │
    ┌──────▼──────┐        ┌──────▼──────┐
    │ Teammate A  │        │ Teammate B  │
    │ .jsonl 收件 │        │ .jsonl 收件 │
    │ 线程中运行  │        │ 线程中运行  │
    └─────────────┘        └─────────────┘

消息格式（JSONL）：
    {"from": "lead", "msg": "帮我分析 agents/ 目录的结构"}
    {"from": "teammate_frontend", "msg": "目录下有 L01-L16，共 16 个文件"}

关键洞察："Lead 不执行细节；它分派任务给专长 Teammate，异步收集结果。"
"""

import json
import locale
import os
import platform
import subprocess
import threading
import time
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

WORKDIR = Path.cwd()
TEAM_DIR = WORKDIR / ".team"       # 存放收件箱和配置

client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]

_os_hint = (
    "\n在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），"
    "避免使用仅 Linux 支持的命令（如 ls、cat）。"
    "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'。"
    if platform.system() == "Windows"
    else ""
)

LEAD_SYSTEM = (
    f"你是团队 Lead，工作目录 {WORKDIR}。"
    f"用户操作系统：{platform.system()} {platform.release()}。"
    "你的职责是协调 Agent 团队：分派任务、收集结果、整合汇报。"
    "不要自己执行繁重任务，把它们分给合适的 Teammate。"
    + _os_hint
)


# ── ★ MessageBus：JSONL 收件箱 ────────────────────────────────────────────
class MessageBus:
    """
    为每个 Teammate 维护一个 .team/<name>.jsonl 收件箱。
    - write(name, sender, msg)：追加一条消息（线程安全）
    - read_all(name)：读取所有消息（不清空）
    - drain(name)：读取并清空（原子替换文件）
    """

    def __init__(self, team_dir: Path):
        self._dir = team_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _inbox(self, name: str) -> Path:
        return self._dir / f"{name}.jsonl"

    def write(self, name: str, sender: str, msg: str):
        entry = json.dumps({"from": sender, "msg": msg}, ensure_ascii=False) + "\n"
        with self._lock:
            self._inbox(name).open("a", encoding="utf-8").write(entry)

    def read_all(self, name: str) -> list:
        fp = self._inbox(name)
        if not fp.exists():
            return []
        lines = fp.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return out

    def drain(self, name: str) -> list:
        msgs = self.read_all(name)
        with self._lock:
            fp = self._inbox(name)
            if fp.exists():
                fp.write_text("", encoding="utf-8")
        return msgs


BUS = MessageBus(TEAM_DIR)


# ── ★ TeammateManager：生命周期管理 + 线程循环 ───────────────────────────
class TeammateManager:
    """
    管理 Teammate 注册（config.json）和运行状态。
    每个 Teammate 在独立 daemon 线程中运行自己的 agent_loop。
    Teammate 的 Agent 功能相比 Lead 更简单：只有 bash + read/write_file。
    """

    CONFIG_FILE = TEAM_DIR / "config.json"

    def __init__(self):
        self._config: dict = {}         # name → {role, status, thread} 
        self._lock = threading.Lock()
        self._load_config()

    def _load_config(self):
        if self.CONFIG_FILE.exists():
            try:
                data = json.loads(self.CONFIG_FILE.read_text(encoding="utf-8"))
                for name, info in data.items():
                    self._config[name] = {
                        "role": info.get("role", ""),
                        "status": "idle",
                        "thread": None,
                    }
            except Exception:
                pass

    def _save_config(self):
        data = {name: {"role": info["role"]} for name, info in self._config.items()}
        self.CONFIG_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def spawn(self, name: str, role: str) -> str:
        with self._lock:
            if name in self._config:
                return f"Teammate '{name}' 已存在。"
            self._config[name] = {"role": role, "status": "idle", "thread": None}
            self._save_config()
        return f"已创建 Teammate '{name}'，角色：{role}"

    def list_all(self) -> str:
        lines = []
        with self._lock:
            for name, info in self._config.items():
                alive = (info.get("thread") is not None and 
                         info["thread"].is_alive())
                st = "运行中" if alive else info["status"]
                lines.append(f"  {name}: [{st}] {info['role'][:60]}")
        return "\n".join(lines) if lines else "  （无 Teammate）"

    def get_role(self, name: str) -> str | None:
        return self._config.get(name, {}).get("role")

    def kick(self, name: str) -> str:
        with self._lock:
            if name not in self._config:
                return f"错误：未知 Teammate '{name}'"
            del self._config[name]
            self._save_config()
        fp = TEAM_DIR / f"{name}.jsonl"
        if fp.exists():
            fp.unlink()
        return f"已移除 Teammate '{name}'"

    def run_task_in_thread(self, name: str, task: str) -> str:
        """在独立线程中让 Teammate 处理一条任务消息。"""
        if name not in self._config:
            return f"错误：未知 Teammate '{name}'"
        role = self._config[name]["role"]

        def loop():
            system = (
                f"你是 Agent 团队成员 '{name}'，专长：{role}。"
                f"工作目录：{WORKDIR}。"
                f"用户操作系统：{platform.system()} {platform.release()}。"
                "完成任务后，把结果直接输出（将由 Lead 读取收件箱获取）。"
                + _os_hint
            )
            msgs = [{"role": "user", "content": task}]
            resp = client.messages.create(
                model=MODEL, system=system, messages=msgs,
                tools=_TEAMMATE_TOOLS, max_tokens=4000,
            )
            # 收集工具调用（最多 4 轮）
            for _ in range(4):
                if resp.stop_reason != "tool_use":
                    break
                msgs.append({"role": "assistant", "content": resp.content})
                results = []
                for blk in resp.content:
                    if blk.type != "tool_use":
                        continue
                    handler = _TEAMMATE_HANDLERS.get(blk.name)
                    out = handler(**blk.input) if handler else f"未知工具：{blk.name}"
                    results.append({
                        "type": "tool_result", "tool_use_id": blk.id,
                        "content": str(out),
                    })
                msgs.append({"role": "user", "content": results})
                resp = client.messages.create(
                    model=MODEL, system=system, messages=msgs,
                    tools=_TEAMMATE_TOOLS, max_tokens=4000,
                )

            # 把最终回复写入收件箱
            for blk in resp.content:
                if hasattr(blk, "text") and blk.text:
                    BUS.write(name, name, blk.text)

        t = threading.Thread(target=loop, daemon=True)
        with self._lock:
            self._config[name]["thread"] = t
            self._config[name]["status"] = "running"
        t.start()
        return f"已向 Teammate '{name}' 发派任务（线程中异步执行）。"


TEAM = TeammateManager()


# ── Teammate 可用的基础工具集 ─────────────────────────────────────────────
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


_TEAMMATE_HANDLERS = {
    "bash":       lambda **kw: _run_bash(kw["command"]),
    "read_file":  lambda **kw: _read_file(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: _write_file(kw["path"], kw["content"]),
}

_TEAMMATE_TOOLS = [
    {
        "name": "bash",
        "description": "执行 shell 命令（超时60秒）。",
        "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
    },
    {
        "name": "read_file",
        "description": "读取文件。",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}},
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "写入文件。",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        },
    },
]


# ── Lead 工具实现 ──────────────────────────────────────────────────────────

def lead_spawn(name: str, role: str) -> str:
    return TEAM.spawn(name, role)


def lead_send_message(name: str, msg: str) -> str:
    if TEAM.get_role(name) is None:
        return f"错误：未知 Teammate '{name}'，请先用 spawn_teammate 创建。"
    # 发消息并让 Teammate 处理（在线程中）
    BUS.write(name, "lead", msg)
    TEAM.run_task_in_thread(name, msg)
    return f"已向 '{name}' 发送消息并启动处理线程。"


def lead_read_inbox(name: str, drain: bool = False) -> str:
    if drain:
        msgs = BUS.drain(name)
    else:
        msgs = BUS.read_all(name)
    if not msgs:
        return f"'{name}' 的收件箱为空。"
    lines = [f"[from:{m.get('from','?')}] {m.get('msg','')}" for m in msgs]
    return "\n".join(lines)


def lead_broadcast(msg: str) -> str:
    results = []
    for name in list(TEAM._config.keys()):
        results.append(lead_send_message(name, msg))
    return "\n".join(results) if results else "没有 Teammate 可广播。"


def lead_list() -> str:
    return "当前团队成员：\n" + TEAM.list_all()


def lead_status(name: str) -> str:
    info = TEAM._config.get(name)
    if not info:
        return f"未知 Teammate '{name}'"
    alive = info.get("thread") is not None and info["thread"].is_alive()
    st = "运行中" if alive else info["status"]
    return f"{name}: [{st}] {info['role']}"


def lead_kick(name: str) -> str:
    return TEAM.kick(name)


def lead_bash(command: str) -> str:
    return _run_bash(command)


LEAD_HANDLERS = {
    "spawn_teammate":   lambda **kw: lead_spawn(kw["name"], kw["role"]),
    "send_message":     lambda **kw: lead_send_message(kw["name"], kw["msg"]),
    "read_inbox":       lambda **kw: lead_read_inbox(kw["name"], kw.get("drain", False)),
    "broadcast":        lambda **kw: lead_broadcast(kw["msg"]),
    "teammate_list":    lambda **kw: lead_list(),
    "teammate_status":  lambda **kw: lead_status(kw["name"]),
    "kick_teammate":    lambda **kw: lead_kick(kw["name"]),
    "team_bash":        lambda **kw: lead_bash(kw["command"]),
}

LEAD_TOOLS = [
    {
        "name": "spawn_teammate",
        "description": "创建一个新的 Teammate Agent。",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Teammate 唯一标识符（英文）"},
                "role": {"type": "string", "description": "这个 Teammate 的专长/角色描述"},
            },
            "required": ["name", "role"],
        },
    },
    {
        "name": "send_message",
        "description": "向指定 Teammate 发送消息并让其异步处理（结果写入其收件箱）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "msg": {"type": "string", "description": "任务描述或消息内容"},
            },
            "required": ["name", "msg"],
        },
    },
    {
        "name": "read_inbox",
        "description": "读取 Teammate 的收件箱消息。drain=true 时读取后清空。",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "drain": {"type": "boolean", "description": "读取后是否清空收件箱"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "broadcast",
        "description": "向所有 Teammate 广播同一条消息。",
        "input_schema": {
            "type": "object",
            "properties": {"msg": {"type": "string"}},
            "required": ["msg"],
        },
    },
    {
        "name": "teammate_list",
        "description": "列出所有 Teammate 及其状态。",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "teammate_status",
        "description": "查看单个 Teammate 的状态。",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "kick_teammate",
        "description": "移除 Teammate（删除其配置和收件箱）。",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "team_bash",
        "description": "Lead 自己执行 shell 命令（不分派给 Teammate）。",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
]


# ── Lead Agent 循环 ───────────────────────────────────────────────────────
def agent_loop(messages: list):
    while True:
        response = client.messages.create(
            model=MODEL, system=LEAD_SYSTEM, messages=messages,
            tools=LEAD_TOOLS, max_tokens=8000,
        )
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            for block in response.content:
                if hasattr(block, "text"):
                    print(f"\n\033[32mLead >> \033[0m{block.text}")
            return

        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            handler = LEAD_HANDLERS.get(block.name)
            try:
                output = handler(**block.input) if handler else f"未知工具：{block.name}"
            except Exception as e:
                output = f"错误：{e}"
            print(f"\033[33m[{block.name}]\033[0m {str(output)[:200]}")
            results.append({
                "type": "tool_result", "tool_use_id": block.id,
                "content": str(output),
            })
        messages.append({"role": "user", "content": results})


if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("本节演示 Lead + Teammate 多 Agent 协作。输入 q 退出。")
    print("建议输入：")
    print("  • 创建一个叫 code_reviewer 的 Teammate，专长是代码评审")
    print("  • 让 code_reviewer 分析 agents/ 目录，然后读取它的回复")
    print("  • 列出所有团队成员")
    print("  • /team  (查看成员列表)")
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
        if q == "/team":
            print(TEAM.list_all())
            continue
        history.append({"role": "user", "content": q})
        agent_loop(history)
        print()
