#!/usr/bin/env python3
"""
L03_prompts.py — 好提示词的四要素（对比实验）
================================================

一个好的提示词包含四个要素：

  ① 任务目标  — 明确告诉模型要做什么
  ② 约束条件  — 告诉模型不能做什么 / 必须注意什么
  ③ 输出格式  — 指定格式让结果可直接使用
  ④ 示例(Few-shot) — 给 1–3 个输入输出例子，稳定输出风格

本脚本演示：
  ① 启动时逐要素做"差 vs 好"对比——同样目的，观察加了要素后输出变化
  ② 进入自由练习模式：你来写提示词，尝试加入四要素，看效果
"""

import os

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]

# ── 颜色常量 ──────────────────────────────────────────────────────────────────
RED    = "\033[31m"
GREEN  = "\033[32m"
YELLOW = "\033[33m"
CYAN   = "\033[36m"
GRAY   = "\033[90m"
BOLD   = "\033[1m"
RESET  = "\033[0m"


def ask(prompt: str, max_tokens: int = 512) -> str:
    """无 system prompt 的单次调用，直接用 user 消息观察提示词效果。"""
    response = client.messages.create(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=max_tokens,
    )
    return response.content[0].text


def show_comparison(element: str, desc: str, bad_prompt: str, good_prompt: str) -> None:
    """对同一任务展示「差提示词」与「好提示词」的实际输出对比。"""
    print(f"\n{BOLD}{'─'*64}{RESET}")
    print(f"{BOLD}要素 {element}：{desc}{RESET}")
    print(f"{'─'*64}")

    print(f"\n{RED}【差】 提示词内容：{RESET}")
    print(f"{GRAY}{'╌'*60}")
    print(f"{bad_prompt}")
    print(f"{'╌'*60}{RESET}")
    print(f"{CYAN}  ↳ 模型回复：{RESET}")
    bad_reply = ask(bad_prompt)
    print(f"  {bad_reply.replace(chr(10), chr(10)+'  ')}")

    print(f"\n{GREEN}【好】 提示词内容：{RESET}")
    print(f"{GRAY}{'╌'*60}")
    print(f"{good_prompt}")
    print(f"{'╌'*60}{RESET}")
    print(f"{CYAN}  ↳ 模型回复：{RESET}")
    good_reply = ask(good_prompt)
    print(f"  {good_reply.replace(chr(10), chr(10)+'  ')}")

    input(f"\n{GRAY}→ 按 Enter 继续下一个要素...{RESET}")


# ── 四要素对比数据 ────────────────────────────────────────────────────────────
COMPARISONS = [
    (
        "①",
        "任务目标 — 明确告诉模型要做什么",
        # 差：目标模糊
        "帮我写一篇文章。",
        # 好：受众、字数、主题都清晰
        "帮我写一篇 150 字的产品介绍，目标读者是没有技术背景的中小企业主，"
        "产品是一个用 AI 自动生成会议纪要的工具。",
    ),
    (
        "②",
        "约束条件 — 告诉模型不能做什么",
        # 差：没有任何约束
        "帮我写一篇 150 字的产品介绍，目标读者是没有技术背景的中小企业主，"
        "产品是一个用 AI 自动生成会议纪要的工具。",
        # 好：加了三条约束
        "帮我写一篇 150 字的产品介绍，目标读者是没有技术背景的中小企业主，"
        "产品是一个用 AI 自动生成会议纪要的工具。\n"
        "约束：不要提竞品名称。不要使用「深度学习」「NLP」等技术术语。语气专业但亲切，不要冷漠。",
    ),
    (
        "③",
        "输出格式 — 指定格式让结果可直接使用",
        # 差：没有格式要求，自然语言输出没法程序化处理
        "分析以下用户反馈，告诉我问题类型和优先级：\n"
        "「系统经常在晚上 10 点后变很慢，已经影响到加班的同事了。」",
        # 好：要求 JSON 输出
        "分析以下用户反馈，告诉我问题类型和优先级。\n"
        "输出 JSON 格式，结构为：{\"type\": \"性能/功能/体验/其他\", "
        "\"priority\": \"高/中/低\", \"summary\": \"一句话摘要\"}\n"
        "只输出 JSON，不要其他解释。\n\n"
        "用户反馈：「系统经常在晚上 10 点后变很慢，已经影响到加班的同事了。」",
    ),
    (
        "④",
        "示例(Few-shot) — 给 1–2 个例子稳定输出风格",
        # 差：没有示例，风格不可控
        "将以下产品名称翻译成正式的中文商业名称：\nQuantumLeap\nPixelForge\nNovaSpark",
        # 好：给了 2 个示例，模型能准确理解"正式中文商业名称"的风格
        "将以下产品名称翻译成正式的中文商业名称。\n\n"
        "示例：\n"
        "  DataBridge → 数桥（数据融通平台）\n"
        "  CloudMesh → 云织（分布式云协同系统）\n\n"
        "现在翻译：\n"
        "  QuantumLeap\n"
        "  PixelForge\n"
        "  NovaSpark",
    ),
]


def run_demo() -> None:
    print(f"\n{BOLD}━━━  好提示词的四要素：差 vs 好 对比实验  ━━━{RESET}")
    print(f"{GRAY}每个要素都会实际调用模型，展示加了该要素前后的输出差异。{RESET}")
    input(f"{GRAY}→ 按 Enter 开始第一个要素...{RESET}")

    for args in COMPARISONS:
        show_comparison(*args)

    print(f"\n{BOLD}{'─'*64}{RESET}")
    print(f"{BOLD}四要素总结{RESET}")
    print(f"""
  {YELLOW}① 任务目标{RESET}  明确受众、字数、主题、用途
  {YELLOW}② 约束条件{RESET}  不能提什么、必须注意什么、语气要求
  {YELLOW}③ 输出格式{RESET}  JSON / 列表 / 表格 / 特定模板
  {YELLOW}④ 示例{RESET}     给 1–2 个输入→输出例子，固定风格

  {GRAY}缺一不一定出大问题，但加上后输出质量和稳定性会显著提升。{RESET}
""")


# ── 自由练习模式 ──────────────────────────────────────────────────────────────

def run_practice() -> None:
    print(f"{BOLD}━━━  自由练习：写提示词，看效果  ━━━{RESET}")
    print("试着把下面这个「差提示词」改好，加入四要素：")
    print(f"\n  {RED}起点：「写一封邮件」{RESET}")
    print()
    print("参考改法（不要照抄，自己试试看）：")
    print(f"  {GRAY}帮我写一封给客户经理的邮件，告知项目延期 2 周。")
    print( "  要求：语气正式但不失礼，承认延期原因（需求变更），")
    print( "  给出新的交付日期（4 月 10 日），表达歉意并感谢耐心等待。")
    print( f"  长度不超过 150 字。输出只有邮件正文，不要主题行。{RESET}")
    print()
    print(f"输入 {YELLOW}q{RESET} 退出\n")

    while True:
        try:
            lines = []
            print(f"{CYAN}你的提示词（多行请连续输入，空行提交）>> {RESET}")
            while True:
                line = input()
                if line == "":
                    break
                lines.append(line)
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break

        prompt = "\n".join(lines).strip()
        if prompt.lower() in ("q", "quit", "exit"):
            print("再见！")
            break
        if not prompt:
            continue

        # ★ 本课新增：先自动检查四要素是否都提及
        has_goal       = any(k in prompt for k in ["什么", "为什么", "写", "分析", "翻译", "生成", "总结", "介绍", "邮件", "报告"])
        has_constraint = any(k in prompt for k in ["不要", "不能", "必须", "避免", "禁止", "只", "仅"])
        has_format     = any(k in prompt for k in ["JSON", "列表", "格式", "结构", "字", "行", "条", "输出"])
        has_example    = any(k in prompt for k in ["例如", "示例", "比如", "例：", "→", "样例", "举例"])

        checks = [
            ("① 任务目标", has_goal),
            ("② 约束条件", has_constraint),
            ("③ 输出格式", has_format),
            ("④ 示例    ", has_example),
        ]
        print(f"\n{GRAY}四要素自检（粗略判断，仅供参考）：")
        for name, found in checks:
            mark = f"{GREEN}✓{RESET}{GRAY}" if found else f"{RED}✗{RESET}{GRAY}"
            print(f"  {mark} {name}")
        print(f"{RESET}")

        print(f"{GRAY}{'╌'*60}")
        print(f"你输入的提示词：")
        print(f"{prompt}")
        print(f"{'╌'*60}{RESET}")
        reply = ask(prompt, max_tokens=1024)
        print(f"{CYAN}  ↳ 模型回复：{RESET}")
        print(f"  {reply.replace(chr(10), chr(10)+'  ')}\n")
        print("─" * 64)


# ── 入口 ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print(f"模型：{MODEL}")
    run_demo()
    run_practice()
