#!/usr/bin/env python3
"""
L06_single_tool_use.py — Agent 基本雏形：单次对话 tool use
===============================================================

目标：
  - 在不写 while 循环的情况下，体验一次完整的 tool_use 流程
  - 理解：模型提出工具调用 -> 代码执行工具 -> 返回结果

本节特点：
  - 每次只处理一轮 assistant 响应
  - 如果模型继续要求第二次工具调用，本节不继续（故意不循环）
  - 用来给学员建立最小 Agent 心智模型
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

SYSTEM = (
    f"你是一个编程助手，当前目录是 {os.getcwd()}。"
    f"用户操作系统：{platform.system()} {platform.release()}。"
    "你可以调用 bash 工具获取真实信息，再给出最终回答。"
    + (
        "在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），避免使用仅 Linux 支持的命令（如 ls、cat）。"
        "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'（后者只搜当前层）。"
        if platform.system() == "Windows"
        else ""
    )
)

TOOLS = [
    {
        "name": "bash",
        "description": "在系统 shell 中执行命令，返回输出。",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    }
]


def run_bash(command: str) -> str:
    dangerous = ["rm -rf /", "format c:", "del /f /s /q c:\\"]
    if any(d in command.lower() for d in dangerous):
        return "错误：危险命令已拦截"
    try:
        r = subprocess.run(
            command,
            shell=True,
            cwd=os.getcwd(),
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


# 只执行单次 tool_use，不进入 while 循环

def single_turn_with_tool(user_query: str):
    messages = [{"role": "user", "content": user_query}]

    # 第 1 次请求：模型可能发起工具调用
    response = client.messages.create(
        model=MODEL,
        system=SYSTEM,
        messages=messages,
        tools=TOOLS,
        max_tokens=2048,
    )

    messages.append({"role": "assistant", "content": response.content})

    if response.stop_reason != "tool_use":
        print("\n\033[32mAI >> \033[0m", end="")
        for block in response.content:
            if hasattr(block, "text"):
                print(block.text)
        return

    # 执行本轮工具调用
    tool_results = []
    for block in response.content:
        if block.type != "tool_use":
            continue
        print(f"\n\033[33m$ {block.input['command']}\033[0m")
        output = run_bash(block.input["command"])
        print(output[:300])
        tool_results.append(
            {
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": output,
            }
        )

    messages.append({"role": "user", "content": tool_results})

    # 第 2 次请求：拿到最终回答（本节到这里结束）
    final_resp = client.messages.create(
        model=MODEL,
        system=SYSTEM,
        messages=messages,
        tools=TOOLS,
        max_tokens=2048,
    )

    print("\n\033[32mAI >> \033[0m", end="")
    text_printed = False
    for block in final_resp.content:
        if hasattr(block, "text"):
            print(block.text)
            text_printed = True

    # 教学提示：如果此时仍然是 tool_use，说明单轮模式的局限
    if final_resp.stop_reason == "tool_use":
        print("\n\033[90m[提示] 模型还想继续调用工具，但本节故意不循环。\033[0m")
    elif not text_printed:
        print("(无文字回复)")


if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("本节是单次 tool use 演示（非循环）。输入 q 退出。")
    print("建议输入：")
    print("  • 现在珠海天气如何？")
    print("  • 当前目录有哪些 Python 文件？")
    print()

    while True:
        try:
            q = input("\033[36m你 >> \033[0m").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break

        if q.lower() in ("q", "quit", "exit", ""):
            print("再见！")
            break

        single_turn_with_tool(q)
        print()
