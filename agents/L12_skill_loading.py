#!/usr/bin/env python3
"""
L12_skill_loading.py — 按需加载技能（Skill Loading）
======================================================

本课目标：
  - 理解为什么不能把所有知识都塞进 system prompt
  - 掌握两层技能注入模式
  - 理解 SKILL.md（YAML frontmatter + 正文）的设计

★ 本课新增（对比 L11）：
  1. SkillLoader：扫描 skills/<name>/SKILL.md，解析 frontmatter
  2. 两层注入策略：System prompt 只放名称和描述（便宜），全文按需加载（精准）
  3. load_skill 工具：模型自己决定何时需要某项技能

核心设计：按需加载，而非预先塞满

    system prompt（第 1 层，便宜）：
    ┌──────────────────────────────────────┐
    │ 可用技能：                           │
    │   - pdf：处理 PDF 文件...            │  ← 只有名字和描述
    │   - code-review：代码审查...         │
    └──────────────────────────────────────┘

    模型调用 load_skill("pdf") 后，tool_result（第 2 层）：
    ┌──────────────────────────────────────┐
    │ <skill name="pdf">                   │
    │   完整的 PDF 处理指南                │  ← 真正的知识在这里
    │   步骤 1：...                        │
    │   步骤 2：...                        │
    │ </skill>                             │
    └──────────────────────────────────────┘

技能文件结构（skills/<name>/SKILL.md）：
    ---
    name: pdf
    description: 处理 PDF 文件的方法
    tags: document, parsing
    ---
    ## 如何处理 PDF
    1. 安装 pypdf2 或 pdfplumber...
    2. ...

关键洞察："不要把所有东西塞进 system prompt，按需加载。"
"""

import locale
import os
import platform
import re
import subprocess
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(override=True)

WORKDIR = Path.cwd()
client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]
SKILLS_DIR = WORKDIR / "skills"

_os_hint = (
    "\n在 Windows 系统上请使用 PowerShell 或 cmd 命令（如 dir、type 等），"
    "避免使用仅 Linux 支持的命令（如 ls、cat）。"
    "搜索文件时用 'dir /s /b *.py' 递归查找，而不是 'dir *.py'（后者只搜当前层）。"
    if platform.system() == "Windows"
    else ""
)


# ── ★ SkillLoader：扫描并解析技能文件 ────────────────────────────────────
class SkillLoader:
    """
    扫描 skills/<name>/SKILL.md，提取 YAML frontmatter 和正文。

    skills 字典结构：
      { "pdf": {"meta": {...}, "body": "...", "path": "..."} }
    """

    def __init__(self, skills_dir: Path):
        self.skills_dir = skills_dir
        self.skills: dict = {}
        self._load_all()

    def _load_all(self):
        if not self.skills_dir.exists():
            return
        for f in sorted(self.skills_dir.rglob("SKILL.md")):
            text = f.read_text(encoding="utf-8", errors="replace")
            meta, body = self._parse_frontmatter(text)
            name = meta.get("name", f.parent.name)
            self.skills[name] = {"meta": meta, "body": body, "path": str(f)}

    def _parse_frontmatter(self, text: str) -> tuple:
        """解析 --- 分隔的 YAML frontmatter，返回 (meta dict, body str)。"""
        match = re.match(r"^---\n(.*?)\n---\n(.*)", text, re.DOTALL)
        if not match:
            return {}, text
        meta = {}
        for line in match.group(1).strip().splitlines():
            if ":" in line:
                key, val = line.split(":", 1)
                meta[key.strip()] = val.strip()
        return meta, match.group(2).strip()

    def get_descriptions(self) -> str:
        """第 1 层：仅返回技能名称和描述，用于注入 system prompt。"""
        if not self.skills:
            return "（暂无技能，请在 skills/ 目录下创建 SKILL.md 文件）"
        lines = []
        for name, skill in self.skills.items():
            desc = skill["meta"].get("description", "（无描述）")
            tags = skill["meta"].get("tags", "")
            line = f"  - {name}：{desc}"
            if tags:
                line += f" [{tags}]"
            lines.append(line)
        return "\n".join(lines)

    def get_content(self, name: str) -> str:
        """第 2 层：返回完整技能正文，作为 tool_result 反馈给模型。"""
        skill = self.skills.get(name)
        if not skill:
            available = "、".join(self.skills.keys()) or "（空）"
            return f"错误：未知技能 '{name}'。可用技能：{available}"
        return f'<skill name="{name}">\n{skill["body"]}\n</skill>'


SKILL_LOADER = SkillLoader(SKILLS_DIR)

# 第 1 层：只有技能名称和描述注入 system prompt
SYSTEM = (
    f"你是一个编程助手，工作目录是 {WORKDIR}。\n"
    f"用户操作系统：{platform.system()} {platform.release()}。\n"
    "遇到不熟悉的领域时，先调用 load_skill 加载对应技能，再开始工作。\n\n"
    f"可用技能：\n{SKILL_LOADER.get_descriptions()}"
    + _os_hint
)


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


# ── ★ 派发表：包含 load_skill ─────────────────────────────────────────────
TOOL_HANDLERS = {
    "bash":        lambda **kw: run_bash(kw["command"]),
    "read_file":   lambda **kw: run_read(kw["path"], kw.get("limit")),
    "write_file":  lambda **kw: run_write(kw["path"], kw["content"]),
    "edit_file":   lambda **kw: run_edit(kw["path"], kw["old_text"], kw["new_text"]),
    "load_skill":  lambda **kw: SKILL_LOADER.get_content(kw["name"]),
}

TOOLS = [
    {
        "name": "bash",
        "description": "在系统 shell 中执行命令，返回输出。",
        "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
    },
    {
        "name": "read_file",
        "description": "读取文件内容，可选 limit 参数限制行数。",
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
        "description": "精确替换文件中的某段文字（替换第一个匹配）。",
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
        "name": "load_skill",
        "description": "按名称加载技能的完整知识（第 2 层）。遇到不熟悉领域时先调用此工具。",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "技能名称，需与可用技能列表一致"}},
            "required": ["name"],
        },
    },
]


# ── Agent 循环 ────────────────────────────────────────────────────────────
def agent_loop(messages: list):
    while True:
        response = client.messages.create(
            model=MODEL, system=SYSTEM, messages=messages,
            tools=TOOLS, max_tokens=8000,
        )
        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason != "tool_use":
            # 打印最终文字回复
            for block in response.content:
                if hasattr(block, "text"):
                    print(f"\n\033[32mAI >> \033[0m{block.text}")
            return
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            handler = TOOL_HANDLERS.get(block.name)
            try:
                output = handler(**block.input) if handler else f"未知工具：{block.name}"
            except Exception as e:
                output = f"错误：{e}"
            # 用绿色显示技能加载，黄色显示其他工具
            color = "\033[32m" if block.name == "load_skill" else "\033[33m"
            print(f"{color}[{block.name}]\033[0m {str(output)[:200]}")
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)})
        messages.append({"role": "user", "content": results})


if __name__ == "__main__":
    print(f"模型：{MODEL}")
    print(f"技能目录：{SKILLS_DIR}")
    print(f"已加载技能：{', '.join(SKILL_LOADER.skills.keys()) or '（空，请在 skills/ 目录创建 SKILL.md）'}")
    print("本节演示按需加载技能。输入 q 退出。")
    print("建议输入：")
    print("  • 帮我做一个代码审查（如果有 code-review 技能）")
    print("  • 当前有哪些可用技能？")
    print("  • 创建一个名为 skills/python-tips/SKILL.md 的示例技能文件")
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
        print()
