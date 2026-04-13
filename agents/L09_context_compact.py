#!/usr/bin/env python3
"""
L09_context_compact.py — 上下文压缩机制
=========================================

目标：
  - 理解为什么长对话会让 Agent 变慢、变贵
  - 学会两层压缩：micro compact + auto compact

两层策略：
  1) micro_compact（每轮）
     把较早的 tool_result 长输出替换成占位文本，保留最近结果
  2) auto_compact（超阈值）
     当消息过长时，让模型做摘要，并用摘要替换历史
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

client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]
WORKDIR = Path.cwd()

SYSTEM = (
    f"你是一个编程助手，工作目录是 {WORKDIR}。"
    f"用户操作系统：{platform.system()} {platform.release()}。"
    "优先用工具完成任务。"
    + (
        "在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），避免使用仅 Linux 支持的命令（如 ls、cat）。"
        "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'（后者只搜当前层）。"
        if platform.system() == "Windows"
        else ""
    )
)

# 为了课堂演示更容易触发压缩，阈值设置得较低
COMPACT_THRESHOLD = 6000
KEEP_RECENT_TOOL_RESULTS = 3
TRANSCRIPT_DIR = WORKDIR / ".transcripts"


def estimate_tokens(messages: list) -> int:
    # 粗略估算：约 4 字符 ~= 1 token
    return len(str(messages)) // 4


def micro_compact(messages: list) -> None:
    """仅保留最近 N 条 tool_result 的完整内容，旧结果替换成占位文本。"""
    tool_results = []
    for msg in messages:
        if msg.get("role") == "user" and isinstance(msg.get("content"), list):
            for part in msg["content"]:
                if isinstance(part, dict) and part.get("type") == "tool_result":
                    tool_results.append(part)

    if len(tool_results) <= KEEP_RECENT_TOOL_RESULTS:
        return

    for result in tool_results[:-KEEP_RECENT_TOOL_RESULTS]:
        content = result.get("content")
        if isinstance(content, str) and len(content) > 120:
            result["content"] = "[Previous tool output compacted]"


def auto_compact(messages: list) -> list:
    """保存完整历史到磁盘，然后让模型生成摘要，最后用摘要替换上下文。"""
    TRANSCRIPT_DIR.mkdir(parents=True, exist_ok=True)
    transcript_path = TRANSCRIPT_DIR / "latest_transcript.jsonl"

    with open(transcript_path, "w", encoding="utf-8") as f:
        for msg in messages:
            f.write(json.dumps(msg, ensure_ascii=False, default=str) + "\n")

    payload = json.dumps(messages, ensure_ascii=False, default=str)[:60000]
    summary_resp = client.messages.create(
        model=MODEL,
        max_tokens=1200,
        messages=[
            {
                "role": "user",
                "content": (
                    "请把以下对话压缩成可继续工作的上下文摘要。"
                    "必须包含：已完成事项、当前状态、关键决策、未完成事项。\n\n"
                    + payload
                ),
            }
        ],
    )
    summary = summary_resp.content[0].text

    print("\033[35m[auto_compact 已执行：历史已压缩]\033[0m")

    return [
        {
            "role": "user",
            "content": (
                f"[Conversation compacted, transcript={transcript_path}]\n\n"
                + summary
            ),
        },
        {
            "role": "assistant",
            "content": "收到，我将基于压缩后的上下文继续工作。",
        },
    ]


def safe_path(p: str) -> Path:
    resolved = (WORKDIR / p).resolve()
    if not resolved.is_relative_to(WORKDIR):
        raise ValueError(f"路径越界：{p}")
    return resolved


def run_bash(command: str) -> str:
    dangerous = ["rm -rf /", "format c:", "del /f /s /q c:\\"]
    if any(d in command.lower() for d in dangerous):
        return "错误：危险命令已拦截"
    try:
        r = subprocess.run(
            command,
            shell=True,
            cwd=WORKDIR,
            capture_output=True,
            timeout=30,
        )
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


def run_compact(focus: str = "") -> str:
    # 实际压缩在主循环中执行，这里返回提示文本
    return f"收到手动压缩请求。focus={focus or 'N/A'}"


TOOL_HANDLERS = {
    "bash": lambda **kw: run_bash(kw["command"]),
    "read_file": lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file": lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
    "compact": lambda **kw: run_compact(kw.get("focus", "")),
}

TOOLS = [
    {
        "name": "bash",
        "description": "执行 shell 命令。",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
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
        "description": "写入文件。",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "替换文件中的一段文本。",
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
        "description": "手动触发上下文压缩（用于教学演示）。",
        "input_schema": {
            "type": "object",
            "properties": {"focus": {"type": "string"}},
        },
    },
]


def agent_loop(messages: list):
    while True:
        micro_compact(messages)

        if estimate_tokens(messages) > COMPACT_THRESHOLD:
            messages[:] = auto_compact(messages)

        response = client.messages.create(
            model=MODEL,
            system=SYSTEM,
            messages=messages,
            tools=TOOLS,
            max_tokens=4096,
        )

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            return

        tool_results = []
        manual_compact_requested = False

        for block in response.content:
            if block.type != "tool_use":
                continue

            print(f"\n\033[33m[{block.name}] {str(block.input)[:80]}\033[0m")

            if block.name == "compact":
                manual_compact_requested = True

            handler = TOOL_HANDLERS.get(block.name)
            output = handler(**block.input) if handler else f"未知工具：{block.name}"
            print(output[:200])

            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": output,
                }
            )

        messages.append({"role": "user", "content": tool_results})

        if manual_compact_requested:
            messages[:] = auto_compact(messages)


if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("本节演示上下文压缩机制。输入 q 退出。")
    print("建议输入：")
    print("  • 连续让我生成多段较长文本，每段约 300 字")
    print("  • 读取多个大文件并总结")
    print("  • 请调用 compact 工具压缩上下文（观察日志）")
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
