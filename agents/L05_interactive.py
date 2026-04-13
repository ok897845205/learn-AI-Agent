#!/usr/bin/env python3
"""
L05_interactive.py — 交互式对话（真正的聊天）
================================================

模式：用户在终端持续输入，Agent 持续回复，输入 q 退出

在 L04 多轮对话的基础上加上 while 循环，变成真正的聊天程序。
这个 while 循环，就是下一课（L06）单次 tool use 的前身。
"""

import os

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]
SYSTEM = "你是一个耐心的 AI 助教，用简洁的中文回答问题。回答不超过 3 句话。"


def chat(messages: list) -> str:
    response = client.messages.create(
        model=MODEL,
        system=SYSTEM,
        messages=messages,
        max_tokens=1024,
    )
    return response.content[0].text


if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print("开始聊天（输入 q 退出）")
    print("建议对话：")
    print("  1. 我叫小明，我在学习 AI 开发。")
    print("  2. 你还记得我叫什么名字？我在学什么？")
    print("  → 观察模型如何利用历史记住你")
    print()

    history = []  # 完整对话历史，随着对话增长

    while True:
        try:
            user_input = input("\033[36m你 >> \033[0m").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break

        if user_input.lower() in ("q", "quit", "exit", ""):
            print("再见！")
            break

        # 1. 把用户消息加入历史
        history.append({"role": "user", "content": user_input})

        # 2. 携带完整历史发送请求
        reply = chat(history)

        # 3. 把模型回复也加入历史（下一轮需要它）
        history.append({"role": "assistant", "content": reply})

        print(f"\033[32mAI >> \033[0m{reply}")
        print(f"\033[90m[history: {len(history)} 条消息]\033[0m\n")
