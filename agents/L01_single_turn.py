#!/usr/bin/env python3
"""
L01_single_turn.py — 单轮对话（一问一答）
============================================

模式：用户发一条消息 → 模型回复一条 → 结束

这是最基础的用法：messages 列表只有一条消息，
模型读完直接回复，不记得任何上下文。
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
    print("单轮对话模式：每次提问都新建 messages，不保留历史。输入 q 退出。")
    print("建议输入：")
    print("  • 用一句话解释什么是人工智能？")
    print("  • Python 和 Java 的主要区别是什么？")
    print('  • 先问"我喜欢吃苹果"，再问"我喜欢吃什么？"（验证不会记住）')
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

        # 单轮：每次都重建 messages，不带上轮历史
        messages = [{"role": "user", "content": q}]
        reply = chat(messages)
        print(f"\033[32mAI >> \033[0m{reply}\n")
