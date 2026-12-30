#!/usr/bin/env python3
"""Zero-dependency CLI engine for the issue-arbiter v2.0 skill."""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import tomllib  # type: ignore[import-not-found]
except ImportError:  # Python 3.9 / 3.10 fallback
    tomllib = None  # type: ignore[assignment]

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

STAGE_THRESHOLDS: Dict[str, float] = {
    "alpha": 1.2,
    "growth": 1.8,
    "mature": 2.5,
}
ALLOWED_TYPES: Tuple[str, ...] = (
    "arch-constraint",
    "dependency-ban",
    "api-ergonomics",
    "runtime-quirk",
)
REQUIRED_TASTE_FIELDS: Tuple[str, ...] = (
    "id",
    "scope",
    "type",
    "rule",
    "created_at",
    "ttl_days",
    "flip_check",
)
ALLOWED_TASTE_FIELDS = frozenset(REQUIRED_TASTE_FIELDS + ("source_issue",))
DEFAULT_TTL_BY_TYPE: Dict[str, int] = {
    "runtime-quirk": 90,
    "dependency-ban": 90,
    "arch-constraint": 365,
    "api-ergonomics": 365,
}
EXEMPT_LABELS = frozenset({"docs", "dx", "good-first-issue"})
DEFAULT_MAX_ENTRIES = 30
ID_RE = re.compile(r"^T-([0-9]{2,})$")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
ABSOLUTE_PHRASES: Tuple[str, ...] = (
    "永远禁止",
    "绝对禁止",
    "永远不要",
    "never use",
    "always ban",
)
CONDITIONAL_CUES: Tuple[str, ...] = (
    "<=",
    ">=",
    "<",
    ">",
    "当",
    "在",
    "仅",
    "低于",
    "高于",
    "超过",
    "scene",
    "场景",
    "目录",
    "阶段",
    "前提",
)
DEFERRED_STATUS_KEYWORDS: Tuple[str, ...] = ("defer", "暂缓", "pending", "hold")
VAGUE_FLIP_PHRASES: Tuple[str, ...] = (
    "等以后",
    "再看",
    "以后再说",
    "待定",
    "看情况",
    "视情况",
    "later",
    "tbd",
    "todo",
    "someday",
    "eventually",
)
DEFAULT_POSITIONING = (
    "专注于高内聚、低维护负债的核心能力实现（请根据项目实际定位修改）。"
)
EMBEDDED_META_MD = """# L1 Global Meta-Methodology (跨项目通用第一性原理底座)

1. **质疑先于优化**：永远不要完美地实现一个本不该存在的功能；能删代码解决的问题，绝不加配置开关。
2. **反讨好铁律**：面对不合理的 Issue，直言不讳地指出维护负债是对维护者最大的尊重，严禁为了显得“乐于助人”强行拼凑方案。
3. **证据压倒直觉**：历史 `git blame` 伤疤 > 静态代码阅读；可运行微脚本实测 > 技术博客观点；上游源码与 Open Issue > 官方宣传文案。
4. **一切皆有半衰期**：任何技术选型与限制都是特定规模与时间窗口下的局部最优解，所有拒绝与暂缓都必须留下可量化的“翻转开关”。
5. **对事冷酷，对人温和**：内部推理用最严苛的数学与工程底线算账；对外社区沟通保持谦逊、透明与感激。
"""


def _write_text_atomic(path: Path, content: str) -> None:
    """Atomically write UTF-8 LF text to path using a temp file in the same directory."""
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(normalized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _resolve_repo_path(repo_arg: Optional[str], use_git_root: bool = False) -> Path:
    if repo_arg is not None:
        path = Path(repo_arg).expanduser().resolve()
        if not path.exists() or not path.is_dir():
            raise ValueError(f"Repository path does not exist or is not a directory: {path}")
        return path
    cwd = Path.cwd().resolve()
    if use_git_root:
        try:
            proc = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            top = proc.stdout.strip()
            if proc.returncode == 0 and top:
                return Path(top).resolve()
        except OSError:
            pass
        print(
            f"[WARN] Not inside a Git repository; falling back to cwd: {cwd}",
            file=sys.stderr,
        )
    return cwd


def _resolve_global_dir(global_dir_arg: Optional[str]) -> Optional[Path]:
    if global_dir_arg:
        return Path(global_dir_arg).expanduser().resolve()
    try:
        return (Path.home() / ".issue-arbiter").resolve()
    except RuntimeError:
        return None


def _strip_toml_string(raw: str) -> str:
    value = raw.strip()
    if "#" in value and not (
        (value.startswith('"') and value.count('"') >= 2)
        or (value.startswith("'") and value.count("'") >= 2)
    ):
        value = value.split("#", 1)[0].strip()
    if value.startswith('"'):
        m = re.match(r'^"([^"]*)"', value)
        return m.group(1).strip() if m else ""
    if value.startswith("'"):
        m = re.match(r"^'([^']*)'", value)
        return m.group(1).strip() if m else ""
    return value.strip()


def _parse_toml_section_name(text: str, target_sections: Sequence[str]) -> Optional[str]:
    """Section-scoped fallback parser for TOML project name (Python 3.9/3.10)."""
    current_section = ""
    found: Dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        sec_match = re.match(r"^\[+([^\]]+)\]+$", line)
        if sec_match:
            if line.startswith("[["):
                current_section = f"[[{sec_match.group(1).strip()}]]"
            else:
                current_section = sec_match.group(1).strip()
            continue
        if current_section in target_sections:
            kv = re.match(r"^name\s*=\s*(.+)$", line)
            if kv and current_section not in found:
                candidate = _strip_toml_string(kv.group(1))
                if candidate:
                    found[current_section] = candidate
    for section in target_sections:
        if section in found:
            return found[section]
    return None


def _detect_project_name(repo_root: Path) -> str:
    pkg_json = repo_root / "package.json"
    if pkg_json.is_file():
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict) and isinstance(data.get("name"), str):
                name = data["name"].strip()
                if name:
                    return name
        except (OSError, json.JSONDecodeError):
            pass

    cargo_toml = repo_root / "Cargo.toml"
    if cargo_toml.is_file():
        try:
            raw = cargo_toml.read_text(encoding="utf-8-sig")
            if tomllib is not None:
                data = tomllib.loads(raw)
                pkg = data.get("package")
                if isinstance(pkg, dict) and isinstance(pkg.get("name"), str):
                    name = pkg["name"].strip()
                    if name:
                        return name
            else:
                name = _parse_toml_section_name(raw, ("package",))
                if name:
                    return name
        except (OSError, ValueError):
            pass

    pyproject_toml = repo_root / "pyproject.toml"
    if pyproject_toml.is_file():
        try:
            raw = pyproject_toml.read_text(encoding="utf-8-sig")
            if tomllib is not None:
                data = tomllib.loads(raw)
                proj = data.get("project")
                if isinstance(proj, dict) and isinstance(proj.get("name"), str):
                    name = proj["name"].strip()
                    if name:
                        return name
                tool = data.get("tool")
                poetry = tool.get("poetry") if isinstance(tool, dict) else None
                if isinstance(poetry, dict) and isinstance(poetry.get("name"), str):
                    name = poetry["name"].strip()
                    if name:
                        return name
            else:
                name = _parse_toml_section_name(raw, ("project", "tool.poetry"))
                if name:
                    return name
        except (OSError, ValueError):
            pass

    return repo_root.name


def _ensure_global_meta(global_dir: Optional[Path]) -> Tuple[Optional[Path], bool]:
    """Ensure <global-dir>/meta.md exists without overwriting user edits."""
    if global_dir is None:
        return None, False
    meta_path = global_dir / "meta.md"
    if meta_path.is_file():
        return meta_path, False
    asset_meta = Path(__file__).resolve().parent.parent / "assets" / "meta.md"
    if asset_meta.is_file():
        content = asset_meta.read_text(encoding="utf-8")
    else:
        content = EMBEDDED_META_MD
    _write_text_atomic(meta_path, content)
    return meta_path, True


def _build_constitution_md(project_name: str, stage: str, today: str, desc: str) -> str:
    return (
        "# Project Constitution (L2 项目宪法)\n"
        "\n"
        f"- **project_name**: {project_name}\n"
        f"- **stage**: {stage}  # 可选值: alpha (ROI≥1.2) | growth (ROI≥1.8) | mature (ROI≥2.5)\n"
        f"- **initialized_at**: {today}\n"
        "\n"
        "## Core Positioning (核心定位)\n"
        f"{desc}\n"
        "\n"
        "## Non-Goals (明确不做的事 - Gate 0 直接拦截依据)\n"
        "1. （请补充明确不做的第 1 件事，例如：不内置网络重试或持久化存储）\n"
        "2. （请补充明确不做的第 2 件事，例如：不为已停止维护的旧运行时增加兼容体积）\n"
        "3. （请补充明确的物理红线，例如：核心包 Gzip 体积不得超过 XX KB）\n"
    )


def _build_adr_index_md(today: str) -> str:
    return (
        "# ADR & Deferred Decision Index (历史裁决索引)\n"
        "\n"
        "| ID | Date | Issue/PR | Topic | Verdict | Status | Flip Criteria |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        f"| INIT | {today} | - | 初始化 `.decisions/` 三层记忆底座 | - | Active | - |\n"
    )


def _split_csv(value: Optional[str]) -> List[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _parse_iso_date(value: str, label: str = "date") -> dt.date:
    if not DATE_RE.match(value):
        raise ValueError(f"Invalid {label} '{value}': expected YYYY-MM-DD.")
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"Invalid calendar {label} '{value}': {exc}") from exc


def _normalize_posix_path(value: str) -> str:
    normalized = value.strip().replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    normalized = re.sub(r"/{2,}", "/", normalized)
    return normalized


def _scope_entry_matches_path(scope_entry: str, path_value: str) -> bool:
    pat = _normalize_posix_path(scope_entry)
    target = _normalize_posix_path(path_value)
    if not pat or not target:
        return False
    if target == pat:
        return True
    if fnmatch.fnmatchcase(target, pat):
        return True
    if pat.startswith("**/") and fnmatch.fnmatchcase(target, pat[3:]):
        return True
    has_glob = any(ch in pat for ch in "*?[]")
    if not has_glob:
        prefix = pat.rstrip("/")
        if prefix and target.startswith(prefix + "/"):
            return True
    return False


def _scope_entry_matches_label(scope_entry: str, label_value: str) -> bool:
    pat = scope_entry.strip().lower()
    lbl = label_value.strip().lower()
    if not pat or not lbl:
        return False
    return lbl == pat or fnmatch.fnmatchcase(lbl, pat)


def _json_object_no_duplicates(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    obj: Dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON object key '{key}'")
        obj[key] = val
    return obj


def _check_anti_ossification(rule: str, entry_id: str, line_no: Optional[int]) -> Optional[Dict[str, Any]]:
    rule_lower = rule.lower()
    hit = next((phrase for phrase in ABSOLUTE_PHRASES if phrase in rule_lower), None)
    if hit is None:
        return None
    has_digit = bool(re.search(r"\d", rule))
    has_cue = any(cue in rule_lower for cue in CONDITIONAL_CUES)
    if has_digit or has_cue:
        return None
    return {
        "line": line_no,
        "id": entry_id,
        "code": "anti_ossification",
        "message": (
            f"Rule contains absolute phrase '{hit}' without conditional/threshold cues "
            "(digits, <, >, <=, >=, 当/在/仅/低于/高于/超过/场景/目录/阶段/前提). "
            "Prefer conditional formula: 在 [前提] 下，[动作]，因为 [原因]。"
        ),
    }


def validate_taste_entry(
    entry: Any,
    line_no: Optional[int] = None,
    seen_ids: Optional[Dict[str, Optional[int]]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Validate a single decoded taste entry against schemas/taste.schema.json."""
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    def err(msg: str, field: Optional[str] = None) -> None:
        errors.append({"line": line_no, "field": field, "message": msg})

    if not isinstance(entry, dict):
        err("Entry must be a JSON object.")
        return errors, warnings

    for req in REQUIRED_TASTE_FIELDS:
        if req not in entry:
            err(f"Missing required field '{req}'.", req)

    unknown = sorted(k for k in entry.keys() if k not in ALLOWED_TASTE_FIELDS)
    if unknown:
        err(f"Unknown field(s) not allowed by schema: {', '.join(unknown)}.", unknown[0])

    entry_id = entry.get("id")
    if "id" in entry:
        if not isinstance(entry_id, str) or not ID_RE.match(entry_id):
            err("Field 'id' must be a string matching '^T-[0-9]{2,}$'.", "id")
        elif seen_ids is not None:
            if entry_id in seen_ids:
                prev_line = seen_ids[entry_id]
                err(
                    f"Duplicate id '{entry_id}' (already defined on line {prev_line}).",
                    "id",
                )
            else:
                seen_ids[entry_id] = line_no

    scope = entry.get("scope")
    if "scope" in entry:
        if not isinstance(scope, list) or len(scope) == 0:
            err("Field 'scope' must be a non-empty array of strings.", "scope")
        else:
            seen_scope = set()
            for idx, item in enumerate(scope):
                if not isinstance(item, str) or not item.strip():
                    err(f"scope[{idx}] must be a non-empty string.", "scope")
                    continue
                if item == "*" or item.strip() == "*":
                    err(f"scope[{idx}] must not be bare global wildcard '*'.", "scope")
                if item in seen_scope:
                    err(f"Duplicate item '{item}' in 'scope'.", "scope")
                seen_scope.add(item)

    entry_type = entry.get("type")
    if "type" in entry:
        if not isinstance(entry_type, str) or entry_type not in ALLOWED_TYPES:
            err(
                f"Field 'type' must be one of: {', '.join(ALLOWED_TYPES)}.",
                "type",
            )

    rule = entry.get("rule")
    if "rule" in entry:
        if not isinstance(rule, str) or len(rule) < 8:
            err("Field 'rule' must be a string with minLength 8.", "rule")
        else:
            oss_warn = _check_anti_ossification(
                rule, str(entry_id) if isinstance(entry_id, str) else "?", line_no
            )
            if oss_warn:
                warnings.append(oss_warn)

    created_at = entry.get("created_at")
    if "created_at" in entry:
        if not isinstance(created_at, str) or not DATE_RE.match(created_at):
            err("Field 'created_at' must be a string matching YYYY-MM-DD.", "created_at")
        else:
            try:
                dt.date.fromisoformat(created_at)
            except ValueError:
                err(f"Field 'created_at' is not a valid calendar date: '{created_at}'.", "created_at")

    ttl_days = entry.get("ttl_days")
    if "ttl_days" in entry:
        if isinstance(ttl_days, bool) or not isinstance(ttl_days, int):
            err("Field 'ttl_days' must be an integer (boolean is invalid).", "ttl_days")
        elif ttl_days < 1 or ttl_days > 3650:
            err("Field 'ttl_days' must be between 1 and 3650.", "ttl_days")

    flip_check = entry.get("flip_check")
    if "flip_check" in entry:
        if not isinstance(flip_check, str) or len(flip_check) < 4:
            err("Field 'flip_check' must be a string with minLength 4.", "flip_check")

    if "source_issue" in entry:
        source_issue = entry.get("source_issue")
        if not isinstance(source_issue, str) or len(source_issue) < 1:
            err("Optional field 'source_issue' must be a non-empty string.", "source_issue")

    return errors, warnings


def parse_taste_file(
    taste_path: Path,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Parse and validate every line of .decisions/taste.jsonl."""
    entries: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    seen_ids: Dict[str, Optional[int]] = {}

    raw_bytes = taste_path.read_bytes()
    if len(raw_bytes) == 0:
        return entries, errors, warnings

    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        errors.append({"line": None, "field": None, "message": f"File is not valid UTF-8: {exc}"})
        return entries, errors, warnings

    if raw_text.endswith("\n"):
        raw_text = raw_text[:-1]
    lines = raw_text.split("\n")

    for line_no, raw_line in enumerate(lines, start=1):
        if raw_line.endswith("\r"):
            warnings.append(
                {
                    "line": line_no,
                    "id": None,
                    "code": "crlf",
                    "message": "Line ends with CRLF; LF (\\n) is recommended.",
                }
            )
            line = raw_line[:-1]
        else:
            line = raw_line

        stripped = line.strip()
        if not stripped:
            errors.append(
                {
                    "line": line_no,
                    "field": None,
                    "message": "Blank/whitespace-only line is not valid in JSONL.",
                }
            )
            continue
        if stripped.startswith("#"):
            errors.append(
                {
                    "line": line_no,
                    "field": None,
                    "message": "JSONL does not allow '#' comment lines; each line must be one valid JSON object.",
                }
            )
            continue

        try:
            decoded = json.loads(line, object_pairs_hook=_json_object_no_duplicates)
        except (json.JSONDecodeError, ValueError) as exc:
            errors.append(
                {"line": line_no, "field": None, "message": f"Invalid JSON: {exc}"}
            )
            continue

        line_errors, line_warnings = validate_taste_entry(
            decoded, line_no=line_no, seen_ids=seen_ids
        )
        errors.extend(line_errors)
        warnings.extend(line_warnings)
        if not line_errors:
            entries.append(decoded)

    return entries, errors, warnings


def parse_constitution_file(path: Path) -> Dict[str, Any]:
    """Extract metadata, core positioning, and non-goals from constitution.md."""
    raw = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    project_name: Optional[str] = None
    stage_raw: Optional[str] = None
    initialized_at: Optional[str] = None
    core_lines: List[str] = []
    non_goals: List[str] = []
    warnings: List[str] = []

    section: Optional[str] = None
    for line in raw.split("\n"):
        stripped = line.strip()
        if stripped.startswith("## "):
            heading = stripped[3:].strip().lower()
            if heading.startswith("core positioning") or "核心定位" in heading:
                section = "core"
            elif heading.startswith("non-goals") or "明确不做" in heading:
                section = "non_goals"
            else:
                section = "other"
            continue

        if section is None:
            kv = re.match(
                r"^(?:[-*]\s*)?(?:\*\*)?([a-zA-Z0-9_]+)(?:\*\*)?\s*:\s*(.*)$", stripped
            )
            if kv:
                key = kv.group(1).strip().lower()
                val = re.sub(r"\s+#.*$", "", kv.group(2)).strip()
                if key == "project_name":
                    project_name = val
                elif key == "stage":
                    stage_raw = val.lower()
                elif key == "initialized_at":
                    initialized_at = val
        elif section == "core":
            if stripped:
                core_lines.append(stripped)
        elif section == "non_goals":
            item_match = re.match(r"^(?:\d+[.)]|[-*])\s+(.+)$", stripped)
            if item_match:
                non_goals.append(item_match.group(1).strip())

    if stage_raw in STAGE_THRESHOLDS:
        stage = stage_raw
    else:
        if stage_raw:
            warnings.append(
                f"Invalid stage '{stage_raw}' in constitution.md; defaulting safely to 'mature' (ROI>=2.5)."
            )
        else:
            warnings.append(
                "Missing 'stage' in constitution.md; defaulting safely to 'mature' (ROI>=2.5)."
            )
        stage = "mature"

    return {
        "project_name": project_name or path.parent.parent.name,
        "stage": stage,
        "roi_threshold": STAGE_THRESHOLDS[stage],
        "initialized_at": initialized_at,
        "core_positioning": "\n".join(core_lines),
        "non_goals": non_goals,
        "warnings": warnings,
    }


def _split_gfm_row(line: str) -> List[str]:
    """Split a GFM table row on unescaped '|' characters."""
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    # Strip trailing unescaped pipe
    bs_count = 0
    for ch in reversed(text[:-1] if text.endswith("|") else ""):
        if ch == "\\":
            bs_count += 1
        else:
            break
    if text.endswith("|") and bs_count % 2 == 0:
        text = text[:-1]

    cells: List[str] = []
    buf: List[str] = []
    i = 0
    length = len(text)
    while i < length:
        ch = text[i]
        if ch == "\\" and i + 1 < length and text[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "\\":
            if i + 1 < length and text[i + 1] == "\\":
                buf.append("\\")
                i += 2
                continue
        if ch == "|":
            cells.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _is_separator_row(cells: Sequence[str]) -> bool:
    return bool(cells) and all(re.match(r"^:?-+:?$", c.strip()) for c in cells)


def _map_adr_columns(header_cells: Sequence[str]) -> Optional[Dict[str, int]]:
    mapping: Dict[str, int] = {}
    for idx, raw_cell in enumerate(header_cells):
        col = raw_cell.strip().lower()
        if col == "id":
            mapping["id"] = idx
        elif col in ("date", "日期"):
            mapping["date"] = idx
        elif "issue" in col or col == "pr" or "issue/pr" in col:
            mapping["issue"] = idx
        elif col in ("topic", "title", "summary", "主题", "议题", "摘要", "核心结论摘要"):
            mapping["topic"] = idx
        elif col in ("verdict", "decision", "裁决", "结论"):
            mapping["verdict"] = idx
        elif col in ("status", "状态"):
            mapping["status"] = idx
        elif "flip" in col or "翻转" in col:
            mapping["flip_criteria"] = idx
    if "status" in mapping and ("id" in mapping or "issue" in mapping):
        return mapping
    return None


def _check_vague_flip_criteria(text: str) -> Tuple[bool, List[str]]:
    cleaned = text.strip()
    reasons: List[str] = []
    if not cleaned or cleaned.lower() in ("-", "n/a", "none", "无", "—"):
        return True, ["empty_flip_criteria"]
    lower = cleaned.lower()
    for phrase in VAGUE_FLIP_PHRASES:
        if phrase in lower:
            reasons.append(f"vague_phrase:{phrase}")
    if not re.search(r"\d", cleaned):
        reasons.append("missing_quantified_threshold")
    return bool(reasons), reasons


def _print_json(payload: Dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def cmd_init(args: argparse.Namespace) -> int:
    try:
        repo_root = _resolve_repo_path(args.repo, use_git_root=(args.repo is None))
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    decisions_dir = repo_root / ".decisions"
    constitution_path = decisions_dir / "constitution.md"
    taste_path = decisions_dir / "taste.jsonl"
    adr_path = decisions_dir / "adr-index.md"
    today = dt.date.today().isoformat()

    global_dir = _resolve_global_dir(args.global_dir)
    meta_path, meta_created = _ensure_global_meta(global_dir)
    if meta_path is None:
        print(
            "[WARN] Unable to determine home directory; skipping L1 meta.md creation.",
            file=sys.stderr,
        )
    elif meta_created:
        print(f"[INIT] Created L1 global meta: {meta_path}")
    else:
        print(f"[SKIP] L1 global meta already exists: {meta_path}")

    stage = args.stage if args.stage else ("alpha" if args.reset else "growth")
    proj_name = (args.name or "").strip().replace("\r", "") or _detect_project_name(repo_root)
    desc = (args.desc or "").strip().replace("\r", "") or DEFAULT_POSITIONING

    decisions_dir.mkdir(parents=True, exist_ok=True)
    cleared_count = 0

    if constitution_path.is_file() and not args.reset:
        print(f"[SKIP] L2 constitution already exists: {constitution_path}")
        if not taste_path.exists():
            _write_text_atomic(taste_path, "")
            print(f"[INIT] Created missing L3 taste ledger: {taste_path}")
        if not adr_path.exists():
            _write_text_atomic(adr_path, _build_adr_index_md(today))
            print(f"[INIT] Created missing ADR index: {adr_path}")
        print("[DONE] Existing .decisions/ preserved (use --reset to reinitialize).")
        return 0

    if args.reset:
        if taste_path.is_file():
            existing_text = taste_path.read_text(encoding="utf-8", errors="replace")
            cleared_count = sum(1 for ln in existing_text.splitlines() if ln.strip())
        _write_text_atomic(
            constitution_path, _build_constitution_md(proj_name, stage, today, desc)
        )
        _write_text_atomic(taste_path, "")
        _write_text_atomic(adr_path, _build_adr_index_md(today))
        print(
            f"[RESET] Reinitialized {decisions_dir} "
            f"(stage={stage}, cleared_taste_entries={cleared_count})."
        )
    else:
        _write_text_atomic(
            constitution_path, _build_constitution_md(proj_name, stage, today, desc)
        )
        print(f"[INIT] Created L2 constitution: {constitution_path}")
        if not taste_path.exists():
            _write_text_atomic(taste_path, "")
            print(f"[INIT] Created L3 taste ledger: {taste_path}")
        else:
            print(f"[SKIP] Preserved existing L3 taste ledger: {taste_path}")
        if not adr_path.exists():
            _write_text_atomic(adr_path, _build_adr_index_md(today))
            print(f"[INIT] Created ADR index: {adr_path}")
        else:
            print(f"[SKIP] Preserved existing ADR index: {adr_path}")

    print(f"  project_name : {proj_name}")
    print(f"  stage        : {stage} (ROI >= {STAGE_THRESHOLDS[stage]})")
    print(f"  decisions    : {decisions_dir}")
    print("  ├── constitution.md")
    print("  ├── taste.jsonl")
    print("  └── adr-index.md")
    return 0


def cmd_mount(args: argparse.Namespace) -> int:
    try:
        repo_root = _resolve_repo_path(args.repo, use_git_root=False)
        today = _parse_iso_date(args.today, "today") if args.today else dt.date.today()
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    global_dir = _resolve_global_dir(args.global_dir)
    meta_path = (global_dir / "meta.md") if global_dir else None
    l1_exists = bool(meta_path and meta_path.is_file())
    l1_content = meta_path.read_text(encoding="utf-8") if l1_exists and meta_path else ""

    decisions_dir = repo_root / ".decisions"
    constitution_path = decisions_dir / "constitution.md"
    taste_path = decisions_dir / "taste.jsonl"

    warnings: List[str] = []
    errors: List[Dict[str, Any]] = []

    if not l1_exists:
        warnings.append(
            f"L1 global meta not found at {meta_path or '<unknown>'}; run init to create it."
        )

    cold_start_needed = not constitution_path.is_file()
    if cold_start_needed:
        l2 = {
            "project_name": repo_root.name,
            "stage": "mature",
            "roi_threshold": STAGE_THRESHOLDS["mature"],
            "initialized_at": None,
            "core_positioning": "",
            "non_goals": [],
        }
        warnings.append(
            "Missing .decisions/constitution.md — cold_start_needed=true. "
            "Defaulting safely to stage='mature' (ROI>=2.5). "
            "Run init_decisions.sh or 'python issue_arbiter.py init --stage growth --desc \"...\"'."
        )
    else:
        parsed_l2 = parse_constitution_file(constitution_path)
        warnings.extend(parsed_l2.pop("warnings"))
        l2 = parsed_l2

    if taste_path.is_file():
        entries, taste_errors, taste_warnings = parse_taste_file(taste_path)
        errors.extend(taste_errors)
        warnings.extend(w["message"] for w in taste_warnings)
    else:
        entries = []
        if not cold_start_needed:
            warnings.append(f"Missing {taste_path}; treating L3 taste ledger as empty.")

    paths = [_normalize_posix_path(p) for p in _split_csv(args.paths)]
    labels = _split_csv(args.labels)
    scope_filter = "none" if (not paths and not labels) else "active"

    matched_active: List[Dict[str, Any]] = []
    matched_stale: List[Dict[str, Any]] = []
    ignored_rules: List[Dict[str, Any]] = []

    for entry in entries:
        scopes = entry["scope"]
        if scope_filter == "none":
            is_match = True
        else:
            is_match = any(
                _scope_entry_matches_path(s, p) for s in scopes for p in paths
            ) or any(
                _scope_entry_matches_label(s, lbl) for s in scopes for lbl in labels
            )

        if not is_match:
            ignored_rules.append({"id": entry["id"], "scope": scopes})
            continue

        created_date = dt.date.fromisoformat(entry["created_at"])
        expires_at = created_date + dt.timedelta(days=entry["ttl_days"])
        days_remaining = (expires_at - today).days
        enriched = dict(entry)
        enriched["expires_at"] = expires_at.isoformat()
        enriched["days_remaining"] = days_remaining
        if today <= expires_at:
            enriched["tag"] = "[HARD_RULE]"
            enriched["status"] = "active"
            matched_active.append(enriched)
        else:
            enriched["tag"] = "[STALE_HYPOTHESIS]"
            enriched["status"] = "stale"
            matched_stale.append(enriched)

    compaction_required = len(entries) >= DEFAULT_MAX_ENTRIES
    if compaction_required:
        warnings.append(
            f"L3 taste.jsonl has {len(entries)} entries (limit {DEFAULT_MAX_ENTRIES}); "
            "compaction_required=true — compact down to <= 20 entries."
        )

    payload: Dict[str, Any] = {
        "repo": str(repo_root),
        "today": today.isoformat(),
        "cold_start_needed": cold_start_needed,
        "scope_filter": scope_filter,
        "filter_paths": paths,
        "filter_labels": labels,
        "l1": {
            "path": str(meta_path) if meta_path else None,
            "exists": l1_exists,
            "content": l1_content.strip(),
        },
        "l2": l2,
        "l3": {
            "path": str(taste_path),
            "exists": taste_path.is_file(),
            "total_entries": len(entries),
            "compaction_required": compaction_required,
            "matched_active": matched_active,
            "matched_stale": matched_stale,
            "ignored_rules": ignored_rules,
        },
        "errors": errors,
        "warnings": warnings,
    }

    if args.format == "json":
        _print_json(payload)
        return 0

    lines: List[str] = [
        f"# Issue Arbiter Memory Mount (`{repo_root.name}`)",
        f"- **repo**: `{repo_root}`",
        f"- **today**: `{today.isoformat()}`",
        f"- **cold_start_needed**: `{str(cold_start_needed).lower()}`",
        f"- **scope_filter**: `{scope_filter}`"
        + (f" (paths={paths}, labels={labels})" if scope_filter == "active" else ""),
        "",
        "## L1 Global Meta",
    ]
    if l1_exists:
        lines.append(l1_content.strip())
    else:
        lines.append(f"- Missing `{meta_path}`")

    lines.extend(
        [
            "",
            "## L2 Project Constitution",
            f"- **project_name**: `{l2['project_name']}`",
            f"- **stage**: `{l2['stage']}` (ROI >= `{l2['roi_threshold']}`)",
            f"- **initialized_at**: `{l2['initialized_at'] or '-'}`",
            f"- **core_positioning**: {l2['core_positioning'] or '-'}",
            "- **non_goals**:",
        ]
    )
    if l2["non_goals"]:
        for idx, goal in enumerate(l2["non_goals"], start=1):
            lines.append(f"  {idx}. {goal}")
    else:
        lines.append("  - (none declared)")

    lines.extend(
        [
            "",
            "## L3 Taste Ledger",
            f"- **total_entries**: `{len(entries)}` / `{DEFAULT_MAX_ENTRIES}`"
            + (" **[COMPACTION_REQUIRED]**" if compaction_required else ""),
            f"- **matched_active** (`[HARD_RULE]`): `{len(matched_active)}`",
            f"- **matched_stale** (`[STALE_HYPOTHESIS]`): `{len(matched_stale)}`",
            f"- **ignored_rules**: `{len(ignored_rules)}`",
        ]
    )
    if matched_active:
        lines.append("\n### Active `[HARD_RULE]`")
        for r in matched_active:
            lines.append(
                f"- **[HARD_RULE] `{r['id']}`** ({r['type']}, scope={r['scope']}, "
                f"expires `{r['expires_at']}`): {r['rule']} | flip_check: {r['flip_check']}"
            )
    if matched_stale:
        lines.append(
            "\n### Expired `[STALE_HYPOTHESIS]` (MUST NOT auto-reject in Gate 0 — proceed to Gate 2!)"
        )
        for r in matched_stale:
            lines.append(
                f"- **[STALE_HYPOTHESIS] `{r['id']}`** ({r['type']}, scope={r['scope']}, "
                f"expired `{r['expires_at']}`): {r['rule']} | flip_check: {r['flip_check']}"
            )
    if ignored_rules:
        ids = ", ".join(r["id"] for r in ignored_rules)
        lines.append(f"\n- Ignored out-of-scope rules: `{ids}`")

    if errors:
        lines.append("\n## Errors")
        for e in errors:
            loc = f"line {e['line']}" if e["line"] is not None else "file"
            lines.append(f"- [{loc}] {e['message']}")
    if warnings:
        lines.append("\n## Warnings")
        for w in warnings:
            lines.append(f"- {w}")

    print("\n".join(lines))
    return 0


def cmd_roi(args: argparse.Namespace) -> int:
    if not math.isfinite(args.benefit) or not (1.0 <= args.benefit <= 10.0):
        print(f"[ERROR] --benefit must be between 1 and 10 (got {args.benefit}).", file=sys.stderr)
        return 2
    if not math.isfinite(args.entropy) or not (1.0 <= args.entropy <= 10.0):
        print(f"[ERROR] --entropy must be between 1 and 10 (got {args.entropy}).", file=sys.stderr)
        return 2
    if args.stale_count < 0:
        print(f"[ERROR] --stale-count must be >= 0 (got {args.stale_count}).", file=sys.stderr)
        return 2

    stage = args.stage
    stage_source = "flag"
    if stage is None:
        if args.repo is None:
            print(
                "[ERROR] Provide --stage (alpha|growth|mature) or --repo to read stage from constitution.md.",
                file=sys.stderr,
            )
            return 2
        try:
            repo_root = _resolve_repo_path(args.repo, use_git_root=False)
        except ValueError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
        const_path = repo_root / ".decisions" / "constitution.md"
        if const_path.is_file():
            stage = parse_constitution_file(const_path)["stage"]
            stage_source = str(const_path)
        else:
            stage = "mature"
            stage_source = "default_missing_constitution"

    labels = _split_csv(args.labels)
    matched_exempt = [lbl for lbl in labels if lbl.lower() in EXEMPT_LABELS]
    threshold = STAGE_THRESHOLDS[stage]
    roi_raw = args.benefit / args.entropy
    roi_val = round(roi_raw, 2)

    if matched_exempt:
        decision = "exempt_gate0"
        reason = (
            f"Community-friendly label exemption ({', '.join(matched_exempt)}): "
            "skip hard ROI rejection, but still verify L2 NON_GOALS."
        )
    elif roi_raw >= threshold - 1e-9:
        decision = "pass"
        reason = f"ROI {roi_val:.2f} >= threshold {threshold:.1f} for stage '{stage}'; proceed to Gate 1/2."
    elif args.stale_count > 0:
        decision = "defer_to_gate2_refresh"
        reason = (
            f"ROI {roi_val:.2f} < threshold {threshold:.1f}, but {args.stale_count} "
            "[STALE_HYPOTHESIS] rule(s) remain unverified; MUST proceed to Gate 2 refresh before rejecting."
        )
    else:
        decision = "reject_or_defer"
        reason = (
            f"HARD GATE triggered: ROI {roi_val:.2f} < threshold {threshold:.1f} "
            f"for stage '{stage}' with no stale rules; stop further reasoning and emit Reject/Defer."
        )

    payload: Dict[str, Any] = {
        "stage": stage,
        "stage_source": stage_source,
        "benefit": args.benefit,
        "entropy": args.entropy,
        "roi": roi_val,
        "threshold": threshold,
        "labels": labels,
        "exempt_labels": matched_exempt,
        "stale_count": args.stale_count,
        "decision": decision,
        "reason": reason,
    }

    if args.format == "json":
        _print_json(payload)
        return 0

    lines = [
        "# Gate 0 Dynamic Entropy Tax (ROI)",
        f"- **stage**: `{stage}` (threshold: `{threshold:.1f}`, source: `{stage_source}`)",
        f"- **formula**: `收益 {args.benefit:g}/10 ÷ 熵增 {args.entropy:g}/10 = ROI {roi_val:.2f}`",
        f"- **labels**: `{labels}`" + (f" (exempt: `{matched_exempt}`)" if matched_exempt else ""),
        f"- **stale_count**: `{args.stale_count}`",
        f"- **decision**: `{decision}`",
        f"- **reason**: {reason}",
    ]
    print("\n".join(lines))
    return 0


def cmd_validate_taste(args: argparse.Namespace) -> int:
    if args.max_entries < 1:
        print(f"[ERROR] --max-entries must be >= 1 (got {args.max_entries}).", file=sys.stderr)
        return 2
    try:
        repo_root = _resolve_repo_path(args.repo, use_git_root=False)
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    taste_path = repo_root / ".decisions" / "taste.jsonl"
    if not taste_path.is_file():
        payload = {
            "repo": str(repo_root),
            "path": str(taste_path),
            "valid": False,
            "entry_count": 0,
            "max_entries": args.max_entries,
            "needs_compaction": False,
            "errors": [{"line": None, "field": None, "message": f"File not found: {taste_path}"}],
            "warnings": [],
        }
        if args.format == "json":
            _print_json(payload)
        else:
            print(f"[ERROR] File not found: {taste_path}", file=sys.stderr)
        return 1

    entries, errors, warnings = parse_taste_file(taste_path)
    needs_compaction = len(entries) > args.max_entries
    if needs_compaction:
        errors.append(
            {
                "line": None,
                "field": None,
                "message": (
                    f"Entry count {len(entries)} exceeds max_entries {args.max_entries} "
                    "(needs_compaction: compact down to <= 20 entries)."
                ),
            }
        )
    elif len(entries) == args.max_entries:
        warnings.append(
            {
                "line": None,
                "id": None,
                "code": "at_limit",
                "message": (
                    f"Entry count reached limit ({len(entries)}/{args.max_entries}); "
                    "compact down to <= 20 entries before adding new rules."
                ),
            }
        )

    valid = len(errors) == 0
    payload = {
        "repo": str(repo_root),
        "path": str(taste_path),
        "valid": valid,
        "entry_count": len(entries),
        "max_entries": args.max_entries,
        "needs_compaction": needs_compaction,
        "errors": errors,
        "warnings": warnings,
    }

    if args.format == "json":
        _print_json(payload)
        return 0 if valid else 1

    status_label = "PASS" if valid else "FAIL"
    lines = [
        f"# Validate Taste Ledger: {status_label}",
        f"- **path**: `{taste_path}`",
        f"- **entry_count**: `{len(entries)}` / `{args.max_entries}`",
        f"- **needs_compaction**: `{str(needs_compaction).lower()}`",
    ]
    if errors:
        lines.append("\n## Errors")
        for e in errors:
            loc = f"line {e['line']}" if e["line"] is not None else "file"
            field = f" ({e['field']})" if e.get("field") else ""
            lines.append(f"- [{loc}]{field} {e['message']}")
    if warnings:
        lines.append("\n## Warnings")
        for w in warnings:
            loc = f"line {w['line']}" if w.get("line") is not None else "file"
            wid = f" {w['id']}" if w.get("id") else ""
            lines.append(f"- [{loc}{wid}] {w['message']}")
    print("\n".join(lines))
    return 0 if valid else 1


def _next_taste_id(entries: Sequence[Dict[str, Any]]) -> str:
    max_num = 0
    for entry in entries:
        m = ID_RE.match(str(entry.get("id", "")))
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"T-{max_num + 1:02d}"


def cmd_add_taste(args: argparse.Namespace) -> int:
    if not args.human_confirmed:
        msg = (
            "Gate 5 Human-Override Only: refusing to write .decisions/taste.jsonl "
            "without explicit --human-confirmed flag."
        )
        if args.format == "json":
            _print_json({"written": False, "error": msg})
        else:
            print(f"[REFUSED] {msg}", file=sys.stderr)
        return 1

    try:
        repo_root = _resolve_repo_path(args.repo, use_git_root=False)
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    decisions_dir = repo_root / ".decisions"
    if not decisions_dir.is_dir():
        msg = f"Directory not found: {decisions_dir}. Run 'init' first."
        if args.format == "json":
            _print_json({"written": False, "error": msg})
        else:
            print(f"[ERROR] {msg}", file=sys.stderr)
        return 1

    taste_path = decisions_dir / "taste.jsonl"
    existing_entries: List[Dict[str, Any]] = []
    if taste_path.is_file():
        existing_entries, existing_errors, _ = parse_taste_file(taste_path)
        if existing_errors:
            msg = (
                f"Existing {taste_path} has {len(existing_errors)} validation error(s); "
                "fix corruption before adding new entries."
            )
            if args.format == "json":
                _print_json({"written": False, "error": msg, "errors": existing_errors})
            else:
                print(f"[ERROR] {msg}", file=sys.stderr)
                for e in existing_errors:
                    print(f"  - line {e['line']}: {e['message']}", file=sys.stderr)
            return 1

    if len(existing_entries) >= DEFAULT_MAX_ENTRIES:
        msg = (
            f"Hard limit reached ({len(existing_entries)}/{DEFAULT_MAX_ENTRIES}); "
            "compact .decisions/taste.jsonl down to <= 20 entries before adding new rules."
        )
        if args.format == "json":
            _print_json({"written": False, "error": msg})
        else:
            print(f"[REFUSED] {msg}", file=sys.stderr)
        return 1

    entry_id = args.id if args.id is not None else _next_taste_id(existing_entries)
    scopes = [s.strip() for s in args.scope.split(",") if s.strip()]
    ttl = args.ttl if args.ttl is not None else DEFAULT_TTL_BY_TYPE.get(args.type, 90)
    created_at = args.created_at if args.created_at is not None else dt.date.today().isoformat()

    new_entry: Dict[str, Any] = {
        "id": entry_id,
        "scope": scopes,
        "type": args.type,
        "rule": args.rule,
        "created_at": created_at,
        "ttl_days": ttl,
        "flip_check": args.flip_check,
    }
    if args.source_issue is not None:
        new_entry["source_issue"] = args.source_issue

    seen_ids: Dict[str, Optional[int]] = {
        e["id"]: idx + 1 for idx, e in enumerate(existing_entries)
    }
    entry_errors, entry_warnings = validate_taste_entry(
        new_entry, line_no=len(existing_entries) + 1, seen_ids=seen_ids
    )
    if entry_errors:
        if args.format == "json":
            _print_json({"written": False, "errors": entry_errors, "warnings": entry_warnings})
        else:
            print("[ERROR] New taste entry failed schema validation:", file=sys.stderr)
            for e in entry_errors:
                print(f"  - ({e.get('field') or 'entry'}) {e['message']}", file=sys.stderr)
        return 1

    lines = [json.dumps(e, ensure_ascii=False) for e in existing_entries]
    lines.append(json.dumps(new_entry, ensure_ascii=False))
    _write_text_atomic(taste_path, "\n".join(lines) + "\n")

    if args.format == "json":
        _print_json(
            {
                "written": True,
                "path": str(taste_path),
                "entry": new_entry,
                "entry_count": len(lines),
                "warnings": entry_warnings,
            }
        )
        return 0

    print(
        f"[ADDED] {entry_id} -> {taste_path} ({len(lines)}/{DEFAULT_MAX_ENTRIES})"
    )
    print(json.dumps(new_entry, ensure_ascii=False))
    for w in entry_warnings:
        print(f"[WARN] {w['message']}", file=sys.stderr)
    return 0


def cmd_audit_deferred(args: argparse.Namespace) -> int:
    try:
        repo_root = _resolve_repo_path(args.repo, use_git_root=False)
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    adr_path = repo_root / ".decisions" / "adr-index.md"
    if not adr_path.is_file():
        msg = f"File not found: {adr_path}"
        if args.format == "json":
            _print_json({"repo": str(repo_root), "path": str(adr_path), "error": msg})
        else:
            print(f"[ERROR] {msg}", file=sys.stderr)
        return 1

    raw = adr_path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    default_cols = {
        "id": 0,
        "date": 1,
        "issue": 2,
        "topic": 3,
        "verdict": 4,
        "status": 5,
        "flip_criteria": 6,
    }
    col_map: Optional[Dict[str, int]] = None
    in_table = False

    meta_rows: List[Dict[str, Any]] = []
    deferred_candidates: List[Dict[str, Any]] = []
    other_records: List[Dict[str, Any]] = []

    for line in raw.split("\n"):
        stripped = line.strip()
        if not stripped.startswith("|") or stripped.count("|") < 2:
            in_table = False
            col_map = None
            continue
        cells = _split_gfm_row(stripped)
        if _is_separator_row(cells):
            continue
        if not in_table:
            mapped = _map_adr_columns(cells)
            if mapped is not None:
                col_map = mapped
                in_table = True
                continue
            col_map = default_cols
            in_table = True

        active_map = col_map or default_cols

        def cell(key: str) -> str:
            idx = active_map.get(key)
            if idx is None or idx >= len(cells):
                return ""
            return cells[idx]

        record: Dict[str, Any] = {
            "id": cell("id"),
            "date": cell("date"),
            "issue": cell("issue"),
            "topic": cell("topic"),
            "verdict": cell("verdict"),
            "status": cell("status"),
            "flip_criteria": cell("flip_criteria"),
        }
        if record["id"].strip().upper() == "INIT":
            meta_rows.append(record)
            continue

        status_lower = record["status"].lower()
        if any(kw in status_lower for kw in DEFERRED_STATUS_KEYWORDS):
            is_vague, reasons = _check_vague_flip_criteria(record["flip_criteria"])
            record["vague_flip_criteria"] = is_vague
            record["vague_reasons"] = reasons
            deferred_candidates.append(record)
        else:
            other_records.append(record)

    payload: Dict[str, Any] = {
        "repo": str(repo_root),
        "path": str(adr_path),
        "counts": {
            "deferred_candidates": len(deferred_candidates),
            "vague_deferred": sum(1 for r in deferred_candidates if r["vague_flip_criteria"]),
            "other_records": len(other_records),
            "meta_rows": len(meta_rows),
        },
        "deferred_candidates": deferred_candidates,
        "other_records": other_records,
        "meta_rows": meta_rows,
    }

    if args.format == "json":
        _print_json(payload)
        return 0

    lines = [
        f"# Audit Deferred Decisions (`{repo_root.name}`)",
        f"- **path**: `{adr_path}`",
        f"- **deferred_candidates**: `{len(deferred_candidates)}` "
        f"(vague flip criteria: `{payload['counts']['vague_deferred']}`)",
        f"- **other_records**: `{len(other_records)}`",
        f"- **meta_rows**: `{len(meta_rows)}`",
        "",
        "## Deferred Candidates",
    ]
    if deferred_candidates:
        for r in deferred_candidates:
            badge = " **[VAGUE_FLIP_CRITERIA]**" if r["vague_flip_criteria"] else ""
            lines.append(
                f"- **`{r['id']}`** ({r['issue'] or '-'}, `{r['date'] or '-'}`, "
                f"status=`{r['status']}`){badge}: {r['topic']} | Flip Criteria: {r['flip_criteria'] or '-'}"
            )
            if r["vague_reasons"]:
                lines.append(f"  - flags: {', '.join(r['vague_reasons'])}")
    else:
        lines.append("- (none)")

    if other_records:
        lines.append("\n## Other Records")
        for r in other_records:
            lines.append(
                f"- `{r['id']}` ({r['status']} / {r['verdict'] or '-'}): {r['topic']}"
            )

    print("\n".join(lines))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="issue_arbiter.py",
        description="Zero-dependency CLI engine for issue-arbiter v2.0.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize .decisions/ three-tier memory.")
    p_init.add_argument("--repo", default=None, help="Target repo path (default: git root or cwd).")
    p_init.add_argument("--stage", choices=("alpha", "growth", "mature"), default=None)
    p_init.add_argument("--name", default=None, help="Override detected project name.")
    p_init.add_argument("--desc", default=None, help="One-line core positioning description.")
    p_init.add_argument("--reset", action="store_true", help="Reset .decisions/ files cleanly.")
    p_init.add_argument("--global-dir", default=None, help="Global L1 dir (default: ~/.issue-arbiter).")
    p_init.set_defaults(func=cmd_init)

    p_mount = sub.add_parser("mount", help="Mount L1/L2/L3 memory with scope filter and TTL check.")
    p_mount.add_argument("--repo", default=None, help="Target repo path (default: cwd).")
    p_mount.add_argument("--paths", default=None, help="Comma-separated target file/dir paths.")
    p_mount.add_argument("--labels", default=None, help="Comma-separated Issue/PR labels.")
    p_mount.add_argument("--today", default=None, help="Override current date (YYYY-MM-DD).")
    p_mount.add_argument("--global-dir", default=None, help="Global L1 dir (default: ~/.issue-arbiter).")
    p_mount.add_argument("--format", choices=("md", "json"), default="md")
    p_mount.set_defaults(func=cmd_mount)

    p_roi = sub.add_parser("roi", help="Gate 0 dynamic entropy tax calculator.")
    p_roi.add_argument("--stage", choices=("alpha", "growth", "mature"), default=None)
    p_roi.add_argument("--repo", default=None, help="Optional repo path to read stage from constitution.md.")
    p_roi.add_argument("--benefit", type=float, required=True, help="Benefit score (1-10).")
    p_roi.add_argument("--entropy", type=float, required=True, help="Entropy/maintenance cost score (1-10).")
    p_roi.add_argument("--labels", default=None, help="Comma-separated Issue/PR labels.")
    p_roi.add_argument("--stale-count", type=int, default=0, help="Count of matched [STALE_HYPOTHESIS] rules.")
    p_roi.add_argument("--format", choices=("md", "json"), default="md")
    p_roi.set_defaults(func=cmd_roi)

    p_val = sub.add_parser("validate-taste", help="Validate .decisions/taste.jsonl strictly.")
    p_val.add_argument("--repo", default=None, help="Target repo path (default: cwd).")
    p_val.add_argument("--max-entries", type=int, default=DEFAULT_MAX_ENTRIES)
    p_val.add_argument("--format", choices=("md", "json"), default="md")
    p_val.set_defaults(func=cmd_validate_taste)

    p_add = sub.add_parser("add-taste", help="Gate 5 human-confirmed write to .decisions/taste.jsonl.")
    p_add.add_argument("--repo", default=None, help="Target repo path (default: cwd).")
    p_add.add_argument("--human-confirmed", action="store_true", help="Required Gate 5 confirmation.")
    p_add.add_argument("--scope", required=True, help="Comma-separated scope globs or labels.")
    p_add.add_argument("--type", required=True, choices=ALLOWED_TYPES)
    p_add.add_argument("--rule", required=True, help="Conditional rule text (min 8 chars).")
    p_add.add_argument("--flip-check", required=True, help="Verifiable flip criteria (min 4 chars).")
    p_add.add_argument("--id", default=None, help="Optional explicit ID (e.g. T-05).")
    p_add.add_argument("--ttl", type=int, default=None, help="Override TTL days (default 90 or 365).")
    p_add.add_argument("--created-at", default=None, help="Override created_at (YYYY-MM-DD).")
    p_add.add_argument("--source-issue", default=None, help="Optional provenance issue/URL.")
    p_add.add_argument("--format", choices=("md", "json"), default="md")
    p_add.set_defaults(func=cmd_add_taste)

    p_aud = sub.add_parser("audit-deferred", help="Audit deferred entries in .decisions/adr-index.md.")
    p_aud.add_argument("--repo", default=None, help="Target repo path (default: cwd).")
    p_aud.add_argument("--format", choices=("md", "json"), default="md")
    p_aud.set_defaults(func=cmd_audit_deferred)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
