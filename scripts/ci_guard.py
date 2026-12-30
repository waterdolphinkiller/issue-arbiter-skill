#!/usr/bin/env python3
"""Zero-LLM CI helpers for Issue Arbiter pure-script GitHub Actions workflows.

Subcommands:
  - extract-keyword: Extract one safe search token from payload.json (no flag injection).
  - audit-summary: Render weekly /audit-deferred + stale taste TTL report as Markdown.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any, Dict, List, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

MAX_KEYWORD_CHARS = 48

STOPWORDS = {
    "feat",
    "fix",
    "bug",
    "docs",
    "chore",
    "refactor",
    "perf",
    "test",
    "feature",
    "request",
    "issue",
    "proposal",
    "support",
    "add",
    "update",
    "remove",
    "improve",
    "error",
    "with",
    "from",
    "that",
    "this",
    "for",
    "the",
    "and",
    "not",
    "when",
    "into",
}


def _read_json(path: pathlib.Path) -> Dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def _esc_md_cell(value: Any) -> str:
    return str(value if value is not None else "-").replace("|", "\\|").replace("\n", " ").strip() or "-"


def extract_safe_keyword(title: str) -> str:
    """Return one safe alphanumeric/CJK keyword suitable for repo_archaeology.sh."""
    if not title:
        return ""
    cleaned = re.sub(r"[\x00-\x1f\x7f]", " ", title)
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_./-]{2,}|[\u4e00-\u9fff]{2,}", cleaned)
    for token in tokens:
        candidate = token.lstrip("-").strip("./-_")
        if not candidate:
            continue
        if candidate.lower() in STOPWORDS:
            continue
        return candidate[:MAX_KEYWORD_CHARS]
    return ""


def render_audit_summary(mount_data: Dict[str, Any], audit_data: Dict[str, Any]) -> str:
    """Render a crisp Markdown digest for weekly pure-script /audit-deferred runs."""
    deferred: List[Dict[str, Any]] = list(audit_data.get("deferred_candidates") or [])
    l3 = mount_data.get("l3") or {}
    stale_rules: List[Dict[str, Any]] = list(l3.get("stale_rules") or [])
    compaction_required = bool(l3.get("compaction_required", False))
    total_entries = int(l3.get("total_entries", 0) or 0)
    today = str(mount_data.get("today") or "")

    l2 = mount_data.get("l2") or {}
    project_name = str(l2.get("project_name") or "-")
    stage = str(l2.get("stage") or "mature")
    threshold = l2.get("roi_threshold", 2.5)
    cold_start = bool(mount_data.get("cold_start_needed", False))

    lines: List[str] = [
        f"## Issue Arbiter 每周纯脚本巡检报告（{today or 'today'}）",
        "",
        f"- **仓库**：`{project_name}` | **阶段**：`{stage}`（ROI 阈值 ≥ `{threshold}`） | **成本**：`$0`（纯脚本，无 LLM 调用）",
        f"- **待复核 Defer 议题**：`{len(deferred)}` 条 | **已过期 `[STALE_HYPOTHESIS]` 规则**：`{len(stale_rules)}` 条 | **taste 条数**：`{total_entries}/30`",
    ]

    if cold_start:
        lines.append("- **提示**：尚未检测到 `.decisions/constitution.md`，当前按默认最严 `mature` 兜底。")

    if compaction_required:
        lines.append("- **⚠️ 需要蒸馏**：`.decisions/taste.jsonl` 已达到 **30 条**硬上限，请在本机按 `taste-compaction-guide.md` 压缩至 `≤ 20` 条。")

    if not deferred and not stale_rules and not compaction_required:
        lines.extend(
            [
                "",
                "✅ 本周巡检完成：暂无待唤醒 `Defer` 议题，也无过期 `taste.jsonl` 规则。",
            ]
        )
        return "\n".join(lines) + "\n"

    if deferred:
        lines.extend(
            [
                "",
                "### 待唤醒 / 复核的 Defer 议题（`.decisions/adr-index.md`）",
                "",
                "| ID | Issue/PR | 主题 | 状态 | Flip Criteria（翻转开关） | 提示 |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for item in deferred:
            vague_reasons = list(item.get("vague_reasons") or [])
            warn = "⚠️ 模糊条件" if item.get("vague_flip_criteria") else "✅ 已量化"
            if vague_reasons:
                warn = f"{warn} ({', '.join(vague_reasons)})"
            lines.append(
                f"| {_esc_md_cell(item.get('id'))} "
                f"| {_esc_md_cell(item.get('issue'))} "
                f"| {_esc_md_cell(item.get('topic'))} "
                f"| {_esc_md_cell(item.get('status'))} "
                f"| {_esc_md_cell(item.get('flip_criteria'))} "
                f"| {_esc_md_cell(warn)} |"
            )

    if stale_rules:
        lines.extend(
            [
                "",
                "### 已过期 `[STALE_HYPOTHESIS]` 品味规则（`.decisions/taste.jsonl`）",
                "",
                "| ID | Type | Scope | 过期日 | Flip Check |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for rule in stale_rules:
            scope = rule.get("scope") or []
            scope_str = ", ".join(str(s) for s in scope) if isinstance(scope, list) else str(scope)
            lines.append(
                f"| {_esc_md_cell(rule.get('id'))} "
                f"| {_esc_md_cell(rule.get('type'))} "
                f"| {_esc_md_cell(scope_str)} "
                f"| {_esc_md_cell(rule.get('expires_at'))} "
                f"| {_esc_md_cell(rule.get('flip_check'))} |"
            )

    lines.extend(
        [
            "",
            "> 本机复核：在 Antigravity 中直接说 **`/audit-deferred`**，即可结合最新生态与本机 `issue-arbiter` Skill 完成裁决。",
        ]
    )
    return "\n".join(lines) + "\n"


def cmd_extract_keyword(args: argparse.Namespace) -> int:
    payload = _read_json(pathlib.Path(args.payload))
    sys.stdout.write(extract_safe_keyword(str(payload.get("title", ""))))
    return 0


def cmd_audit_summary(args: argparse.Namespace) -> int:
    mount_data = _read_json(pathlib.Path(args.mount_json))
    audit_data = _read_json(pathlib.Path(args.audit_json))
    sys.stdout.write(render_audit_summary(mount_data, audit_data))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Zero-LLM CI helpers for issue-arbiter workflows.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_kw = sub.add_parser("extract-keyword", help="Extract one safe search keyword from payload.json.")
    p_kw.add_argument("--payload", required=True, help="Path to payload.json")
    p_kw.set_defaults(func=cmd_extract_keyword)

    p_sum = sub.add_parser("audit-summary", help="Render Markdown weekly audit summary from JSON outputs.")
    p_sum.add_argument("--mount-json", required=True, help="Path to mount.json")
    p_sum.add_argument("--audit-json", required=True, help="Path to audit_deferred.json")
    p_sum.set_defaults(func=cmd_audit_summary)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
