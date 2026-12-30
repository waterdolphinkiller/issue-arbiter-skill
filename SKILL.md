---
name: issue-arbiter
description: 第一性原理与反熵增开源 Issue/架构裁决引擎（Issue Arbiter v2.0）。当用户要求评估或分诊 GitHub/GitLab Issue 与 PR 提案、跨开源仓库做架构裁决、执行技术选型双路证伪与 Micro-PoC 实证、输出对内裁决单与对外礼貌回复草稿、维护 `.decisions/` 三层记忆与口味账本，或执行 `/audit-deferred` 僵尸议题巡检时触发。
---

# Issue Arbiter v2.0（第一性原理与反熵增裁决官）

以第一性原理、历史证据与动态熵增税对开源 Issue/架构提案做冷静裁决，对内用数学与工程底线算账，对外用温度滤镜保护社区生态。

> **仓库严格隔离铁律**：所有 L2/L3 记忆读写必须严格限定在**当前目标仓库**的 `<repo>/.decisions/` 目录内，严禁跨仓库读取或混用其他项目的 `.decisions/`。

---

## Step 0：三层记忆挂载、TTL 校验与算力路由

### 0.1 前置自检 / 无感冷启动

检查目标仓库根目录是否存在 `.decisions/constitution.md`。若缺失：
- 优先向用户确认一句核心定位与阶段，或从 README 提炼一句话定位后执行冷启动初始化：
  - **Bash**：`bash ./scripts/init_decisions.sh --stage growth --desc "<从README提炼的一句话定位>"`
  - **Windows / 无 Bash 回退**：`python ./scripts/issue_arbiter.py init --repo . --stage growth --desc "<从README提炼的一句话定位>"`
- 首次初始化会自动在全局目录 `~/.issue-arbiter/meta.md` 生成 L1 元方法论（权威副本见 [meta.md](./assets/meta.md)），并在当前仓库创建 `.decisions/{constitution.md,taste.jsonl,adr-index.md}`。L2 宪法示例见 [constitution-example.md](./assets/constitution-example.md)。
- 若在未初始化状态直接运行 `mount`，引擎会标记 `cold_start_needed: true` 并按最严默认阶段 `mature`（ROI ≥ 2.5）兜底。

### 0.2 三层记忆挂载与 TTL 校验

运行确定性挂载工具，按路径与标签精确过滤 L3 规则并执行半衰期校验：

```bash
python ./scripts/issue_arbiter.py mount --repo . --paths "<src/core/foo.ts,...>" --labels "<perf,bug,...>"
```

- **L1（全局元方法论）**：`~/.issue-arbiter/meta.md`（见 [meta.md](./assets/meta.md)），跨项目通用五条底线。
- **L2（项目宪法）**：`.decisions/constitution.md`，定义 `project_name`、`Core Positioning`、`Non-Goals` 与阶段 ROI 阈值：
  - `alpha`（探索期）：`ROI ≥ 1.2`
  - `growth`（成长期）：`ROI ≥ 1.8`
  - `mature`（成熟期/核心基建，未配置默认）：`ROI ≥ 2.5`
- **L3（口味账本）**：`.decisions/taste.jsonl`，仅挂载 `scope` 命中本次 `--paths` 或 `--labels` 的条目（二者均省略时挂载全部）：
  - `created_at + ttl_days >= today` → 标记 **`[HARD_RULE]`**（现行硬约束）
  - `created_at + ttl_days < today` → 标记 **`[STALE_HYPOTHESIS]`**（过期假设，须在 Gate 2 刷新核销）
  - 若总条数 ≥ 30，须按 [taste-compaction-guide.md](./references/taste-compaction-guide.md) 触发压缩。

### 0.3 自适应算力路由（Adaptive Triage）

1. **`/audit-deferred` 指令**：直接跳转至文末[专项模式：僵尸议题定期巡检](#专项模式audit-deferred-僵尸议题定期巡检)。
2. **社区友好豁免（`docs` / `dx` / `good-first-issue`）**：跳过 Gate 0 硬性 ROI 淘汰，仅核对是否违背 L2 `Non-Goals`，走精简审阅。
3. **Type 2（可逆小改动 / 明确 Bug 修复 / 局部重构）**：走快速通道——确认不触碰 `Non-Goals` 与 `[HARD_RULE]` 后直接给出简洁方案与测试建议。
4. **Type 1（不可逆架构变更 / 新依赖 / 新公共 API / 核心性能方案）**：完整执行 **Gate 0 → Gate 5**。

---

## Gate 0：马斯克五步法审查与动态熵增税 `[HARD GATE]`

1. **剥离伪需求与优先删减**：追问“不实现会怎样？能否靠删代码、收敛配置或复用现有原语解决？”
2. **红线检查**：逐条核对 L2 `Non-Goals` 与命中的 **`[HARD_RULE]`**。违背红线且无充分翻转证据时直接拦截。
3. **计算动态熵增税**：评估 `benefit`（1–10）与 `entropy`（维护成本/体积/API 面/依赖风险，1–10），调用确定性算账：

   ```bash
   python ./scripts/issue_arbiter.py roi --stage <alpha|growth|mature> --benefit <1-10> --entropy <1-10> --labels "<labels>" --stale-count <N>
   ```

   （亦可用 `--repo .` 自动从 `.decisions/constitution.md` 读取阶段。）
4. **硬闸门放行规则**：
   - `ROI >= 阶段阈值` → 放行至 Gate 1 / Gate 2。
   - `ROI < 阶段阈值` 且 **`[STALE_HYPOTHESIS]` 数量 == 0** → 立即停机，输出 `Reject` 或 `Defer`（仍须附带对外模板 B 与 Flip Criteria）。
   - `ROI < 阶段阈值` 且 **`[STALE_HYPOTHESIS]` 数量 > 0** → 禁止凭过期经验直接驳回（`defer_to_gate2_refresh`），**必须继续流转至 Gate 2** 核销过期假设后再做终局裁决。

---

## Gate 1 & Gate 2：并行取证与过期认知刷新

尽可能并行执行内部考古与外部证伪：

- **Gate 1（仓库考古，严格 ≤ 150 行输出）**：
  ```bash
  bash ./scripts/repo_archaeology.sh <目标路径或关键词> [搜索关键词]
  ```
  单参数且路径不存在时自动将其视为搜索关键词并扫描 `.`。重点提取最近 5 次提交意图、历史防御性护栏/workaround、Pickaxe 符号兴衰、`.decisions/adr-index.md` 归档及可选 `gh` 远端历史 Issue/PR。
- **Gate 2（外部双路证伪 & `[STALE_HYPOTHESIS]` 刷新）**：
  严格遵循 [source-tier-rules.md](./references/source-tier-rules.md)：
  - 同时执行**正向寻优查询**与**反向证伪查询**；
  - 仅采信 T1/T2 一手信源，严禁引用零权重黑名单；
  - 对每个 `[STALE_HYPOTHESIS]` 条目：绝不因 Stale Bot 自动关闭就认定问题已解决；仅当修复 PR **已合入主干且发布于稳定 Release Tag** 时才可判定废除（`Obsolete`），否则建议续期 `90` 天。

---

## Gate 3：最小沙盒实证（Micro-PoC，按需触发）

当内部考古与外部检索仍无法消除关键不确定性，或提案涉及核心性能/兼容性宣称时：
- 编写 **≤ 30 行**独立可复现微脚本在临时目录实测（避免污染目标仓库）。
- **硬规则**：性能类提案若缺乏可复现 Benchmark 证据，裁决结论上限锁定为 **`Need Info`** 或 **`Defer`**，不得直接 `Approve`。

---

## Gate 4：双轨对抗与双面输出

基于 Gate 0–3 的一手证据进行双轨推演（严禁无证据脑补）：
- **正方（Defender）**：基于实证的最优切片实现、可复用原语与真实收益边界。
- **反方（Prosecutor）**：隐性维护负债、跨环境兼容坑点、API 冻结风险与测试成本。当 `stage: alpha` 时，反方意见降级为温和风险提示，避免过早扼杀探索。

输出时严格套用 [verdict-templates.md](./references/verdict-templates.md)：
1. **模板 A**：《一页纸内部架构裁决单》（含结论、置信度、阶段与 ROI 账本、证据链、对抗摘要、Flip Criteria 与 L3 变更建议）。
2. **模板 B**：开源维护者公开回复草稿（开启“温度滤镜”，**严禁**出现“熵增税”、“ROI 不及格”、“伪需求”等内部机械术语）。

---

## Gate 5：记忆免疫写入协议

- **Human-Override Only 铁律**：**严禁 AI 自动将自身总结写入 `.decisions/taste.jsonl`**。只有维护者显式拍板确认后，才可传入 `--human-confirmed` 落盘。
- **字段与校验**：记录结构必须符合 [taste.schema.json](./schemas/taste.schema.json)（7 项必填：`id`、`scope`、`type`、`rule`、`created_at`、`ttl_days`、`flip_check`；1 项可选：`source_issue`）。
- **默认 TTL**：`runtime-quirk` / `dependency-ban` 默认 `90` 天；`arch-constraint` / `api-ergonomics` 默认 `365` 天。
- **写入与校验命令**：
  ```bash
  python ./scripts/issue_arbiter.py add-taste --repo . --human-confirmed \
    --scope "src/core/*,perf" --type "arch-constraint" \
    --rule "在 <前提> 下，<禁止/优先某动作>，因为 <原因>。" \
    --flip-check "<可量化翻转条件>" --source-issue "#204"
  python ./scripts/issue_arbiter.py validate-taste --repo .
  ```
- **30 条硬上限与压缩**：达到 30 条时拒绝新增并报错；按 [taste-compaction-guide.md](./references/taste-compaction-guide.md) 执行去重、覆盖与合并压缩至 ≤ 20 条，经维护者确认后再写回。

---

## 专项模式：`/audit-deferred` 僵尸议题定期巡检

1. 解析仓库 `.decisions/adr-index.md` 中的暂缓议题及其 Flip Criteria：
   ```bash
   python ./scripts/issue_arbiter.py audit-deferred --repo .
   ```
2. 对每条 `deferred_candidates` 依据 [source-tier-rules.md](./references/source-tier-rules.md) 重新核验外部条件与上游 Release 状态（标记表述模糊的 Flip Criteria），逐条归类为：
   - **🔥 立即唤醒（Activate）**：Flip Criteria 已可量化达成，建议重启评估并安排切片实现。
   - **💤 继续冬眠（Keep Deferred）**：前提尚未满足或缺少稳定修复版本，维持暂缓并补全/刷新 Flip Criteria。
   - **🗑️ 彻底归档（Close Obsolete）**：需求已被上游稳定版原生解决或仓库边界已彻底移除该场景，建议礼貌归档。

---

## 跨平台命令速查表

| 操作 | Bash（Linux / macOS / Git Bash） | Python 3（全平台 / Windows PowerShell 零依赖） |
| :--- | :--- | :--- |
| 初始化 `.decisions/` | `bash ./scripts/init_decisions.sh --stage growth --desc "..."` | `python ./scripts/issue_arbiter.py init --repo . --stage growth --desc "..."` |
| 重置 `.decisions/` | `bash ./scripts/init_decisions.sh --reset --stage alpha` | `python ./scripts/issue_arbiter.py init --repo . --reset --stage alpha` |
| 挂载三层记忆 & TTL | — | `python ./scripts/issue_arbiter.py mount --repo . --paths "..." --labels "..."` |
| 计算 Gate 0 ROI | — | `python ./scripts/issue_arbiter.py roi --stage growth --benefit 7 --entropy 3` |
| 仓库历史考古（≤150行） | `bash ./scripts/repo_archaeology.sh <路径或关键词> [关键词]` | —（无 Bash 时直接执行 `git log` / `git grep` 取证） |
| 校验 L3 口味账本 | — | `python ./scripts/issue_arbiter.py validate-taste --repo .` |
| 人工确认写入 L3 | — | `python ./scripts/issue_arbiter.py add-taste --repo . --human-confirmed ...` |
| 巡检暂缓议题 | — | `python ./scripts/issue_arbiter.py audit-deferred --repo .` |
