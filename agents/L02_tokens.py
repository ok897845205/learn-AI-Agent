#!/usr/bin/env python3
"""
L02_tokens.py — Token 是什么？（理解计费与上下文的基础）
=============================================================

Token（词元）是模型处理文字的最小单位。
不等于字，不等于词——是介于两者之间的"碎片"。

  中文：约 1–2 个汉字 ≈ 1 token
  英文：约 3–4 个字符 ≈ 1 token
  数字、标点、代码符号都会单独占 token

为什么要懂 token？
  1. 计费单位：API 按 token 数收费（输入与输出分开计）
  2. 上下文限制：模型"看到"的最大内容量 = 上下文窗口（单位是 token）
  3. 性能：token 越多，响应越慢、越贵

本脚本演示：
  ① 启动时对比几段典型文字的 token 数（中 vs 英、短 vs 长、代码）
  ② 进入交互模式，每次对话显示 input_tokens / output_tokens 实际消耗
"""

import os

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]
SYSTEM = "你是一个耐心的 AI 助教，用简洁的中文回答问题。回答不超过 3 句话。"

# ── 便于演示的颜色常量 ─────────────────────────────────────────────────────────
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
GRAY = "\033[90m"
BOLD = "\033[1m"
RESET = "\033[0m"

# ── Token 计数：优先用 API，不可用时回退本地估算 ─────────────────────────────
_BASELINE_TOKENS: int | None = None
_count_api_ok: bool = True  # 首次失败后置 False，后续直接走本地估算


def _get_baseline() -> int:
    """获取 system prompt 的基线 token 数（缓存，只算一次）。"""
    global _BASELINE_TOKENS
    if _BASELINE_TOKENS is None:
        _BASELINE_TOKENS = client.messages.count_tokens(
            model=MODEL,
            system=SYSTEM,
            messages=[{"role": "user", "content": " "}],
        ).input_tokens
    return _BASELINE_TOKENS


def _estimate_local(text: str) -> int:
    """本地粗估：CJK 字符约 1 token，其余约每 4 字符 1 token。"""
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    return max(1, cjk + (len(text) - cjk + 3) // 4)


def count_tokens_for_text(text: str) -> tuple[int, bool]:
    """
    返回 (token数, is_exact)。
      is_exact=True  → 来自 count_tokens API（精确）
      is_exact=False → 本地字符估算（近似，用于 API 不支持的代理）
    """
    global _count_api_ok
    if _count_api_ok:
        try:
            total = client.messages.count_tokens(
                model=MODEL,
                system=SYSTEM,
                messages=[{"role": "user", "content": text}],
            ).input_tokens
            return total - _get_baseline(), True
        except Exception:
            _count_api_ok = False  # 降级，本轮和后续都走本地估算
    return _estimate_local(text), False


def chat_with_usage(messages: list) -> tuple[str, int, int]:
    """发送 messages，返回 (回复文本, input_tokens, output_tokens)。"""
    response = client.messages.create(
        model=MODEL,
        system=SYSTEM,
        messages=messages,
        max_tokens=1024,
    )
    return (
        response.content[0].text,
        response.usage.input_tokens,
        response.usage.output_tokens,
    )


# ── 启动时演示：对比不同文字的 token 数 ──────────────────────────────────────
DEMO_TEXTS = [
    ("中文短句", "你好世界"),
    ("英文短句", "Hello World"),
    ("中文长句", "人工智能是计算机科学的一个重要分支，致力于研究和开发能够模拟人类智能的系统。"),
    ("英文长句", "Artificial intelligence is an important branch of computer science."),
    ("纯数字", "3.1415926535897932384626"),
    ("Python 代码", "def add(a, b):\n    return a + b"),
    ("emoji", "😀🚀💡🤖"),
]


def show_token_demo() -> None:
    print(f"\n{BOLD}━━━  Token 数量对比演示  ━━━{RESET}")
    print(f"{'文字类型':<12}{'内容':<45}{'token 数':>8}")
    print("─" * 68)

    any_local = False
    for label, text in DEMO_TEXTS:
        n, exact = count_tokens_for_text(text)
        marker = "" if exact else "~"
        if not exact:
            any_local = True
        display = text.replace("\n", "\\n")
        if len(display) > 42:
            display = display[:39] + "..."
        print(f"{label:<12}{CYAN}{display:<45}{RESET}{YELLOW}{marker}{n:>7}{RESET}")

    if any_local:
        print(f"\n{GRAY}（~ 表示本地估算，当前代理不支持 count_tokens API）{RESET}")

    print()
    print(f"{GRAY}规律总结：")
    print(f"  • 中文  ≈ 1–2 字 / token（比英文「贵」）")
    print(f"  • 英文  ≈ 3–4 字符 / token")
    print(f"  • 代码符号（括号/冒号/缩进）也会消耗 token")
    print(f"  • emoji 通常 1 个 ≈ 1–2 token{RESET}")
    print()


# ── 主程序：交互模式，每轮显示 token 消耗 ────────────────────────────────────

if __name__ == "__main__":
    print(f"模型：{MODEL}")
    show_token_demo()

    print(f"{BOLD}━━━  交互模式：每轮显示实际 token 消耗  ━━━{RESET}")
    print("建议输入：")
    print("  用一句话解释什么是机器学习？")
    print("  Write a Python function to reverse a string.")
    print("  用中文和英文各说一句「今天天气很好」，看 token 差距")
    print(f"输入 {YELLOW}q{RESET} 退出\n")

    messages = []
    total_in = 0
    total_out = 0

    while True:
        try:
            user_input = input(f"{CYAN}你 >> {RESET}").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break

        if user_input.lower() in ("q", "quit", "exit", ""):
            print("再见！")
            break

        # ★ 发送前先估算这条消息的 token 数
        try:
            pre_count, exact = count_tokens_for_text(user_input)
            label = "" if exact else "（估算）"
            print(f"{GRAY}[这条消息约 {pre_count} tokens{label}]{RESET}")
        except Exception:
            pass

        messages.append({"role": "user", "content": user_input})
        reply, in_tok, out_tok = chat_with_usage(messages)
        messages.append({"role": "assistant", "content": reply})

        total_in += in_tok
        total_out += out_tok

        print(f"{GREEN}AI >> {RESET}{reply}")
        print(
            f"{GRAY}[本轮消耗  输入 {in_tok} tokens  输出 {out_tok} tokens  "
            f"合计 {in_tok + out_tok} tokens]"
        )
        print(
            f"[累计消耗  输入 {total_in} tokens  输出 {total_out} tokens  "
            f"合计 {total_in + total_out} tokens]{RESET}\n"
        )
