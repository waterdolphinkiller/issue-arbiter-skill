#!/usr/bin/env python3
"""Deterministic CI guardrails for Issue Arbiter reusable GitHub Actions workflows.

Subcommands:
  - extract-keyword: Extract one safe search token from payload.json (no flag injection).
  - sanitize-reply: Validate and sanitize Claude structured_output before public posting.
  - apply-taste: Safely apply record-taste structured_output via issue_arbiter.py (no LLM writes).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
ISSUE_ARBITER_PY = SCRIPT_DIR / "issue_arbiter.py"

ALLOWED_STATUSES = {"approved", "deferred", "wontfix", "need-info", "audit-complete"}
ALLOWED_ISSUE_STATUSES = {"approved", "deferred", "wontfix", "need-info"}
ALLOWED_TASTE_TYPES = {"arch-constraint", "dependency-ban", "api-ergonomics", "runtime-quirk"}

FORBIDDEN_PUBLIC_TERMS = [
    "熵增税",
    "ROI不及格",
    "ROI 不及格",
    "伪需求",
    "entropy tax",
]

DANGEROUS_SCHEME_RE = re.compile(r"(?i)\b(?:javascript|data|vbscript|file)\s*:")
SUSPICIOUS_URL_QUERY_RE = re.compile(
    r"(?i)https?://[^\s)>\]\"']*[?&](?:token|key|secret|api_key|password|passwd|auth|cookie)="
)
INSECURE_HTTP_RE = re.compile(r"(?i)\bhttp://(?!localhost\b|127\.0\.0\.1\b)")

# Match @mentions outside fenced/inline code spans (avoid matching email addresses).
MENTION_RE = re.compile(r"(?<![A-Za-z0-9._%+-])@([A-Za-z0-9][A-Za-z0-9_-]{0,38})")

MAX_REPLY_CHARS = 6000
MAX_KEYWORD_CHARS = 48
MAX_TASTE_ENTRIES = 30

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


def _read_json_file(path: pathlib.Path) -> Dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def _write_text_lf(path: pathlib.Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def extract_safe_keyword(title: str) -> str:
    """Return one safe alphanumeric/CJK keyword suitable for repo_archaeology.sh."""
    if not title:
        return ""
    cleaned = re.sub(r"[\x00-\x1f\x7f]", " ", title)
    # Prefer ASCII identifiers/words >= 3 chars or CJK phrases >= 2 chars.
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_./-]{2,}|[\u4e00-\u9fff]{2,}", cleaned)
    for token in tokens:
        candidate = token.lstrip("-").strip("./-_")
        if not candidate:
            continue
        if candidate.lower() in STOPWORDS:
            continue
        return candidate[:MAX_KEYWORD_CHARS]
    return ""


def neutralize_mentions(text: str) -> Tuple[str, int]:
    """Wrap bare @mentions outside markdown code spans/blocks in backticks."""
    if "@" not in text:
        return text, 0

    count = 0
    out_parts: List[str] = []
    # Split fenced code blocks first so we leave them untouched.
    segments = re.split(r"(```[\s\S]*?```)", text)
    for seg_idx, seg in enumerate(segments):
        if seg_idx % 2 == 1:
            out_parts.append(seg)
            continue
        # Split inline code spans within non-fenced text.
        inline_parts = re.split(r"(`[^`\n]*`)", seg)
        for in_idx, part in enumerate(inline_parts):
            if in_idx % 2 == 1:
                out_parts.append(part)
                continue

            def _repl(match: re.Match[str]) -> str:
                nonlocal count
                count += 1
                return f"`@{match.group(1)}`"

            out_parts.append(MENTION_RE.sub(_repl, part))
    return "".join(out_parts), count


def check_and_sanitize_reply(
    structured: Dict[str, Any],
) -> Dict[str, Any]:
    """Validate structured_output and sanitize public_reply_md deterministically."""
    status_raw = str(structured.get("status", "need-info")).strip().lower()
    if status_raw not in ALLOWED_STATUSES:
        status_raw = "need-info"
    public_status = status_raw if status_raw in ALLOWED_ISSUE_STATUSES else "need-info"

    internal_md = str(structured.get("internal_verdict_md", ""))
    public_md = str(structured.get("public_reply_md", ""))

    reasons: List[str] = []
    lower_public = public_md.lower()

    for term in FORBIDDEN_PUBLIC_TERMS:
        if term.lower() in lower_public:
            reasons.append(f"forbidden_term:{term}")

    if DANGEROUS_SCHEME_RE.search(public_md):
        reasons.append("dangerous_url_scheme")

    if SUSPICIOUS_URL_QUERY_RE.search(public_md):
        reasons.append("suspicious_url_query_param")

    if INSECURE_HTTP_RE.search(public_md):
        reasons.append("insecure_http_url")

    if len(public_md) > MAX_REPLY_CHARS:
        reasons.append(f"reply_too_long:{len(public_md)}>{MAX_REPLY_CHARS}")

    sanitized_public, neutralized_count = neutralize_mentions(public_md)

    return {
        "ok": len(reasons) == 0,
        "status": public_status,
        "raw_status": status_raw,
        "reasons": reasons,
        "neutralized_mentions": neutralized_count,
        "internal_verdict_md": internal_md,
        "sanitized_public_reply_md": "" if reasons else sanitized_public,
        "raw_public_reply_preview": sanitized_public[:MAX_REPLY_CHARS],
    }


def cmd_extract_keyword(args: argparse.Namespace) -> int:
    payload = _read_json_file(pathlib.Path(args.payload))
    kw = extract_safe_keyword(str(payload.get("title", "")))
    sys.stdout.write(kw)
    return 0


def cmd_sanitize_reply(args: argparse.Namespace) -> int:
    raw = sys.stdin.read() if args.input == "-" else pathlib.Path(args.input).read_text(encoding="utf-8")
    if not raw.strip():
        print("[ERROR] structured_output is empty.", file=sys.stderr)
        return 1
    try:
        structured = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"[ERROR] structured_output is not valid JSON: {exc}", file=sys.stderr)
        return 1
    if not isinstance(structured, dict):
        print("[ERROR] structured_output must be a JSON object.", file=sys.stderr)
        return 1

    result = check_and_sanitize_reply(structured)
    out_dir = pathlib.Path(args.out_dir)
    _write_text_lf(out_dir / "internal_verdict.md", result["internal_verdict_md"] + ("\n" if result["internal_verdict_md"] and not result["internal_verdict_md"].endswith("\n") else ""))
    _write_text_lf(out_dir / "status.txt", result["status"] + "\n")
    _write_text_lf(
        out_dir / "public_reply.md",
        result["sanitized_public_reply_md"]
        + ("\n" if result["sanitized_public_reply_md"] and not result["sanitized_public_reply_md"].endswith("\n") else ""),
    )
    _write_text_lf(
        out_dir / "public_reply_preview.md",
        result["raw_public_reply_preview"]
        + ("\n" if result["raw_public_reply_preview"] and not result["raw_public_reply_preview"].endswith("\n") else ""),
    )
    report = {
        "ok": result["ok"],
        "status": result["status"],
        "raw_status": result["raw_status"],
        "reasons": result["reasons"],
        "neutralized_mentions": result["neutralized_mentions"],
    }
    _write_text_lf(out_dir / "sanitize_report.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False))
    return 0


def _count_taste_entries(taste_path: pathlib.Path) -> int:
    if not taste_path.is_file():
        return 0
    return sum(1 for line in taste_path.read_text(encoding="utf-8").splitlines() if line.strip())


def cmd_apply_taste(args: argparse.Namespace) -> int:
    raw = sys.stdin.read() if args.input == "-" else pathlib.Path(args.input).read_text(encoding="utf-8")
    if not raw.strip():
        print("[ERROR] record-taste structured_output is empty.", file=sys.stderr)
        return 1
    try:
        structured = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"[ERROR] record-taste structured_output is invalid JSON: {exc}", file=sys.stderr)
        return 1
    if not isinstance(structured, dict):
        print("[ERROR] record-taste structured_output must be a JSON object.", file=sys.stderr)
        return 1

    repo = pathlib.Path(args.repo).resolve()
    taste_path = repo / ".decisions" / "taste.jsonl"
    current_count = _count_taste_entries(taste_path)
    action = str(structured.get("action", "")).strip()

    if action == "needs_compaction" or current_count >= MAX_TASTE_ENTRIES:
        msg = str(structured.get("reason", "")).strip() or (
            f".decisions/taste.jsonl already has {current_count} entries (limit {MAX_TASTE_ENTRIES}); "
            "run manual compaction down to <= 20 entries before adding more."
        )
        print(json.dumps({"applied": False, "status": "needs_compaction", "reason": msg}, ensure_ascii=False))
        return 0

    if action != "add":
        print(f"[ERROR] Unsupported action '{action}' (expected 'add' or 'needs_compaction').", file=sys.stderr)
        return 1

    scope_val = structured.get("scope")
    if not isinstance(scope_val, list) or not scope_val or not all(isinstance(s, str) and s.strip() for s in scope_val):
        print("[ERROR] Invalid 'scope': must be a non-empty list of strings.", file=sys.stderr)
        return 1
    scope_csv = ",".join(s.strip() for s in scope_val)

    rule_type = str(structured.get("type", "")).strip()
    if rule_type not in ALLOWED_TASTE_TYPES:
        print(f"[ERROR] Invalid 'type': '{rule_type}'.", file=sys.stderr)
        return 1

    rule_text = str(structured.get("rule", "")).strip()
    flip_check = str(structured.get("flip_check", "")).strip()
    ttl_days = structured.get("ttl_days")
    source_issue = args.source_issue or str(structured.get("source_issue", "")).strip()

    cmd = [
        sys.executable,
        str(ISSUE_ARBITER_PY),
        "add-taste",
        "--repo",
        str(repo),
        "--human-confirmed",
        "--scope",
        scope_csv,
        "--type",
        rule_type,
        "--rule",
        rule_text,
        "--flip-check",
        flip_check,
    ]
    if ttl_days is not None and not isinstance(ttl_days, bool):
        cmd.extend(["--ttl", str(int(ttl_days))])
    if source_issue:
        cmd.extend(["--source-issue", source_issue])

    res = subprocess.run(cmd, text=True, capture_output=True, encoding="utf-8")
    if res.returncode != 0:
        sys.stderr.write(res.stderr or res.stdout)
        return res.returncode

    val_res = subprocess.run(
        [sys.executable, str(ISSUE_ARBITER_PY), "validate-taste", "--repo", str(repo), "--max-entries", str(MAX_TASTE_ENTRIES)],
        text=True,
        capture_output=True,
        encoding="utf-8",
    )
    if val_res.returncode != 0:
        sys.stderr.write(val_res.stderr or val_res.stdout)
        return val_res.returncode

    print(json.dumps({"applied": True, "status": "added", "source_issue": source_issue}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Deterministic CI guardrails for issue-arbiter workflows.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_kw = sub.add_parser("extract-keyword", help="Extract one safe search keyword from payload.json.")
    p_kw.add_argument("--payload", required=True, help="Path to payload.json")
    p_kw.set_defaults(func=cmd_extract_keyword)

    p_san = sub.add_parser("sanitize-reply", help="Validate and sanitize structured_output before public posting.")
    p_san.add_argument("--input", default="-", help="JSON file path or '-' for stdin")
    p_san.add_argument("--out-dir", required=True, help="Output directory for sanitized artifacts")
    p_san.set_defaults(func=cmd_sanitize_reply)

    p_app = sub.add_parser("apply-taste", help="Apply record-taste structured_output via issue_arbiter.py.")
    p_app.add_argument("--input", default="-", help="JSON file path or '-' for stdin")
    p_app.add_argument("--repo", default=".", help="Target repository path")
    p_app.add_argument("--source-issue", default="", help="Authoritative source issue reference (e.g. #42)")
    p_app.set_defaults(func=cmd_apply_taste)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
