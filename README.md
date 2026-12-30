# Issue Arbiter v2.0

第一性原理与反熵增开源 Issue / 架构裁决 Skill，内置三层记忆隔离（L1 全局公理 / L2 项目宪法 / L3 带 TTL 的局部品味池）、零依赖 Python CLI 校验引擎、加固版考古脚本，以及 **\$0 纯脚本、严格只读（`contents: read`）** 的 GitHub Actions 可复用工作流。

First-principles, anti-entropy OSS issue triage & architecture arbitration Agent Skill with 3-tier isolated memory, TTL freshness checks, a zero-dependency Python 3 CLI validator, hardened repo archaeology, and a **\$0 zero-LLM, read-only** reusable GitHub Actions workflow.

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
│   ├── issue_arbiter.py                 # 零依赖 Python 3.9+ CLI 引擎
│   └── ci_guard.py                      # 纯脚本 CI 辅助（安全关键词提取 + 每周巡检报告渲染）
├── tests/
│   ├── test_issue_arbiter.py            # 25 项自动化单元测试与跨脚本互操作测试
│   └── test_ci_security.py              # 零 LLM / 零 Secret / 只读权限 / SHA 锁定不变量测试
└── .github/workflows/
    ├── arbiter-reusable.yml             # 供业务仓库调用的 $0 纯脚本可复用工作流
    └── ci.yml                           # 本仓库 CI 测试与 YAML 校验
```

## 快速接入业务仓库 / Install Into Any GitHub Repo（\$0，无需任何 Secret）

### 1. 初始化目标仓库 `.decisions/`

```bash
python3 scripts/issue_arbiter.py init --repo /path/to/repo --stage growth --desc "一句话核心定位"
# 或 Bash 环境：
./scripts/init_decisions.sh --stage growth --desc "一句话核心定位"
```

### 2. 在目标仓库添加 `.github/workflows/arbiter.yml`

无需配置任何 API Key、无需勾选 PR 写权限，全程仅需 **`contents: read`**：

```yaml
name: Issue Arbiter

on:
  push:
    branches: [main]
    paths: [".decisions/**"]
  pull_request:
    branches: [main]
    paths: [".decisions/**"]
  issues:
    types: [labeled]
  schedule:
    - cron: '0 2 * * 1'  # 每周一 02:00 UTC（北京时间 10:00）
  workflow_dispatch:
    inputs:
      issue_number:
        description: "Leave empty for weekly audit summary, or provide an Issue number for archaeology dossier"
        required: false
        type: string
        default: ""

permissions:
  contents: read

jobs:
  arbiter:
    uses: waterdolphinkiller/issue-arbiter-skill/.github/workflows/arbiter-reusable.yml@<40-char-sha>
    with:
      fetch_depth: 100
      skill_ref: <40-char-sha>
      issue_number: ${{ inputs.issue_number || '' }}
```

## 工作流职责（全部 \$0、零写权限、零外部 LLM）

- **`validate-decisions`**（`push` / `pull_request` 修改 `.decisions/**`）：运行 `validate-taste` 校验 JSONL Schema、`mount` 解析与 `adr-index` 读取，拦截 `#` 注释行、裸 `"*"` scope、错误字段及超过 30 条硬上限。
- **`weekly-audit`**（每周一 `02:00 UTC` 或无参手动触发）：纯脚本汇总待唤醒 `Defer` 议题、模糊 `Flip Criteria`、已过期 `[STALE_HYPOTHESIS]` 规则与 30 条蒸馏提醒至 Actions Summary；空队列同样 \$0。
- **`archaeology-dossier`**（给 Issue 打 `needs-arbiter` 或手动传 `issue_number`）：以 `fetch-depth: 100` 预跑只读 `mount` + `repo_archaeology.sh`（≤150 行），输出简报到 Actions Summary（不对外留言、不改标签），方便直接复制到本机 Antigravity 中深度裁决。

## 本地作为 Agent Skill 安装 / Local Install

将本仓库复制到对应目录即可，在 Antigravity / Claude Code 中直接提问“用 issue-arbiter 裁决 #N”或 `/audit-deferred` 触发：

- Windows：`%USERPROFILE%\.gemini\config\skills\issue-arbiter`
- macOS / Linux：`~/.gemini/config/skills/issue-arbiter`

## 测试 / Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT
