#!/usr/bin/env python3
"""
L08_multi_tools.py — 多工具扩展
=================================

本课目标：
  - 理解如何定义多个工具
  - 掌握"派发表"（dispatch map）模式
  - 理解路径安全检查的必要性

★ 本课新增（对比 L07）：
  1. 工具从 1 个（bash）扩展为 4 个（bash / 读文件 / 写文件 / 编辑文件）
  2. 用"派发表"统一路由工具调用，不再写 if/elif 链
  3. 添加路径安全检查，防止模型读写工作目录之外的文件

关键设计：
  ┌─────────────────────────────────────────────────────┐
  │ TOOL_HANDLERS = {                                   │
  │   "bash":       lambda **kw: run_bash(kw["cmd"]),   │
  │   "read_file":  lambda **kw: run_read(kw["path"]),  │
  │   "write_file": lambda **kw: run_write(...),        │
  │   "edit_file":  lambda **kw: run_edit(...),         │
  │ }                                                   │
  │                                                     │
  │ # 调用时：单行搞定                                  │
  │ output = TOOL_HANDLERS[block.name](**block.input)   │
  └─────────────────────────────────────────────────────┘

为什么要读/写文件工具，而不直接用 bash cat/echo？
  - 跨平台（Windows cmd 和 Linux bash 语法不同）
  - 更精确（edit_file 精确替换，不会整体覆盖）
  - 更安全（路径沙箱，拦截越界访问）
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

# 工作目录：所有文件操作都限制在这个目录以内
WORKDIR = Path.cwd()

SYSTEM = (
    f"你是一个编程助手，工作目录是 {WORKDIR}。\n"
    f"用户操作系统：{platform.system()} {platform.release()}。\n"
    "你有 bash、read_file、write_file、edit_file 四个工具。\n"
    "需要读写文件时，优先用 read_file/write_file/edit_file，而不是 bash cat/echo。\n"
    "直接完成任务，不要只做解释。"
    + (
        "\n在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），避免使用仅 Linux 支持的命令（如 ls、cat）。"
        "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'（后者只搜当前层）。"
        if platform.system() == "Windows"
        else ""
    )
)


# ── ★ 路径安全检查：防止越界访问 ─────────────────────────────────────────
def safe_path(p: str) -> Path:
    """
    把相对路径转换为绝对路径，并确保它在工作目录之内。

    示例：
      safe_path("readme.txt")         → OK: WORKDIR/readme.txt
      safe_path("../../../etc/passwd") → 报错：越界
    """
    resolved = (WORKDIR / p).resolve()
    if not resolved.is_relative_to(WORKDIR):
        raise ValueError(f"路径越界，禁止访问工作目录之外：{p}")
    return resolved


# ── 工具实现函数 ──────────────────────────────────────────────────────────

def run_bash(command: str) -> str:
    """执行 shell 命令。"""
    dangerous = ["rm -rf /", "format c:", "del /f /s /q c:\\"]
    if any(d in command.lower() for d in dangerous):
        return "错误：危险命令被拦截"
    try:
        r = subprocess.run(
            command, shell=True, cwd=WORKDIR,
            capture_output=True, timeout=30,
        )
        enc = locale.getpreferredencoding(False) or "utf-8"
        stdout = r.stdout.decode(enc, errors="replace") if r.stdout else ""
        stderr = r.stderr.decode(enc, errors="replace") if r.stderr else ""
        output = (stdout + stderr).strip()
        return output[:10000] if output else "(无输出)"
    except subprocess.TimeoutExpired:
        return "错误：超时（30秒）"
    except Exception as e:
        return f"错误：{e}"


def run_read(path: str, limit: int = None) -> str:
    """
    读取文件内容。
    limit: 如果指定，只返回前 N 行（大文件时有用）
    """
    try:
        lines = safe_path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        if limit and limit < len(lines):
            lines = lines[:limit] + [f"... (还有 {len(lines) - limit} 行)"]
        return "\n".join(lines)[:50000]
    except Exception as e:
        return f"错误：{e}"


def run_write(path: str, content: str) -> str:
    """
    写入文件（整体覆盖）。
    如果目录不存在，自动创建。
    """
    try:
        fp = safe_path(path)
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
        return f"已写入 {len(content)} 个字符 → {path}"
    except Exception as e:
        return f"错误：{e}"


def run_edit(path: str, old_text: str, new_text: str) -> str:
    """
    精确替换文件中的某段文字（只替换第一个匹配）。
    old_text 必须在文件中存在，否则报错。
    """
    try:
        fp = safe_path(path)
        content = fp.read_text(encoding="utf-8", errors="replace")
        if old_text not in content:
            return f"错误：在 {path} 中找不到要替换的文字"
        fp.write_text(content.replace(old_text, new_text, 1), encoding="utf-8")
        return f"已编辑 {path}"
    except Exception as e:
        return f"错误：{e}"


# ── ★ 派发表：工具名 → 执行函数 ──────────────────────────────────────────
# Lambda 把 **kwargs 解包传给各函数，这样 agent_loop 只需一行就能调用任何工具
TOOL_HANDLERS = {
    "bash":       lambda **kw: run_bash(kw["command"]),
    "read_file":  lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file": lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file":  lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
}


# ── ★ 工具定义（给模型看的"说明书"）────────────────────────────────────
TOOLS = [
    {
        "name": "bash",
        "description": "在系统 shell 中执行命令，返回输出。",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string", "description": "要执行的命令"}},
            "required": ["command"],
        },
    },
    {
        "name": "read_file",
        "description": "读取文件内容。可选 limit 参数限制返回行数。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "相对于工作目录的文件路径"},
                "limit": {"type": "integer", "description": "最多返回的行数（可选）"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "把内容写入文件（整体覆盖）。目录不存在时自动创建。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径"},
                "content": {"type": "string", "description": "要写入的内容"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "精确替换文件中的某段文字（替换第一个匹配）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径"},
                "old_text": {"type": "string", "description": "要被替换的原始文字（必须完全匹配）"},
                "new_text": {"type": "string", "description": "替换后的新文字"},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
]


# ── Agent 循环（和 L07 完全相同，只有工具调用那一行有差异）───────────────
def agent_loop(messages: list):
    while True:
        response = client.messages.create(
            model=MODEL, system=SYSTEM, messages=messages,
            tools=TOOLS, max_tokens=4096,
        )
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            return

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue

            print(f"\n\033[33m[{block.name}] {block.input}\033[0m")

            # ★ 派发表一行搞定：不再需要 if block.name == "bash": ... elif ...
            handler = TOOL_HANDLERS.get(block.name)
            if handler:
                output = handler(**block.input)
            else:
                output = f"未知工具：{block.name}"

            print(output[:300])
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": output,
            })

        messages.append({"role": "user", "content": tool_results})


# ── 主程序 ────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("现在 Agent 有 4 个工具：bash / read_file / write_file / edit_file")
    print("建议任务：")
    print("  • 在 agents 目录创建一个 hello.txt，写入今天的日期")
    print("  • 读取 requirements.txt 的内容")
    print("  • 把 hello.txt 里的日期改成 '2099年'")
    print("  • 帮我写一个求斐波那契数列的 Python 函数，保存到 agents/fib.py")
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
