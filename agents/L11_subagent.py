#!/usr/bin/env python3
"""
L11_subagent.py — 子 Agent 委托
==================================

本课目标：
  - 理解"上下文隔离"的概念与必要性
  - 掌握 spawn_subagent() 函数的设计
  - 理解子 Agent 与主 Agent 的角色分工

★ 本课新增（对比 L10）：
  1. spawn_subagent() 函数：以全新上下文（messages=[]）启动子 Agent
  2. task 工具：主 Agent 可以将子任务委托给子 Agent 执行
  3. 子 Agent 共享文件系统，但不共享上下文（对话历史）

核心概念：上下文污染问题
  ┌─────────────────────────────────────────────────────────────┐
  │ 没有子 Agent 时：                                           │
  │   主对话历史越来越长：                                      │
  │   [用户问题][研究文件A][研究文件B][研究文件C][写代码]...    │
  │   → 模型要处理大量"过时信息"                               │
  │   → 变慢、变贵、容易出错                                    │
  │                                                             │
  │ 有子 Agent 时：                                             │
  │   主 Agent: "去研究这些文件，给我一份总结"                  │
  │     子 Agent (新对话): 研究 → 执行 → 返回摘要              │
  │   主 Agent 历史: [用户问题][子任务摘要]  ← 非常干净        │
  └─────────────────────────────────────────────────────────────┘

子 Agent 与主 Agent 的区别：
  ┌──────────────┬──────────────────┬──────────────────┐
  │              │ 主 Agent         │ 子 Agent         │
  ├──────────────┼──────────────────┼──────────────────┤
  │ 对话历史     │ 持久（用户可见） │ 临时（用完即弃） │
  │ 工具         │ 含 task 工具     │ 不含 task 工具   │
  │ 关系         │ 发起委托         │ 执行委托         │
  │ 返回         │ 继续工作         │ 总结后退出       │
  └──────────────┴──────────────────┴──────────────────┘

注意：子 Agent 不能再生成子 Agent（防止无限递归）。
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

_os_hint = (
    "\n在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），避免使用仅 Linux 支持的命令（如 ls、cat）。"
    "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'（后者只搜当前层）。"
    if platform.system() == "Windows"
    else ""
)

# 主 Agent 系统提示：知道可以委托任务
SYSTEM_MAIN = (
    f"你是一个编程助手，工作目录是 {WORKDIR}。\n"
    f"用户操作系统：{platform.system()} {platform.release()}。\n"
    "你有两类工具：\n"
    "  - 普通工具（bash/read_file/write_file/edit_file）：自己直接使用\n"
    "  - task 工具：把探索类、研究类子任务委托给子 Agent 执行\n\n"
    "委托原则：\n"
    "  - 需要大量文件读取和分析时 → 用 task 委托（保持自身上下文干净）\n"
    "  - 快速简单操作 → 自己直接做"
    + _os_hint
)

# 子 Agent 系统提示：只负责执行，不能再委托
SYSTEM_SUB = (
    f"你是一个专注的子 Agent，工作目录是 {WORKDIR}。\n"
    f"用户操作系统：{platform.system()} {platform.release()}。\n"
    "你的任务是完成委托，然后给出简洁的总结。\n"
    "你没有 task 工具（不能再委托给下一级）。\n"
    "完成后主动总结你的发现，不要问问题。"
    + _os_hint
)


# ── 工具实现（与 L02/L03 相同）───────────────────────────────────────────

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


# 子 Agent 可用工具（没有 task，防止递归委托）
CHILD_TOOL_HANDLERS = {
    "bash":       lambda **kw: run_bash(kw["command"]),
    "read_file":  lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file":  lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
}

CHILD_TOOLS = [
    {"name": "bash", "description": "执行 shell 命令。",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
    {"name": "read_file", "description": "读取文件内容。",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["path"]}},
    {"name": "write_file", "description": "写入文件。",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}},
    {"name": "edit_file", "description": "精确替换文件中的文字。",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}}, "required": ["path", "old_text", "new_text"]}},
]


# ── ★ 核心：spawn_subagent() ──────────────────────────────────────────────
def spawn_subagent(prompt: str, description: str = "") -> str:
    """
    启动一个子 Agent，让它完成指定任务，返回总结。

    关键：messages=[] — 全新的空白对话历史
          子 Agent 执行完后，它的对话历史被丢弃，
          只把最终文字总结返回给主 Agent。

    参数：
      prompt:      任务描述（告诉子 Agent 做什么）
      description: 可选的简要标签（用于日志显示）

    返回：
      子 Agent 的最终文字总结
    """
    label = description or prompt[:40]
    print(f"\n\033[35m[子Agent开始] {label}\033[0m")

    # ★ 全新上下文：子 Agent 不知道主 Agent 对话的任何内容
    sub_messages = [{"role": "user", "content": prompt}]

    max_rounds = 30  # 安全限制，防止无限循环
    for round_num in range(max_rounds):
        response = client.messages.create(
            model=MODEL,
            system=SYSTEM_SUB,
            messages=sub_messages,
            tools=CHILD_TOOLS,
            max_tokens=4096,
        )
        sub_messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            # 子 Agent 完成，提取最终文字总结
            break

        # 执行子 Agent 的工具调用
        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            print(f"  \033[33m子Agent[{block.name}]: {str(block.input)[:60]}\033[0m")
            handler = CHILD_TOOL_HANDLERS.get(block.name)
            output = handler(**block.input) if handler else f"未知工具：{block.name}"
            tool_results.append({"type": "tool_result", "tool_use_id": block.id, "content": output})

        sub_messages.append({"role": "user", "content": tool_results})

    else:
        return f"子 Agent 超过最大轮次（{max_rounds}），已强制停止"

    # 从子 Agent 最后一轮回复中提取文字
    summary_parts = []
    for block in sub_messages[-1]["content"]:
        if hasattr(block, "text"):
            summary_parts.append(block.text)

    summary = "\n".join(summary_parts) or "(子 Agent 无文字总结)"
    print(f"\033[35m[子Agent结束] 总结长度：{len(summary)} 字\033[0m")
    return summary


# ── task 工具的执行函数 ───────────────────────────────────────────────────
def run_task(prompt: str, description: str = "") -> str:
    return spawn_subagent(prompt, description)


# ── 主 Agent 的工具派发表（含 task）──────────────────────────────────────
MAIN_TOOL_HANDLERS = {
    "bash":       lambda **kw: run_bash(kw["command"]),
    "read_file":  lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file":  lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
    "task":       lambda **kw: run_task(kw["prompt"], kw.get("description", "")),  # ★
}

MAIN_TOOLS = CHILD_TOOLS + [
    # ★ task 工具：主 Agent 独有，用于委托子任务
    {
        "name": "task",
        "description": "委托子 Agent 执行一个子任务。子 Agent 有独立的上下文，完成后返回总结。适合大量文件读取、代码分析等探索性工作。",
        "input_schema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "详细的任务描述，子 Agent 需要做什么",
                },
                "description": {
                    "type": "string",
                    "description": "任务的简短标签（用于日志，可选）",
                },
            },
            "required": ["prompt"],
        },
    },
]


# ── 主 Agent 循环 ─────────────────────────────────────────────────────────
def agent_loop(messages: list):
    while True:
        response = client.messages.create(
            model=MODEL, system=SYSTEM_MAIN, messages=messages,
            tools=MAIN_TOOLS, max_tokens=4096,
        )
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            return

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue

            if block.name == "task":
                desc = block.input.get("description") or block.input["prompt"][:40]
                print(f"\n\033[36m[主Agent委托] {desc}\033[0m")
            else:
                print(f"\n\033[33m[主Agent {block.name}] {str(block.input)[:80]}\033[0m")

            handler = MAIN_TOOL_HANDLERS.get(block.name)
            output = handler(**block.input) if handler else f"未知工具：{block.name}"

            if block.name != "task":
                print(output[:200])

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": output,
            })

        messages.append({"role": "user", "content": tool_results})


# ── 主程序 ────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("主 Agent 现在可以委托子 Agent 执行子任务。")
    print("建议任务：")
    print("  • 分析整个 agents/ 目录，告诉我每个文件的核心功能，用中文写成 agents/analysis.md")
    print("  • 研究 agents/ 里的所有脚本，给我一个 100 字以内的总体概括")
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

        history.append({"role": "user", "content": query})
        agent_loop(history)

        final = history[-1]["content"]
        if isinstance(final, list):
            for block in final:
                if hasattr(block, "text"):
                    print(f"\n\033[32mAI >> \033[0m{block.text}")
        print()
