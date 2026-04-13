# AI Agent 入门课程 — 零基础到动手构建

> 适合人群：完全没有 AI 开发经验，但会写 Python 的同学。

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![Anthropic](https://img.shields.io/badge/Anthropic-Claude-blueviolet)](https://www.anthropic.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**关键词**：AI Agent · LLM · Claude · Anthropic · Python · Tool Use · Agent Loop · Prompt Engineering · Function Calling · 大语言模型 · 智能体 · 提示词工程 · 入门教程 · 零基础 · 中文教程

---

## 学习路径（L01–L18）

```
基础篇：   L01 → L02 → L03 → L04 → L05
工具篇：   L06 → L07 → L08
进阶篇：   L09 → L10 → L11
高级篇：   L12 → L13 → L14 → L15 → L16 → L17 → L18
```

### 基础篇（L01–L05）：理解 LLM 与对话

| 步骤 | 文件 | 主题 | 核心收获 |
|------|------|------|----------|
| 1 | `L01_single_turn.py` | 单轮对话 | 最简单的一问一答，messages 只有一条 |
| 2 | `L02_tokens.py` | Token 是什么？ | 理解计费单位与上下文限制的基础 |
| 3 | `L03_prompts.py` | 好提示词的四要素 | 目标、约束、格式、示例：差 vs 好对比实验 |
| 4 | `L04_multi_turn.py` | 多轮对话 | 理解"记忆"来自 messages 历史的累积 |
| 5 | `L05_interactive.py` | 交互式对话 | while 循环驱动终端连续聊天 |

### 工具篇（L06–L08）：让 Agent 有"手"

| 步骤 | 文件 | 主题 | 核心收获 |
|------|------|------|----------|
| 6 | `L06_single_tool_use.py` | 单次 tool use | 不用 while 也能完成一次工具调用闭环 |
| 7 | `L07_agent_loop.py` | Agent 核心循环 | while + tool_use = Agent |
| 8 | `L08_multi_tools.py` | 多工具扩展 | dispatch map + 路径安全沙箱 |

### 进阶篇（L09–L11）：上下文管理与多任务

| 步骤 | 文件 | 主题 | 核心收获 |
|------|------|------|----------|
| 9 | `L09_context_compact.py` | 上下文压缩 | micro compact + auto compact 两层压缩 |
| 10 | `L10_planning.py` | 任务自我规划 | TodoManager + 提醒注入机制 |
| 11 | `L11_subagent.py` | 子 Agent 委托 | 上下文隔离 + 子任务汇报 |

### 高级篇（L12–L18）：工程化 Agent 系统

| 步骤 | 文件 | 主题 | 核心收获 |
|------|------|------|----------|
| 12 | `L12_skill_loading.py` | 技能动态加载 | YAML frontmatter + 两层注入：描述层 + 内容层 |
| 13 | `L13_context_compact_v2.py` | 三层压缩增强 | 新增第三层：模型主动调用 `compact` 工具 |
| 14 | `L14_task_system.py` | 持久化任务系统 | JSON 任务板 + 依赖图（blockedBy/blocks） |
| 15 | `L15_background_tasks.py` | 后台执行与通知队列 | 线程化非阻塞执行 + 通知自动注入循环 |
| 16 | `L16_agent_teams.py` | 多 Agent 团队协作 | MessageBus（JSONL 收件箱）+ TeammateManager |
| 17 | `L17_team_protocols.py` | 团队协议 | 关机握手 FSM + 计划审批 + request_id 关联 |
| 18 | `L18_autonomous_agents.py` | 自主 Agent | 任务看板 + WORK/IDLE 循环 + 身份重注入 |

---

## 环境准备

### 依赖安装

```powershell
pip install -r requirements.txt
```

依赖项：`anthropic>=0.25.0`、`pydantic>=2.10.0`、`python-dotenv>=1.0.0`

### 配置 `.env`

在项目根目录创建 `.env` 文件，填入以下三个变量：

```
ANTHROPIC_BASE_URL=https://...
MODEL_ID=claude-...
ANTHROPIC_API_KEY=sk-ant-...
```

### 按顺序运行

```powershell
# 基础篇
python agents/L01_single_turn.py
python agents/L02_tokens.py
python agents/L03_prompts.py
python agents/L04_multi_turn.py
python agents/L05_interactive.py
# 工具篇
python agents/L06_single_tool_use.py
python agents/L07_agent_loop.py
python agents/L08_multi_tools.py
# 进阶篇
python agents/L09_context_compact.py
python agents/L10_planning.py
python agents/L11_subagent.py
# 高级篇
python agents/L12_skill_loading.py
python agents/L13_context_compact_v2.py
python agents/L14_task_system.py
python agents/L15_background_tasks.py
python agents/L16_agent_teams.py
python agents/L17_team_protocols.py
python agents/L18_autonomous_agents.py
```

---

## 核心概念图谱

### 什么是 LLM？

```
你输入文字  ──→  【大语言模型】  ──→  输出文字
（prompt）         （黑盒数学）       （completion）
```

LLM 本质是一个**函数**：输入一段文字，预测下一段文字。它不运行代码、不上网、不知道现在几点——它只能"说话"。

### 为什么需要 Agent Loop？

```
问题：LLM 说"你去执行一下 ls 命令"，但它自己没有手

解决：我们写代码帮它执行，把结果喂回去，让它继续判断
     ↓
这就是 Agent Loop
```

### 工具（Tool）是什么？

```
工具 = LLM 能"申请调用"的函数
     LLM 说 → {"name": "bash", "input": {"command": "ls"}}
     我们执行 → subprocess.run("ls")
     结果喂回 → LLM 继续思考
```

### 高级篇新增概念（L12–L18）

```
技能加载（L12）：  skills/<name>/SKILL.md  →  按需注入内容（降低 token 消耗）

三层压缩（L13）：  micro(静默) → auto(阈值) → compact工具(主动)

任务系统（L14）：  JSON 任务板  →  blockedBy/blocks 依赖图  →  自动解锁

后台执行（L15）：  background_run  →  daemon线程  →  通知队列  →  注入循环

多Agent团队（L16）：  Lead  →  MessageBus(JSONL)  →  Teammate线程

团队协议（L17）：  ShutdownFSM（握手）  +  PlanReview（审批 + request_id）

自主Agent（L18）：  TaskBoard  →  WORK/IDLE循环  →  身份重注入（防漂移）
```
```

### Agent Loop 核心代码模式（L07 起）

```python
while True:
    response = client.messages.create(model=MODEL, messages=messages, tools=TOOLS)
    messages.append({"role": "assistant", "content": response.content})
    if response.stop_reason != "tool_use":   # 任务完成，退出
        break
    for block in response.content:           # 执行所有工具调用
        if block.type == "tool_use":
            result = TOOL_HANDLERS[block.name](**block.input)
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": block.id, "content": result}
            ]})
```

---

## 每节课的学习建议

1. **先读文件头注释**，看懂代码意图
2. **运行一次**，感受程序行为
3. **改一处**，观察变化（比如改 `SYSTEM` 提示词）
4. **对比前一课**，找到新增的部分（每课都有 `# ★ 本课新增` 标记）

高级篇（L12–L18）每课额外建议：尝试 REPL 快捷命令（`/board`、`/team`、`/fsm`、`/bg` 等）直接观察系统内部状态。

---

## 相关资源 & 延伸阅读

- [Anthropic 官方文档](https://docs.anthropic.com/)
- [Claude API 参考](https://docs.anthropic.com/en/api/)
- [Prompt Engineering 指南](https://docs.anthropic.com/en/docs/build-with-claude/prompt-engineering/overview)
- [Tool Use（Function Calling）文档](https://docs.anthropic.com/en/docs/build-with-claude/tool-use/overview)

---

## Topics

`ai-agent` `llm` `claude` `anthropic` `python` `tool-use` `function-calling` `agent-loop` `prompt-engineering` `chatbot` `multi-turn` `context-management` `subagent` `background-tasks` `multi-agent` `agent-teams` `autonomous-agent` `task-board` `chinese` `tutorial` `beginner`