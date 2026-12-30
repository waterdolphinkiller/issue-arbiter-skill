# L3 口味账本压缩与防僵化指南（Taste Compaction Guide）

当目标仓库的 `.decisions/taste.jsonl` 达到 **30 条硬上限**时，触发压缩流程，将其精简至 **≤ 20 条**。严禁通过调高上限或静默删改来逃避压缩。

## 1. 反僵化铁律（Anti-Ossification Rule）

L3 规则记录的是**受特定前提约束的工程权衡**，不是脱离语境的绝对教条。提炼规则时，必须保留触发边界（目录/负载/阶段）与物理/维护成本原因，确保未来前提变化时可被证伪与推翻。

- **反面示例（僵化、不可证伪、禁用）**：
  > 永远不要在 Worker 里使用共享内存，容易出问题。
- **正面示例（带前提、动作与成本原因）**：
  > 在 `src/worker/*` 且单任务负载 `< 10MB` 的前提下，禁止引入 `SharedArrayBuffer` 与跨线程锁，因为序列化拷贝耗时 `< 0.5ms`，而 COOP/COEP 响应头会破坏嵌入式宿主环境兼容性。

## 2. 合并与淘汰优先级（Merge & Eviction Priority）

压缩时严格按以下顺序执行：

1. **淘汰已证伪的过期规则**：优先删除经核实已失效的 `[STALE_HYPOTHESIS]` 条目（须符合 [source-tier-rules.md](./source-tier-rules.md) 中的核销铁律，例如上游修复 PR 已合入主干并发布稳定 Release Tag）。
2. **新覆盖旧（Recency Override）**：对同一 `scope` 下语义冲突或重复演进的多条规则，保留 `created_at` 最新的一条，合并其仍然有效的翻转条件。
3. **合并同类项（标准蒸馏公式）**：将多条相邻目录或同类根因的碎片规则合并为一条高密度陈述，严格套用公式：

```text
在 [明确的目录/负载/阶段前提] 下，[禁止/优先做某动作]，因为 [一句话物理/维护成本原因]。
```

> 压缩完成后，必须向维护者展示“保留 / 合并 / 淘汰”的逐条 Diff 清单，**仅在维护者显式确认后**写回 `.decisions/taste.jsonl`（遵循 Human-Override Only 原则）。

## 3. JSONL 字段核对清单

每条记录必须符合 [taste.schema.json](../schemas/taste.schema.json)。

### 必填字段（7 项）

| 字段 | 类型 | 约束与示例 |
| :--- | :--- | :--- |
| `id` | `string` | 仓库内唯一编号，匹配 `^T-[0-9]{2,}$`，如 `"T-01"` |
| `scope` | `string[]` | 非空、去重字符串数组，如 `["src/core/*", "perf"]`；**严禁**裸写 `["*"]` |
| `type` | `string` | 枚举值：`"arch-constraint"` \| `"dependency-ban"` \| `"api-ergonomics"` \| `"runtime-quirk"` |
| `rule` | `string` | 至少 8 字符，遵循第 2 节“前提 + 动作 + 原因”标准蒸馏公式 |
| `created_at` | `string` | ISO 日期 `"YYYY-MM-DD"` |
| `ttl_days` | `integer` | 正整数（1–3650）：`runtime-quirk` / `dependency-ban` 默认 `90`，`arch-constraint` / `api-ergonomics` 默认 `365` |
| `flip_check` | `string` | 至少 4 字符，可量化、可验证的翻转条件（如上游 Release Tag、基准阈值或阶段跃迁） |

### 可选字段（1 项）

| 字段 | 类型 | 约束与示例 |
| :--- | :--- | :--- |
| `source_issue` | `string` | 来源 Issue/PR 编号，如 `"#204"`，用于溯源审计 |

### 格式铁律

- `.decisions/taste.jsonl` 中**严禁出现 `#` 注释行**或空对象。
- 每一非空行必须是一个独立的合法 JSON 对象（UTF-8，LF 换行）。
- 写入或压缩后必须运行 `python ./scripts/issue_arbiter.py validate-taste --repo .`（或同等校验）确保零 Schema 错误。
