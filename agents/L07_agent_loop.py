#!/usr/bin/env python3
"""
L07_agent_loop.py — Agent 核心循环
====================================

本课目标：
  - 理解为什么 LLM 单独无法完成"执行"任务
  - 掌握 Agent Loop 的核心结构
  - 理解 stop_reason 的意义

★ 本课新增（对比 L06）：
  1. 定义了一个"工具"（bash 命令执行）
  2. 用 while 循环驱动 LLM 不断使用工具，直到完成任务

核心模式（整个 AI Agent 领域最重要的 20 行代码）：

    while True:
        response = LLM(messages, tools)          # 问模型下一步做什么
        messages.append(response)                # 记录模型的回复
        if response.stop_reason != "tool_use":   # 没有调用工具 → 完成
            break
        for tool_call in response.tool_calls:    # 有工具调用 → 执行
            result = execute(tool_call)          # 执行工具
            messages.append(result)              # 把结果喂给模型
        # 继续循环 → 模型看到结果后，决定下一步

stop_reason 的含义：
  "end_turn"   → 模型认为任务完成，不再需要工具
  "tool_use"   → 模型想调用工具，等待执行结果
"""

import locale
import os
import platform
import subprocess

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]

# 系统提示词：告诉模型它是一个能执行命令的 Agent
# "Act, don't explain" 是关键——让模型动手而不是只说话
SYSTEM = (
    f"你是一个编程助手，当前工作目录是 {os.getcwd()}。"
    f"用户操作系统：{platform.system()} {platform.release()}。"
    "用 bash 工具完成任务，直接动手，不要只解释。"
    + (
        "在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），避免使用仅 Linux 支持的命令（如 ls、cat）。"
        "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'（后者只搜当前层）。"
        if platform.system() == "Windows"
        else ""
    )
)


# ── ★ 工具定义：告诉模型有哪些"手"可以用 ────────────────────────────────
# 工具定义分两部分：
#   1. 给模型看的"说明书"（JSON Schema）→ 模型知道怎么调用
#   2. 真正执行的 Python 函数 → 我们帮模型执行

TOOLS = [
    {
        "name": "bash",
        "description": "在系统 shell 中执行命令，返回输出结果。",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "要执行的命令，例如 dir、echo hello、python --version"
                }
            },
            "required": ["command"],
        },
    }
]


# ── ★ 工具执行函数 ────────────────────────────────────────────────────────
def run_bash(command: str) -> str:
    """执行 shell 命令，返回输出字符串。"""

    # 安全检查：拦截明显危险的命令
    dangerous = ["rm -rf /", "format c:", "del /f /s /q c:\\"]
    if any(d in command.lower() for d in dangerous):
        return "错误：危险命令被拦截"

    try:
        result = subprocess.run(
            command,
            shell=True,             # 通过系统 shell 执行（Windows 用 cmd，Linux/Mac 用 sh）
            cwd=os.getcwd(),
            capture_output=True,
            timeout=30,
        )
        enc = locale.getpreferredencoding(False) or "utf-8"
        stdout = result.stdout.decode(enc, errors="replace") if result.stdout else ""
        stderr = result.stderr.decode(enc, errors="replace") if result.stderr else ""
        # stdout + stderr 合并返回，任意一个可能为 None（失败时）
        output = (stdout + stderr).strip()
        return output[:10000] if output else "(命令执行成功，无输出)"

    except subprocess.TimeoutExpired:
        return "错误：命令超时（30秒）"
    except Exception as e:
        return f"错误：{e}"


# ── ★ Agent 循环：核心中的核心 ───────────────────────────────────────────
def agent_loop(messages: list):
    """
    驱动模型不断工作直到完成任务。

    参数：
      messages — 当前的对话历史（会被原地修改，直接追加新内容）

    流程：
      1. 把消息历史发给模型
      2. 模型返回回复：可能是"纯文字"或"调用工具"
      3. 如果是纯文字 → 任务完成，退出循环
      4. 如果调用工具 → 执行工具，把结果追加到历史，继续循环
    """
    round_count = 0

    while True:
        round_count += 1
        print(f"\033[90m[第 {round_count} 轮]\033[0m", end=" ", flush=True)

        # ── 步骤 1：问模型下一步做什么 ──────────────────────────────────
        response = client.messages.create(
            model=MODEL,
            system=SYSTEM,
            messages=messages,
            tools=TOOLS,
            max_tokens=4096,
        )

        # ── 步骤 2：把模型的完整回复追加到历史记录 ──────────────────────
        # response.content 是一个列表，可能包含文字块和工具调用块
        messages.append({"role": "assistant", "content": response.content})

        # ── 步骤 3：判断退出条件 ─────────────────────────────────────────
        if response.stop_reason != "tool_use":
            # 模型没有调用工具，说明它认为任务完成（或只是在聊天）
            print(f"\033[90m停止原因: {response.stop_reason}\033[0m")
            return

        # ── 步骤 4：执行所有工具调用 ─────────────────────────────────────
        tool_results = []

        for block in response.content:
            if block.type != "tool_use":
                continue  # 跳过文字块

            # 打印工具调用（让学员看到模型在做什么）
            print(f"\n\033[33m$ {block.input.get('command', str(block.input))}\033[0m")

            # 调用对应的执行函数
            if block.name == "bash":
                output = run_bash(block.input["command"])
            else:
                output = f"未知工具: {block.name}"

            # 打印执行结果（截取前 300 字符，避免刷屏）
            print(output[:300])

            # 把结果打包成 tool_result 格式
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,   # 必须和模型的调用 ID 对应
                "content": output,
            })

        # ── 步骤 5：把工具结果追加到历史，继续循环 ──────────────────────
        messages.append({"role": "user", "content": tool_results})
        # → 回到 while True 的顶部，再次发送请求


# ── 主程序 ────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("输入任务，Agent 会用 bash 工具完成。输入 q 退出。")
    print("建议任务：")
    print("  • 告诉我当前目录有哪些 Python 文件")
    print("  • 今天是星期几？（用命令获取日期）")
    print("  • 创建一个名为 test.txt 的文件，写入 Hello World")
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
