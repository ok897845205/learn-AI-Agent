#!/usr/bin/env python3
"""
L17_team_protocols.py — 团队协议：关机握手 & 计划审批
=====================================================

本课目标：
  - 理解多 Agent 系统为什么需要协议（不只是消息）
  - 掌握有限状态机（FSM）实现关机握手协议
  - 学会"计划审批"流程：提案→审批→执行

★ 本课新增（对比 L16）：
  1. 关机协议（ShutdownFSM）：Lead 广播 shutdown_requested →
     各 Teammate 回复 shutdown_ready → Lead 收齐后广播 shutdown_ok
  2. 计划审批（PlanReview）：Teammate 提议计划 → Lead 审批 →
     Teammate 收到 approved/rejected 后才执行
  3. request_id 关联：区分"这条 approved 是回应哪个 plan_request"

协议状态机（关机）：
    IDLE ──[shutdown_requested]──→ WAITING ──[全部 ready]──→ SHUTDOWN
                                       │
                               [某个超时]──→ FORCE_SHUTDOWN

计划审批流程：
    Teammate ──[plan_request: request_id=XYZ]──→ Lead inbox
    Lead ──[plan_approved/rejected: request_id=XYZ]──→ Teammate inbox
    Teammate 读到 XYZ 的审批结果后才执行

关键洞察："协议 = 约定好的消息格式 + 状态转换规则。没有协议的团队只是一群各自为政的 Agent。"
"""

import json
import locale
import os
import platform
import subprocess
import threading
import time
import uuid
from pathlib import Path
from enum import Enum, auto

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

WORKDIR = Path.cwd()
TEAM_DIR = WORKDIR / ".team17"
client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]

_os_hint = (
    "\n在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），"
    "避免使用仅 Linux 支持的命令（如 ls、cat）。"
    "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'。"
    if platform.system() == "Windows"
    else ""
)


# ── ★ 关机协议 FSM ─────────────────────────────────────────────────────────
class ShutdownState(Enum):
    IDLE = auto()
    WAITING = auto()        # 等待所有 Teammate 确认
    SHUTDOWN = auto()       # 已完成
    FORCE_SHUTDOWN = auto() # 超时强制关机


class ShutdownFSM:
    """
    有限状态机，管理多 Agent 关机握手过程。
    
    协议步骤：
    1. Lead 调用 initiate() → 广播 shutdown_requested
    2. 每个 Teammate 收到消息后，应回复 handle_ready(name)
    3. 所有 Teammate 就绪后，状态变 SHUTDOWN，Lead 可安全停止
    4. 超过 timeout 秒未收齐，进入 FORCE_SHUTDOWN
    """

    def __init__(self, teammates: list, timeout: float = 30.0):
        self.teammates = set(teammates)
        self.ready: set = set()
        self.state = ShutdownState.IDLE
        self._deadline: float = 0.0
        self._timeout = timeout

    def initiate(self) -> str:
        """Lead 发起关机协议。"""
        if self.state != ShutdownState.IDLE:
            return f"已在关机流程中，当前状态：{self.state.name}"
        self.state = ShutdownState.WAITING
        self.ready.clear()
        self._deadline = time.time() + self._timeout
        return f"关机协议已启动，等待 {len(self.teammates)} 个 Teammate 确认：{list(self.teammates)}"

    def handle_ready(self, name: str) -> str:
        """Teammate 发来 shutdown_ready 信号。"""
        if self.state != ShutdownState.WAITING:
            return f"当前状态 {self.state.name}，忽略 {name} 的 ready 信号"
        if name not in self.teammates:
            return f"未知 Teammate {name}"
        self.ready.add(name)
        missing = self.teammates - self.ready
        if not missing:
            self.state = ShutdownState.SHUTDOWN
            return f"所有 Teammate 已确认，关机协议完成！状态：SHUTDOWN"
        return f"{name} 已就绪。还在等待：{list(missing)}"

    def tick(self) -> str:
        """检查是否超时，应在主循环中定期调用。"""
        if self.state == ShutdownState.WAITING and time.time() > self._deadline:
            missing = list(self.teammates - self.ready)
            self.state = ShutdownState.FORCE_SHUTDOWN
            return f"超时！强制关机。未响应的 Teammate：{missing}"
        return f"状态：{self.state.name}"

    def status(self) -> str:
        return (
            f"关机FSM 状态：{self.state.name}\n"
            f"  已就绪：{list(self.ready)}\n"
            f"  等待中：{list(self.teammates - self.ready)}"
        )


# ── ★ 计划审批协议 ──────────────────────────────────────────────────────────
class PlanReview:
    """
    Teammate 提交计划请求，Lead 审批后才能执行。
    使用 request_id 关联请求与审批结果。
    
    流程：
      1. Teammate 调用 submit(name, plan) → 返回 request_id
      2. Lead 调用 list_pending() 查看待审批
      3. Lead 调用 approve(request_id) 或 reject(request_id, reason)
      4. Teammate 调用 check(request_id) → "approved" / "rejected: reason" / "pending"
    """

    def __init__(self):
        self._requests: dict = {}   # request_id → {name, plan, status, reason}

    def submit(self, name: str, plan: str) -> str:
        rid = str(uuid.uuid4())[:8]
        self._requests[rid] = {
            "name": name, "plan": plan,
            "status": "pending", "reason": "",
        }
        return f"计划请求已提交，request_id={rid}，等待 Lead 审批。"

    def list_pending(self) -> str:
        pending = [(rid, r) for rid, r in self._requests.items()
                   if r["status"] == "pending"]
        if not pending:
            return "没有待审批的计划请求。"
        lines = [f"  [{rid}] {r['name']}: {r['plan'][:80]}" for rid, r in pending]
        return "待审批计划：\n" + "\n".join(lines)

    def approve(self, request_id: str) -> str:
        r = self._requests.get(request_id)
        if not r:
            return f"未知 request_id：{request_id}"
        r["status"] = "approved"
        return f"[{request_id}] 已审批通过。"

    def reject(self, request_id: str, reason: str = "不符合规范") -> str:
        r = self._requests.get(request_id)
        if not r:
            return f"未知 request_id：{request_id}"
        r["status"] = "rejected"
        r["reason"] = reason
        return f"[{request_id}] 已拒绝：{reason}"

    def check(self, request_id: str) -> str:
        r = self._requests.get(request_id)
        if not r:
            return f"未知 request_id：{request_id}"
        if r["status"] == "approved":
            return f"approved: 可以执行计划 '{r['plan'][:60]}'"
        if r["status"] == "rejected":
            return f"rejected: {r['reason']}"
        return f"pending: 等待 Lead 审批 '{r['plan'][:60]}'"


# ── MessageBus（简化版，复用 L16 设计）────────────────────────────────────
class MessageBus:
    def __init__(self, team_dir: Path):
        self._dir = team_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _inbox(self, name: str) -> Path:
        return self._dir / f"{name}.jsonl"

    def write(self, name: str, sender: str, msg: str):
        entry = json.dumps({"from": sender, "msg": msg}, ensure_ascii=False) + "\n"
        with self._lock:
            with self._inbox(name).open("a", encoding="utf-8") as f:
                f.write(entry)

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
PLAN_REVIEW = PlanReview()

# 演示用：预注册两个 Teammate
_DEFAULT_TEAMMATES = ["analyst", "coder"]
SHUTDOWN_FSM = ShutdownFSM(_DEFAULT_TEAMMATES, timeout=30.0)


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


TOOL_HANDLERS = {
    # 消息
    "send_message":         lambda **kw: (BUS.write(kw["name"], "lead", kw["msg"]),
                                          f"消息已写入 {kw['name']} 收件箱")[1],
    "read_inbox":           lambda **kw: "\n".join(
                                f"[from:{m['from']}] {m['msg']}"
                                for m in (BUS.drain(kw["name"]) if kw.get("drain") else BUS.read_all(kw["name"]))
                            ) or "收件箱为空",
    # 关机协议
    "shutdown_initiate":    lambda **kw: SHUTDOWN_FSM.initiate(),
    "shutdown_mark_ready":  lambda **kw: SHUTDOWN_FSM.handle_ready(kw["name"]),
    "shutdown_status":      lambda **kw: SHUTDOWN_FSM.status(),
    "shutdown_tick":        lambda **kw: SHUTDOWN_FSM.tick(),
    # 计划审批
    "plan_submit":          lambda **kw: PLAN_REVIEW.submit(kw["name"], kw["plan"]),
    "plan_list_pending":    lambda **kw: PLAN_REVIEW.list_pending(),
    "plan_approve":         lambda **kw: PLAN_REVIEW.approve(kw["request_id"]),
    "plan_reject":          lambda **kw: PLAN_REVIEW.reject(kw["request_id"], kw.get("reason", "不符合规范")),
    "plan_check":           lambda **kw: PLAN_REVIEW.check(kw["request_id"]),
    # 基础
    "bash":                 lambda **kw: _run_bash(kw["command"]),
}

TOOLS = [
    {
        "name": "send_message",
        "description": "向 Teammate 的收件箱写入一条消息。",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "msg": {"type": "string"}}, "required": ["name", "msg"]},
    },
    {
        "name": "read_inbox",
        "description": "读取 Teammate 的收件箱。drain=true 时清空。",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "drain": {"type": "boolean"}}, "required": ["name"]},
    },
    {
        "name": "shutdown_initiate",
        "description": "启动关机握手协议（Lead 广播 shutdown_requested）。",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "shutdown_mark_ready",
        "description": "标记某个 Teammate 已发回 shutdown_ready（模拟 Teammate 响应）。",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string", "description": "已就绪的 Teammate 名称"}}, "required": ["name"]},
    },
    {
        "name": "shutdown_status",
        "description": "查看当前关机协议状态。",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "shutdown_tick",
        "description": "检查关机协议是否超时。",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "plan_submit",
        "description": "以 Teammate 身份提交一个计划，等待 Lead 审批。返回 request_id。",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}, "plan": {"type": "string", "description": "计划描述"}}, "required": ["name", "plan"]},
    },
    {
        "name": "plan_list_pending",
        "description": "列出所有待审批的计划请求。",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "plan_approve",
        "description": "批准一个计划请求（通过 request_id 关联）。",
        "input_schema": {"type": "object", "properties": {"request_id": {"type": "string"}}, "required": ["request_id"]},
    },
    {
        "name": "plan_reject",
        "description": "拒绝一个计划请求，并说明原因。",
        "input_schema": {"type": "object", "properties": {"request_id": {"type": "string"}, "reason": {"type": "string"}}, "required": ["request_id"]},
    },
    {
        "name": "plan_check",
        "description": "查询某个 request_id 的审批结果（approved/rejected/pending）。",
        "input_schema": {"type": "object", "properties": {"request_id": {"type": "string"}}, "required": ["request_id"]},
    },
    {
        "name": "bash",
        "description": "执行 shell 命令。",
        "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
    },
]

SYSTEM = (
    f"你是带协议的 Agent 团队 Lead，工作目录 {WORKDIR}。"
    f"用户操作系统：{platform.system()} {platform.release()}。"
    f"默认团队成员：{_DEFAULT_TEAMMATES}。"
    "你可以演示：关机握手协议（shutdown_initiate → shutdown_mark_ready × N）"
    " 和计划审批流程（plan_submit → plan_list_pending → plan_approve/reject → plan_check）。"
    + _os_hint
)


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
            print(f"\033[33m[{block.name}]\033[0m {str(output)[:200]}")
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)})
        messages.append({"role": "user", "content": results})


if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("本节演示 Agent 团队协议（关机握手 + 计划审批）。输入 q 退出。")
    print("默认团队成员：analyst、coder")
    print("建议输入：")
    print("  • 演示完整的关机握手流程（先 initiate，然后让两个成员 ready）")
    print("  • analyst 提交一个'分析代码库'的计划，然后 Lead 审批它")
    print("  • coder 提交一个'删除所有文件'的计划，Lead 拒绝它并说明原因")
    print("  • /fsm  (查看关机FSM状态)")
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
        if q == "/fsm":
            print(SHUTDOWN_FSM.status())
            continue
        if q == "/plans":
            print(PLAN_REVIEW.list_pending())
            continue
        history.append({"role": "user", "content": q})
        agent_loop(history)
        print()
