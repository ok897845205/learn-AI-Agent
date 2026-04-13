#!/usr/bin/env python3
"""
L13_context_compact_v2.py — 三层上下文压缩
============================================

本课目标：
  - 在 L09 两层压缩基础上，增加第三层：模型主动触发压缩
  - 理解什么时候应该用哪一层
  - 掌握完整的"永不溢出"上下文管理策略

★ 本课新增（对比 L09）：
  1. 第 3 层（compact 工具）：模型自己感知到上下文过长，主动调用压缩
  2. 完整三层流水线：每轮自动微压缩 → 阈值触发全压缩 → 模型主动压缩
  3. 历史记录保存到 .transcripts/ 目录（不会真正丢失数据）

三层压缩策略：

    每一轮
    ┌──────────────┐
    │ 工具调用结果  │
    └──────┬───────┘
           ↓
    【第 1 层：micro_compact（静默，每轮）】
      把超出最近 3 条的 tool_result 替换为占位文本
      "[Previous: used {tool_name}]"
           ↓
    token 估算 > 50000？
       否             是
       ↓              ↓
    继续     【第 2 层：auto_compact（自动）】
               保存完整历史到磁盘
               让 LLM 生成摘要
               用摘要替换全部历史
                      ↓
             【第 3 层：compact 工具（主动）】
               模型自己调用 compact → 立即触发第 2 层逻辑
               同步 auto_compact，但由模型发起

关键洞察："Agent 可以战略性地遗忘并永远工作下去。"
"""

import json
import locale
import os
import platform
import subprocess
import time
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
    "使用工具完成任务。如果你感到上下文过长或混乱，调用 compact 工具主动压缩。"
    + _os_hint
)

# 压缩阈值：字符数 ÷ 4 ≈ token 数，超过此值触发 auto_compact
THRESHOLD = 50000
# 保留最近几条 tool_result 的完整内容
KEEP_RECENT = 3
TRANSCRIPT_DIR = WORKDIR / ".transcripts"


def estimate_tokens(messages: list) -> int:
    """粗略估算 token 数：约 4 字符 ≈ 1 token。"""
    return len(str(messages)) // 4


# ── ★ 第 1 层：micro_compact ──────────────────────────────────────────────
def micro_compact(messages: list) -> None:
    """
    静默地把较旧的 tool_result 内容替换为占位文本。
    保留最近 KEEP_RECENT 条完整，确保模型能看到最新结果。
    原地修改 messages，不返回值。
    """
    # 收集所有 tool_result 引用
    tool_results = []
    for msg in messages:
        if msg.get("role") == "user" and isinstance(msg.get("content"), list):
            for part in msg["content"]:
                if isinstance(part, dict) and part.get("type") == "tool_result":
                    tool_results.append(part)

    if len(tool_results) <= KEEP_RECENT:
        return

    # 建立 tool_use_id → tool_name 映射（用于占位文本中显示工具名）
    tool_name_map: dict = {}
    for msg in messages:
        if msg.get("role") == "assistant":
            content = msg.get("content", [])
            if isinstance(content, list):
                for block in content:
                    if hasattr(block, "type") and block.type == "tool_use":
                        tool_name_map[block.id] = block.name

    # 替换旧结果（保留最近 KEEP_RECENT 条）
    for result in tool_results[:-KEEP_RECENT]:
        if isinstance(result.get("content"), str) and len(result["content"]) > 100:
            tool_id = result.get("tool_use_id", "")
            tool_name = tool_name_map.get(tool_id, "unknown")
            result["content"] = f"[Previous: used {tool_name}]"


# ── ★ 第 2/3 层：auto_compact ──────────────────────────────────────────────
def auto_compact(messages: list) -> list:
    """
    保存完整历史到磁盘，让模型生成摘要，用摘要替换所有历史。
    第 2 层（阈值触发）和第 3 层（模型主动）都调用此函数。
    """
    # 保存完整历史（数据不会真正丢失）
    TRANSCRIPT_DIR.mkdir(parents=True, exist_ok=True)
    transcript_path = TRANSCRIPT_DIR / f"transcript_{int(time.time())}.jsonl"
    with open(transcript_path, "w", encoding="utf-8") as f:
        for msg in messages:
            f.write(json.dumps(msg, ensure_ascii=False, default=str) + "\n")
    print(f"\033[35m[已保存历史：{transcript_path}]\033[0m")

    # 让 LLM 生成摘要（只发前 80000 字符，避免摘要请求本身超限）
    conversation_text = json.dumps(messages, ensure_ascii=False, default=str)[:80000]
    response = client.messages.create(
        model=MODEL,
        messages=[{
            "role": "user",
            "content": (
                "请把以下对话压缩成可继续工作的上下文摘要。"
                "必须包含：1）已完成事项，2）当前状态，3）关键决策，4）未完成事项。\n\n"
                + conversation_text
            ),
        }],
        max_tokens=2000,
    )
    summary = response.content[0].text

    print("\033[35m[上下文已压缩]\033[0m")
    return [
        {
            "role": "user",
            "content": f"[对话已压缩。完整历史：{transcript_path}]\n\n{summary}",
        },
        {
            "role": "assistant",
            "content": "收到，我将基于压缩后的摘要继续工作。",
        },
    ]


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
    "bash":       lambda **kw: run_bash(kw["command"]),
    "read_file":  lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file":  lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
    "compact":    lambda **kw: "正在压缩...",  # 实际压缩在 agent_loop 中处理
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
        "name": "compact",
        "description": "主动触发上下文压缩（第 3 层）。当你感到上下文过长或混乱时调用。",
        "input_schema": {
            "type": "object",
            "properties": {
                "focus": {"type": "string", "description": "压缩摘要时需要重点保留的信息（可选）"},
            },
        },
    },
]


# ── ★ Agent 循环（含三层压缩） ────────────────────────────────────────────
def agent_loop(messages: list):
    while True:
        # 第 1 层：每轮静默微压缩
        micro_compact(messages)

        # 第 2 层：超过阈值自动全压缩
        if estimate_tokens(messages) > THRESHOLD:
            print("\033[35m[auto_compact 触发]\033[0m")
            messages[:] = auto_compact(messages)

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
        manual_compact = False
        for block in response.content:
            if block.type != "tool_use":
                continue
            if block.name == "compact":
                manual_compact = True
                output = "正在压缩..."
            else:
                handler = TOOL_HANDLERS.get(block.name)
                try:
                    output = handler(**block.input) if handler else f"未知工具：{block.name}"
                except Exception as e:
                    output = f"错误：{e}"
            print(f"\033[33m[{block.name}]\033[0m {str(output)[:200]}")
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)})
        messages.append({"role": "user", "content": results})

        # 第 3 层：模型主动发起压缩
        if manual_compact:
            print("\033[35m[compact 工具触发，手动全压缩]\033[0m")
            messages[:] = auto_compact(messages)


if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print(f"压缩阈值：约 {THRESHOLD // 250} k token，历史保存至 {TRANSCRIPT_DIR}")
    print("本节演示三层上下文压缩。输入 q 退出。")
    print("建议输入：")
    print("  • 读取 agents/ 目录下所有文件并逐一解释（会产生大量上下文）")
    print("  • 你的上下文现在有多长？")
    print("  • 帮我压缩一下上下文（触发第 3 层）")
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
        history.append({"role": "user", "content": q})
        agent_loop(history)
        print(f"  \033[90m[当前估算 token 数：{estimate_tokens(history)}]\033[0m")
        print()
