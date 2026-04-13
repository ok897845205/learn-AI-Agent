#!/usr/bin/env python3
"""
L10_planning.py — 任务自我规划（TodoWrite）
=============================================

本课目标：
  - 理解为什么 Agent 需要"自我规划"
  - 掌握 TodoManager 的设计与实现
  - 理解"提醒注入"机制（Reminder Injection）

★ 本课新增（对比 L09）：
  1. 新增 todo 工具：让模型可以写下、更新自己的任务清单
  2. TodoManager 类：Python 侧维护任务状态
  3. 提醒注入：如果模型太多轮没有更新 todo，自动注入提示

为什么需要规划？
  ┌─────────────────────────────────────────────────────────┐
  │ 没有规划的 Agent：                                      │
  │   用户："帮我重构这个项目"                              │
  │   Agent：东写一行西改一处，不知道完成了多少，容易迷失  │
  │                                                         │
  │ 有规划的 Agent：                                        │
  │   Agent 先写下：                                        │
  │     [ ] 读取所有文件了解结构                            │
  │     [ ] 识别重复代码                                    │
  │     [ ] 提取公共函数                                    │
  │     [ ] 更新引用                                        │
  │     [ ] 运行测试验证                                    │
  │   然后逐步打钩，我们也能看到进度                        │
  └─────────────────────────────────────────────────────────┘

Todo 状态机：
  pending → in_progress → completed
  （同时只能有一个任务处于 in_progress）

提醒注入机制：
  rounds_since_todo_update 计数器
  如果超过 3 轮没有调用 todo 工具，就往消息里塞入提醒：
  "<reminder>请用 todo 工具更新任务进度</reminder>"
"""

import locale
import os
import platform
import subprocess
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]
WORKDIR = Path.cwd()

SYSTEM = (
    f"你是一个编程助手，工作目录是 {WORKDIR}。\n"
    f"用户操作系统：{platform.system()} {platform.release()}。\n"
    "处理多步骤任务时，必须先用 todo 工具列出计划，然后逐步执行：\n"
    "  - 开始一个任务前：把它标记为 in_progress\n"
    "  - 完成一个任务后：把它标记为 completed\n"
    "这样用户可以清楚地看到你的进度。"
    + (
        "\n在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），避免使用仅 Linux 支持的命令（如 ls、cat）。"
        "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'（后者只搜当前层）。"
        if platform.system() == "Windows"
        else ""
    )
)


# ── ★ TodoManager：Python 侧的任务状态管理器 ──────────────────────────────
class TodoManager:
    """
    维护 Agent 的任务清单。
    模型通过 todo 工具更新清单，我们用这个类来验证和存储。
    """

    def __init__(self):
        self.items = []  # 任务列表，每项是 {id, text, status}

    def update(self, items: list) -> str:
        """
        接收模型传来的任务列表，验证并保存。
        返回格式化后的任务清单字符串（作为工具结果反馈给模型）。
        """
        if len(items) > 20:
            raise ValueError("最多 20 个任务")

        validated = []
        in_progress_count = 0

        for i, item in enumerate(items):
            text = str(item.get("text", "")).strip()
            status = str(item.get("status", "pending")).lower()
            item_id = str(item.get("id", str(i + 1)))

            if not text:
                raise ValueError(f"任务 {item_id} 的 text 不能为空")
            if status not in ("pending", "in_progress", "completed"):
                raise ValueError(f"任务 {item_id} 的 status 无效：{status}")
            if status == "in_progress":
                in_progress_count += 1

            validated.append({"id": item_id, "text": text, "status": status})

        # 同时只能有一个任务处于进行中（防止模型"假装在做"多个任务）
        if in_progress_count > 1:
            raise ValueError("同时只能有一个任务处于 in_progress 状态")

        self.items = validated
        return self.render()

    def render(self) -> str:
        """把任务清单格式化为可读字符串。"""
        if not self.items:
            return "（暂无任务）"

        status_icon = {
            "pending":     "[ ]",
            "in_progress": "[→]",
            "completed":   "[✓]",
        }
        lines = []
        for item in self.items:
            icon = status_icon[item["status"]]
            lines.append(f"{icon} #{item['id']}: {item['text']}")

        done = sum(1 for t in self.items if t["status"] == "completed")
        lines.append(f"\n进度：{done}/{len(self.items)} 完成")
        return "\n".join(lines)


# 全局 TodoManager 实例
TODO = TodoManager()


# ── 工具实现（与 L02 相同，略去注释）────────────────────────────────────

def safe_path(p: str) -> Path:
    resolved = (WORKDIR / p).resolve()
    if not resolved.is_relative_to(WORKDIR):
        raise ValueError(f"路径越界：{p}")
    return resolved

def run_bash(command: str) -> str:
    dangerous = ["rm -rf /", "format c:", "del /f /s /q c:\\"]
    if any(d in command.lower() for d in dangerous):
        return "错误：危险命令被拦截"
    try:
        r = subprocess.run(command, shell=True, cwd=WORKDIR,
                           capture_output=True, timeout=30)
        enc = locale.getpreferredencoding(False) or "utf-8"
        stdout = r.stdout.decode(enc, errors="replace") if r.stdout else ""
        stderr = r.stderr.decode(enc, errors="replace") if r.stderr else ""
        out = (stdout + stderr).strip()
        return out[:10000] if out else "(无输出)"
    except subprocess.TimeoutExpired:
        return "错误：超时（30秒）"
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


# ── ★ todo 工具的执行函数 ─────────────────────────────────────────────────
def run_todo(items: list) -> str:
    """
    更新任务清单。模型调用此工具时传入完整的任务列表。
    返回格式化清单，让模型能确认状态。
    """
    try:
        result = TODO.update(items)
        # 打印到控制台，让讲师/学员直观看到进度
        print(f"\n\033[35m📋 任务更新：\n{result}\033[0m")
        return result
    except ValueError as e:
        return f"错误：{e}"


# ── 派发表 ────────────────────────────────────────────────────────────────
TOOL_HANDLERS = {
    "bash":       lambda **kw: run_bash(kw["command"]),
    "read_file":  lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file":  lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
    "todo":       lambda **kw: run_todo(kw["items"]),  # ★ 新增
}

TOOLS = [
    {"name": "bash", "description": "执行 shell 命令。",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
    {"name": "read_file", "description": "读取文件内容。",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["path"]}},
    {"name": "write_file", "description": "写入文件。",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}},
    {"name": "edit_file", "description": "精确替换文件中的文字。",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}}, "required": ["path", "old_text", "new_text"]}},
    # ★ 新增工具定义
    {
        "name": "todo",
        "description": "更新任务清单。传入完整的任务列表（包括所有任务的最新状态）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "description": "完整任务列表",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string", "description": "任务 ID，如 '1', '2'"},
                            "text": {"type": "string", "description": "任务内容"},
                            "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]},
                        },
                        "required": ["id", "text", "status"],
                    },
                }
            },
            "required": ["items"],
        },
    },
]


# ── ★ Agent 循环（新增：提醒注入机制）────────────────────────────────────
def agent_loop(messages: list):
    """
    与 L09 的循环相比，新增了两点：
    1. 追踪 rounds_since_todo_update：记录多少轮没有更新 todo
    2. 超过阈值时，注入 <reminder> 提醒模型更新进度
    """
    rounds_since_todo = 0           # ★ 计数：上次更新 todo 后过了几轮
    REMINDER_THRESHOLD = 3          # ★ 超过 3 轮没更新 → 注入提醒

    while True:
        # ── ★ 提醒注入 ──────────────────────────────────────────────────
        # 如果多轮没有调用 todo 工具，往消息里加一条提醒
        # 这条消息不是用户说的，而是我们代码插进去的"内部提示"
        if rounds_since_todo >= REMINDER_THRESHOLD and TODO.items:
            reminder_text = "<reminder>请用 todo 工具更新任务进度，标记已完成的步骤。</reminder>"
            # 合并进最后一条 tool_results 消息，避免连续两条 user 消息导致 API 报错
            messages[-1]["content"].append({"type": "text", "text": reminder_text})
            rounds_since_todo = 0
            print("\033[90m[注入提醒：请更新 todo]\033[0m")

        response = client.messages.create(
            model=MODEL, system=SYSTEM, messages=messages,
            tools=TOOLS, max_tokens=4096,
        )
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            return

        tool_results = []
        todo_called = False  # ★ 本轮是否调用了 todo

        for block in response.content:
            if block.type != "tool_use":
                continue

            print(f"\n\033[33m[{block.name}]\033[0m", end=" ")
            if block.name == "todo":
                print("(更新任务清单)")
                todo_called = True
            else:
                cmd_preview = str(block.input)[:80]
                print(cmd_preview)

            handler = TOOL_HANDLERS.get(block.name)
            output = handler(**block.input) if handler else f"未知工具：{block.name}"

            if block.name != "todo":
                print(output[:200])

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": output,
            })

        # ★ 更新计数器
        if todo_called:
            rounds_since_todo = 0
        else:
            rounds_since_todo += 1

        messages.append({"role": "user", "content": tool_results})


# ── 主程序 ────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("Agent 现在有任务规划能力。建议给它一个多步骤任务，观察它如何自我规划。")
    print("建议任务：")
    print("  • 在 agents 目录创建一个简单的计算器程序（包含加减乘除），并测试它")
    print("  • 分析 agents/ 目录下的所有 Python 文件，写一份简要说明到 agents/summary.md")
    print()

    history = []

    while True:
        try:
            query = input("\033[36m你 >> \033[0m").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break

        if query.lower() in ("q", "quit", "exit", ""):
            print("再见！")
            break

        # 每次新任务重置 todo 状态
        TODO.items = []

        history.append({"role": "user", "content": query})
        agent_loop(history)

        final = history[-1]["content"]
        if isinstance(final, list):
            for block in final:
                if hasattr(block, "text"):
                    print(f"\n\033[32mAI >> \033[0m{block.text}")
        print()
