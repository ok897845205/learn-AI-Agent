#!/usr/bin/env python3
"""
L04_multi_turn.py — 多轮对话（理解"记忆"的本质）
===================================================

模式：多个问答轮次，messages 列表逐轮累积

关键认知：
  模型本身没有记忆。它之所以"记得"你说过的话，
  是因为你每次都把完整的对话历史发过去了。

  第 1 次请求：messages = [用户: "我叫小明"]
  第 2 次请求：messages = [用户: "我叫小明", 助手: "你好小明", 用户: "我叫啥？"]
                ↑ 包含了之前所有内容！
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
    print("多轮对话模式：会保留历史。输入 q 退出。")
    print("建议输入：")
    print("  • 我叫小明，我在学习 Python。")
    print("  • 你还记得我叫什么名字、在学什么吗？")
    print()

    messages = []

    while True:
        try:
            user_input = input("\033[36m你 >> \033[0m").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break

        if user_input.lower() in ("q", "quit", "exit", ""):
            print("再见！")
            break

        # 多轮：历史持续增长
        messages.append({"role": "user", "content": user_input})
        reply = chat(messages)
        print(f"\033[32mAI >> \033[0m{reply}")
        print(f"\033[90m[messages 当前 {len(messages)} 条]\033[0m\n")
        messages.append({"role": "assistant", "content": reply})
