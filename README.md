# Issue Arbiter v2.0

第一性原理与反熵增开源 Issue / 架构裁决 Skill，内置三层记忆隔离（L1 全局公理 / L2 项目宪法 / L3 带 TTL 的局部品味池）、零依赖 Python CLI 校验引擎、加固版考古脚本，以及可跨仓库复用的 hardened GitHub Actions 工作流。

First-principles, anti-entropy OSS issue triage & architecture arbitration Agent Skill with 3-tier isolated memory, TTL freshness checks, a zero-dependency Python 3 CLI validator, hardened repo archaeology, and a reusable GitHub Actions workflow.

## 仓库结构 / Repository Layout

```text
issue-arbiter-skill/
├── SKILL.md                             # Skill 主入口（Progressive Disclosure）
├── assets/
│   ├── meta.md                          # L1 全局元方法论（自动挂载至 ~/.issue-arbiter/）
│   └── constitution-example.md          # L2 项目宪法示例
├── references/
│   ├── verdict-templates.md             # 模板 A 内部裁决单 + 模板 B 对外礼貌回复
│   ├── source-tier-rules.md             # 信源分级 + 双路证伪查询 + 过期经验核销
│   └── taste-compaction-guide.md        # 30→≤20 防教条蒸馏规范
├── schemas/
│   └── taste.schema.json                # JSON Schema Draft 2020-12（7 必填 + 可选 source_issue）
├── scripts/
│   ├── init_decisions.sh                # 加固版初始化脚本（交互/静默/局部修补/--reset）
│   ├── repo_archaeology.sh              # 加固版考古脚本（<=150 行硬上限）
│   └── issue_arbiter.py                 # 零依赖 Python 3.9+ CLI 引擎
├── tests/
│   └── test_issue_arbiter.py            # 25 项自动化单元测试与跨脚本互操作测试
└── .github/workflows/
    ├── arbiter-reusable.yml             # 供业务仓库调用的可复用工作流
    └── ci.yml                           # 本仓库 CI 测试与 YAML 校验
```

## 快速接入业务仓库 / Install Into Any GitHub Repo

### 1. 在目标仓库配置 Secret 与权限

- `Settings → Secrets and variables → Actions`：新增 **`ANTHROPIC_API_KEY`**。
- `Settings → Actions → General → Workflow permissions`：勾选 **`Allow GitHub Actions to create and approve pull requests`**（否则 `/arbiter-remember` 提 PR 会报 `403 Forbidden`）。
- 创建触发标签 **`needs-arbiter`**（`arbiter:approved` / `arbiter:deferred` / `arbiter:wontfix` / `arbiter:need-info` 会在首次运行时自动补建）。

### 2. 初始化目标仓库 `.decisions/`

```bash
python3 scripts/issue_arbiter.py init --repo /path/to/repo --stage growth --desc "一句话核心定位"
# 或 Bash 环境：
./scripts/init_decisions.sh --stage growth --desc "一句话核心定位"
```

### 3. 在目标仓库添加 `.github/workflows/arbiter.yml`

```yaml
name: Issue Arbiter

on:
  issues:
    types: [labeled]
  issue_comment:
    types: [created]
  schedule:
    - cron: '0 2 1 */3 *'
  workflow_dispatch:
    inputs:
      issue_number:
        description: "Leave empty for /audit-deferred, or provide an Issue number"
        required: false
        type: string
        default: ""

permissions:
  contents: write
  issues: write
  pull-requests: write
  id-token: write

jobs:
  call-arbiter:
    uses: waterdolphinkiller/issue-arbiter-skill/.github/workflows/arbiter-reusable.yml@main
    with:
      default_stage: growth
      fetch_depth: 100
      issue_number: ${{ inputs.issue_number || '' }}
    secrets:
      ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
```

## 触发方式 / Triggers

- 给 Issue 打上 **`needs-arbiter`** 标签 → 自动执行裁决（内部裁决单写入 Step Summary，温和回复发到 Issue 评论区）。
- 维护者（`OWNER` / `MEMBER` / `COLLABORATOR`）在 Issue 评论区输入 **`/arbiter`** → 手动触发裁决。
- 维护者在 Issue 评论区输入 **`/arbiter-remember <规则说明>`** → 触发 Gate 5，通过 `validate-taste` 强校验后自动提 PR 更新 `.decisions/taste.jsonl`。
- 每季度 1 号 `02:00 UTC` 或无参手动 `workflow_dispatch` → 执行 **`/audit-deferred`** 僵尸议题巡检。

## 安全与三大必避坑 / Security & Key Pitfalls

1. **避免浅克隆考古失明**：`actions/checkout@v4` 默认 `fetch-depth: 1` 会让 `git log -n 5` / `git log -S` 失效，可复用工作流已强制默认 `fetch_depth: 100`（可调为 `0` 全量历史）。
2. **禁止 CI 放开 `Bash(*)` / 全局 `Write`**：`arbitrate` Job 零写权限运行，仅通过 `--allowedTools` 放行只读工具与受信任的 `repo_archaeology.sh` / `issue_arbiter.py` 只读子命令，并通过 `--json-schema` 的 `structured_output` 回传模板 A/B；外部 Issue 正文严格经 `env` + `jq` 隔离。
3. **PR 写入前强校验**：`record-taste` Job 限制工具范围，且在 `create-pull-request@v7` 前强制校验仅 `.decisions/` 变更且通过 `issue_arbiter.py validate-taste --repo . --max-entries 30`；评论触发器同时排除 PR 评论（`!github.event.issue.pull_request`）。

## 本地作为 Agent Skill 安装 / Local Install

将本仓库复制到对应目录即可：

- Windows：`%USERPROFILE%\.gemini\config\skills\issue-arbiter`
- macOS / Linux：`~/.gemini/config/skills/issue-arbiter`

## 测试 / Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT
