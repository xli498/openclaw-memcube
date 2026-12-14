# OpenClaw MemCube

OpenClaw 记忆治理与轻量诊断参考——三层分层架构、来源/置信度/时效原则，以及一个零外部依赖的只读 Markdown 诊断脚本。它不替代已有记忆插件，也不应形成双写。

## 为什么需要记忆系统

AI Agent 每次对话默认从空白状态开始。这意味着：
- 第 3 次对话时，它还在问你的名字
- 第 10 次对话时，它忘记了第 3 次学到的教训
- 100 次对话后，累积经验为零

MemCube 通过三层记忆架构解决这个问题，灵感来自 MemOS/MemTensor 的分层记忆理念。

## 三层记忆架构

```
L1 痕迹 (Traces)       memory/YYYY-MM-DD.md    原始对话日志
         ↓ 每日积累
L2 模式 (Patterns)     MEMORY.md               提炼后的规律/规则/偏好
         ↓ 跨天提取
L3 世界观 (Models)     skills/ + CORE_RULES.md  可执行的技能代码
```

## 文件结构

```
openclaw-memcube/
├── README.md                # 本文档
├── SKILL.md                 # 核心指令：OpenClaw 技能定义
├── scripts/
│   └── memctl.py            # 记忆控制台（零依赖 Python）
├── skills/                  # 独立的参考 Skill；不由 memctl 执行或安装
└── references/              # 参考资料
```

## 使用前先看

请先阅读[兼容性与记忆治理](./docs/compatibility-and-governance.md)。若运行时已有结构化记忆、对话召回或自动整理组件，默认不要直接安装或启用另一套长期记忆写入链路。

## 安装

```bash
cd ~/.openclaw/workspace/skills
git clone https://github.com/xli498/openclaw-memcube.git memcube
```

仅想先在克隆目录中试用时，不需要安装 Skill：

```bash
git clone https://github.com/xli498/openclaw-memcube.git
cd openclaw-memcube
OPENCLAW_WORKSPACE=/path/to/your/workspace python3 scripts/memctl.py stats
```

安装到 `~/.openclaw/workspace/skills/memcube` 后，以下示例从
`~/.openclaw/workspace` 目录执行；克隆目录试用时，将命令中的
`skills/memcube/scripts/` 替换为 `scripts/`。

## 使用指南

### 指定工作区

`OPENCLAW_WORKSPACE` 用于指定要读取的 OpenClaw 工作区。工具会从该目录读取 `MEMORY.md` 和 `memory/YYYY-MM-DD.md`；未设置时默认使用 `~/.openclaw/workspace`。从克隆目录直接试用时，建议显式指定它：

```bash
OPENCLAW_WORKSPACE=/path/to/your/workspace python3 scripts/memctl.py search "关键词"
```

### memctl.py — 记忆控制台

memctl.py 是一个零依赖、**只读**的 Python 脚本，提供查重、搜索、列表和演化候选检查；它不新增、删除或改写记忆文件。

```bash
# 查重（写入前检查是否已有类似记忆）
python3 skills/memcube/scripts/memctl.py check "用户喜欢用 DeepSeek V4 Pro 模型"

# 输出会列出匹配条目的标题、标签、元数据摘要与相似度；相似度 > 0.7
# 仅表示“值得人工复核”，不是自动写入或合并操作。

# 搜索
python3 skills/memcube/scripts/memctl.py search "代理配置"

# 只搜索当前工作区的 MEMORY.md 结构化条目，不递归扫描其他文件。

# 列出所有记忆
python3 skills/memcube/scripts/memctl.py list

# 输出会区分 active、outdated、archived 和旧格式条目。

# 演化检查（哪些 L1 需要升级到 L2）
python3 skills/memcube/scripts/memctl.py evolve-dry-run

# 检查最近 7 天的 UTF-8 daily notes 是否标记为“已演化”；不会生成候选分数或修改文件。

# 统计
python3 skills/memcube/scripts/memctl.py stats

# 输出总条目、active/outdated/archived、已确认条目、L2/L3 数量和标签分布。
```

### 按行号复核长期记忆

在仓库根目录运行以下示例，只读取夹具的 `MEMORY.md`。

```bash
OPENCLAW_WORKSPACE=fixtures/demo-workspace python3 scripts/memctl.py audit
OPENCLAW_WORKSPACE=fixtures/demo-workspace python3 scripts/memctl.py audit --days 90 --as-of 2026-12-01 --json
```

检查正文是否为空、活跃标题是否重复（忽略大小写与多余空白）、来源、置信度、状态和日期。跳过过时与归档条目。缺省按本地日期检查，不设复核周期。`--days 90` 表示从上次更新（缺省取创建日）满 90 天后提示人工复核。提示不代表记忆已失效，不会改变任何文件。

输出不含标题、正文、标签或来源原文。JSON 的 `findings` 数组包含从 1 开始的行号 `line` 和原因码 `issues`。默认检查完成返回 0，增加 `--strict` 后有待复核条目时返回 1。文件缺失或不可读返回 2，避免将读取失败当成正常空库。

## 记忆记录格式

每条 MEMORY.md 中的记忆使用以下结构：

```markdown
### [标签] 记忆标题  <!-- @confidence @created @updated @source -->
- 核心事实或决策
- 关键细节
- 关联: [相关记忆] | 技能: skill-name
```

元数据：
| 字段 | 含义 | 可选值 |
|------|------|--------|
| `@confidence` | 确信度 | `verified` / `inferred` / `speculative` |
| `@created` | 创建日期 | `YYYY-MM-DD` |
| `@updated` | 更新日期 | `YYYY-MM-DD` |
| `@source` | 信息来源 | `user` / `observed` / `derived` |

## 操作原则

1. **写入前必查重** — 相似度 > 0.7 则合并而非新增
2. **一个记忆一件事** — 避免大块混杂
3. **优先置信度标记** — 不确定的信息标注为 speculative
4. **冲突时以新为准** — 新信息覆盖旧记忆，旧记忆标记为 outdated
5. **可追溯** — L2 记忆应能回溯到 L1 来源

## 配套技能

- **auto-model-router** — 自动判断任务复杂度，路由到合适模型
- **active-push** — 三种推送方案：cron 定时、sessions_send 监测、轻量巡检
- **session-graph** — 会话拓扑思维导图（非列表）

## 生产状态

本仓库不会自行运行、安装或接入 WeChat、QQ Bot、小艺等渠道。它提供的是
只读 Markdown 诊断参考；任何生产接入都必须由使用者在自己的运行环境中审查、
配置并验证。

## 复核协作任务的记忆候选

多智能体协作完成后，可以只导出任务来源、角色和时间。以下为虚构示例，原始需求、模型输出和聊天内容都不需要传入。把 JSON 存为本机的 `candidate.json`，放在 Git 工作树外。

```json
{
  "source": "task:example001",
  "level": "L1",
  "status": "pending_review",
  "completed_at": "2025-01-01T12:00:00.000Z",
  "roles": ["plan", "draft", "review"],
  "confidence": null,
  "expires_at": null,
  "summary": ""
}
```

```bash
OPENCLAW_WORKSPACE=fixtures/demo-workspace python3 scripts/memctl.py review /path/to/candidate.json
```

首次运行会提示缺少摘要、置信度和复核日期。核对原始证据并脱敏后，手动填写 `summary`（最多 1000 字）、`confidence`（verified、inferred、speculative，兼容旧版 0 到 1 数值）和 `expires_at`（未来的 YYYY-MM-DD）。再运行相同命令检查可能重复的记忆行号。退出码 1 表示有待处理项，2 表示输入或工作区不可读，0 表示自动检查未发现问题。结果不回显原文，所有情况都仍需人工确认。工具不会连接外部服务、写入记忆或批准升级，长期记忆只由现有主写入通道维护。

## 记忆层级与跨任务证据

在 MEMORY.md 中，`#` 只分区。`##` 和 `###` 的条目默认按 L2 处理。过去用 `###` 表示 L3 的条目请手动补上 `@level L3`，保留原文。list、search、stats 和 audit 使用同一层级解释。audit 的 levels 包含全部条目，过时和归档条目仍跳过质量检查。

```markdown
### 每次发布前核对样例 <!-- @id note-001 @scope project:demo @level L1 @source_task task:example001 @confidence verified @source user @created 2026-01-01 -->
- 仅保留核实过的脱敏结论。
```

`python3 scripts/memctl.py evolve --tasks` 按作用域、层级、规范化标题分组，只计有效且 verified 的独立来源任务，同一任务只计一次。L1 满 2 项、L2 满 3 项列为人工复核候选，仅输出层级、数量和行号。没有自动升级或写入。普通 evolve 仍扫描最近七份日记，同一日重复短语只计一次。

## License

MIT
