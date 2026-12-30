# 信源分级与外部证伪规范（Source Tier & Falsification Rules）

外部检索不是为了找文章佐证预设结论，而是用高权重一手证据**证伪**幻觉、过期假设与宣传口径。

## 1. 信源采信金字塔

| 等级 | 权重 | 允许采信的信源范围 |
| :--- | :--- | :--- |
| **T1（铁证级）** | 最高 | 目标仓库/上游仓库源码、Git 提交与 PR Merge 记录、正式发布的 Release Tag/Changelog、标准规范原文（RFC / W3C / TC39）、可复现 Micro-PoC 实测输出 |
| **T2（权威级）** | 高 | 上游官方 Issue Tracker 中维护者带复现证据的确认、MDN / Can I Use / 引擎官方实现状态页、权威基准测试仓库原始数据、官方迁移与废弃公告 |
| **T3（参考级）** | 仅辅助线索 | 高赞工程讨论帖、架构复盘文章、已知作者的深度解析；**不可单独作为驳回或批准 Type 1 决策的决定性依据**，须回溯至 T1/T2 核实 |
| **黑名单（零权重）** | **0（严禁引用）** | AI 生成洗稿站/农场博客、无源码无 Benchmark 的软文推广、未经复现的社交媒体情绪贴、已删除或仅由 Stale Bot 自动关闭的孤立 Issue、官方营销 Landing Page 宣传文案 |

## 2. 强制正反双路查询公式（Dual-Query Protocol）

涉及外部技术选型、依赖引入、浏览器/运行时特性或性能宣称时，**必须同时执行**正反两路检索，严禁只搜支持提案的结果：

- **正向寻优查询（验证可行性与最佳实践）**：
  ```text
  "<库名/特性名>" ("official" OR "RFC" OR "release notes" OR "benchmark" OR "migration") <年份/版本号>
  ```
  目标：定位上游正式支持版本、标准规范进度与最小官方推荐写法。

- **反向证伪查询（挖掘坑点、回归与未决缺陷）**：
  ```text
  "<库名/特性名>" (site:github.com "<issues>" OR "memory leak" OR "regression" OR "broken" OR "deprecated" OR "limitation" OR "workaround")
  ```
  目标：找出尚未合入主干的 P0/P1 缺陷、环境兼容性限制、隐性维护成本与社区踩坑记录。

> 输出证据链时，必须标注每条关键外部证据的等级（T1/T2）、发布时间或版本号，避免拿两年前的旧 Bug 当成今天的现状，也避免把尚未发版的实验性分支当成可用能力。

## 3. 过期经验（`[STALE_HYPOTHESIS]`）核销铁律

当 L3 账本中某条规则因 `created_at + ttl_days < today` 被标记为 `[STALE_HYPOTHESIS]` 时，**严禁草率删规则或顺手关闭对应议题**：

1. **严禁仅凭 Stale Bot 关闭判定问题已解决**：上游 Issue 因超时被 bot 自动关闭（`stale` / `wontfix` 无修复提交），不等于根因已修复。
2. **唯一允许判定为 `Obsolete`（废除规则 / 归档议题）的条件**：
   - 修复 PR **已合入上游主干（merged into mainline）**，**并且**
   - 已包含在**正式发布的稳定 Release Tag** 中（附具体版本号与链接），且无已知回退（revert）。
3. **其余情况一律续期（Renew TTL）**：若问题仍 Open、PR 仅停留在 draft/nightly、或缺乏可验证修复证据，应维持原约束并建议为该规则续期 `90` 天（运行时/第三方怪癖）或按阶段确认新边界；在更新 `.decisions/taste.jsonl` 前，仍须获得维护者人工确认。
