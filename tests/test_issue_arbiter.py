#!/usr/bin/env python3
"""Comprehensive static, shell, and CLI audit suite for issue-arbiter v2.0."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Optional, Sequence

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
ISSUE_ARBITER_PY = SCRIPTS_DIR / "issue_arbiter.py"
INIT_DECISIONS_SH = SCRIPTS_DIR / "init_decisions.sh"
REPO_ARCHAEOLOGY_SH = SCRIPTS_DIR / "repo_archaeology.sh"
ASSETS_DIR = SKILL_ROOT / "assets"
REFERENCES_DIR = SKILL_ROOT / "references"
SCHEMAS_DIR = SKILL_ROOT / "schemas"

sys.path.insert(0, str(SCRIPTS_DIR))
import issue_arbiter  # noqa: E402


def _find_bash() -> Optional[str]:
    git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
    if git_bash.is_file():
        return str(git_bash)
    return shutil.which("bash")


def _isolated_env(home_dir: Path) -> Dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONIOENCODING", None)
    env["HOME"] = str(home_dir)
    env["USERPROFILE"] = str(home_dir)
    # Prevent git from reading user/system config surprises or prompting
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _to_bash_path(path: Path) -> str:
    raw = str(path)
    if os.name == "nt" and len(raw) >= 2 and raw[1] == ":":
        drive = raw[0].lower()
        rest = raw[2:].replace("\\", "/")
        return f"/{drive}{rest}"
    return raw.replace("\\", "/")


def _run_py(
    args: Sequence[str],
    cwd: Path,
    home_dir: Path,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ISSUE_ARBITER_PY), *args],
        cwd=str(cwd),
        env=_isolated_env(home_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _run_bash(
    script_path: Path,
    args: Sequence[str],
    cwd: Path,
    home_dir: Path,
) -> subprocess.CompletedProcess[str]:
    bash_exe = _find_bash()
    if not bash_exe:
        raise unittest.SkipTest("bash executable not available")
    env = _isolated_env(home_dir)
    env["HOME"] = _to_bash_path(home_dir)
    return subprocess.run(
        [bash_exe, _to_bash_path(script_path), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _git(args: Sequence[str], cwd: Path, home_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        env=_isolated_env(home_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )


def _write_lf(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


def _init_git_repo(repo_dir: Path, home_dir: Path) -> None:
    _git(["init"], cwd=repo_dir, home_dir=home_dir)
    _git(["config", "user.email", "qa@example.com"], cwd=repo_dir, home_dir=home_dir)
    _git(["config", "user.name", "QA Auditor"], cwd=repo_dir, home_dir=home_dir)


def _make_taste_entry(
    entry_id: str = "T-01",
    scope: Optional[List[str]] = None,
    entry_type: str = "arch-constraint",
    rule: str = "在 src/core/* 目录下且体积 < 35KB 时禁止新增运行时依赖，因为核心包必须零依赖。",
    created_at: str = "2026-01-01",
    ttl_days: int = 365,
    flip_check: str = "核心包预算提升至 >= 50KB",
    source_issue: Optional[str] = None,
) -> Dict[str, object]:
    obj: Dict[str, object] = {
        "id": entry_id,
        "scope": scope if scope is not None else ["src/core/*"],
        "type": entry_type,
        "rule": rule,
        "created_at": created_at,
        "ttl_days": ttl_days,
        "flip_check": flip_check,
    }
    if source_issue is not None:
        obj["source_issue"] = source_issue
    return obj


class TestStaticAndSpecAudit(unittest.TestCase):
    """Static encoding, link integrity, schema, and cross-file spec parity checks."""

    def test_all_skill_files_utf8_no_bom_lf_trailing_newline(self) -> None:
        for path in sorted(SKILL_ROOT.rglob("*")):
            if not path.is_file():
                continue
            if ".git" in path.parts or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            raw = path.read_bytes()
            rel = path.relative_to(SKILL_ROOT).as_posix()
            self.assertFalse(
                raw.startswith(b"\xef\xbb\xbf"),
                f"{rel}: contains UTF-8 BOM",
            )
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                self.fail(f"{rel}: invalid UTF-8 ({exc})")
            self.assertNotIn(b"\r", raw, f"{rel}: contains CR/CRLF line endings")
            if len(raw) > 0:
                self.assertTrue(raw.endswith(b"\n"), f"{rel}: missing trailing LF newline")

    def test_skill_md_frontmatter_and_relative_links(self) -> None:
        skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        fm_match = re.match(r"^---\n(.*?)\n---\n", skill_text, re.DOTALL)
        self.assertIsNotNone(fm_match, "SKILL.md missing YAML frontmatter")
        fm_body = fm_match.group(1)
        self.assertRegex(fm_body, r"(?m)^name:\s*issue-arbiter\s*$")
        desc_match = re.search(r"(?m)^description:\s*(.+)$", fm_body)
        self.assertIsNotNone(desc_match, "SKILL.md frontmatter missing description")
        self.assertTrue(desc_match.group(1).strip(), "SKILL.md description is empty")

        md_files = [SKILL_ROOT / "SKILL.md", *sorted(REFERENCES_DIR.glob("*.md"))]
        link_re = re.compile(r"\[[^\]]+\]\((\.\.?/[^)#\s]+)(?:#[^)\s]+)?\)")
        for md_file in md_files:
            text = md_file.read_text(encoding="utf-8")
            for match in link_re.finditer(text):
                rel_target = match.group(1)
                resolved = (md_file.parent / rel_target).resolve()
                self.assertTrue(
                    resolved.exists(),
                    f"{md_file.name}: broken relative link '{rel_target}' -> {resolved}",
                )

    def test_skill_md_required_concepts_and_cli_flag_parity(self) -> None:
        skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        required_tokens = [
            "docs",
            "dx",
            "good-first-issue",
            "[HARD_RULE]",
            "[STALE_HYPOTHESIS]",
            "Need Info",
            "alpha",
            "growth",
            "mature",
            "1.2",
            "1.8",
            "2.5",
            "90",
            "365",
            "30",
            "20",
            "--human-confirmed",
            "/audit-deferred",
            "<repo>/.decisions/",
        ]
        for token in required_tokens:
            self.assertIn(token, skill_text, f"SKILL.md missing required concept: {token}")

        parser = issue_arbiter.build_parser()
        # Validate every issue_arbiter.py command example in SKILL.md and references/*.md
        cmd_re = re.compile(
            r"python\s+\./scripts/issue_arbiter\.py\s+([^\n`]+)"
        )
        for md_file in [SKILL_ROOT / "SKILL.md", *sorted(REFERENCES_DIR.glob("*.md"))]:
            text = md_file.read_text(encoding="utf-8")
            # Join line-continuations with backslash
            normalized = text.replace("\\\n", " ")
            for m in cmd_re.finditer(normalized):
                raw_cmd = m.group(1).strip()
                if raw_cmd.endswith("..."):
                    # Quick-reference summary line (`add-taste --repo . --human-confirmed ...`)
                    raw_cmd = raw_cmd[:-3].strip()
                    if raw_cmd.startswith("add-taste"):
                        raw_cmd += ' --scope "s" --type arch-constraint --rule "12345678" --flip-check "abcd"'
                # Replace placeholder tokens like <1-10>, <N>, <alpha|growth|mature>
                tokens: List[str] = []
                import shlex
                for tok in shlex.split(raw_cmd):
                    if tok == "<alpha|growth|mature>":
                        tokens.append("growth")
                    elif tok == "<1-10>":
                        tokens.append("5")
                    elif tok == "<N>":
                        tokens.append("0")
                    else:
                        tokens.append(tok)
                try:
                    parser.parse_args(tokens)
                except SystemExit as exc:
                    self.fail(
                        f"{md_file.name}: invalid issue_arbiter.py CLI example '{raw_cmd}' (exit {exc.code})"
                    )

    def test_meta_md_parity_with_script_fallbacks(self) -> None:
        asset_meta = (ASSETS_DIR / "meta.md").read_text(encoding="utf-8").strip()
        self.assertEqual(
            asset_meta,
            issue_arbiter.EMBEDDED_META_MD.strip(),
            "assets/meta.md differs from issue_arbiter.EMBEDDED_META_MD",
        )
        init_sh_text = INIT_DECISIONS_SH.read_text(encoding="utf-8")
        heredoc_match = re.search(
            r"cat <<'EOF' > \"\$\{GLOBAL_META\}\"\n(.*?)\nEOF",
            init_sh_text,
            re.DOTALL,
        )
        self.assertIsNotNone(heredoc_match, "init_decisions.sh missing embedded GLOBAL_META fallback")
        self.assertEqual(
            asset_meta,
            heredoc_match.group(1).strip(),
            "assets/meta.md differs from embedded fallback in scripts/init_decisions.sh",
        )

    def test_constitution_example_parses_cleanly(self) -> None:
        example_path = ASSETS_DIR / "constitution-example.md"
        parsed = issue_arbiter.parse_constitution_file(example_path)
        self.assertEqual(parsed["project_name"], "my-awesome-oss")
        self.assertEqual(parsed["stage"], "growth")
        self.assertEqual(parsed["roi_threshold"], 1.8)
        self.assertEqual(parsed["warnings"], [])
        self.assertIn("渲染引擎", parsed["core_positioning"])
        self.assertEqual(len(parsed["non_goals"]), 3)

    def test_taste_schema_and_compaction_guide_parity(self) -> None:
        schema = json.loads((SCHEMAS_DIR / "taste.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertIs(schema["additionalProperties"], False)
        expected_required = [
            "id",
            "scope",
            "type",
            "rule",
            "created_at",
            "ttl_days",
            "flip_check",
        ]
        self.assertEqual(schema["required"], expected_required)
        self.assertIn("source_issue", schema["properties"])
        self.assertEqual(
            set(schema["properties"].keys()),
            set(expected_required) | {"source_issue"},
        )
        self.assertEqual(schema["properties"]["scope"]["items"]["not"], {"const": "*"})
        self.assertEqual(
            tuple(schema["properties"]["type"]["enum"]),
            issue_arbiter.ALLOWED_TYPES,
        )

        guide = (REFERENCES_DIR / "taste-compaction-guide.md").read_text(encoding="utf-8")
        for field in expected_required + ["source_issue", "30", "20", "90", "365"]:
            self.assertIn(field, guide)

    def test_verdict_templates_forbid_and_exclude_internal_jargon_in_template_b(self) -> None:
        text = (REFERENCES_DIR / "verdict-templates.md").read_text(encoding="utf-8")
        self.assertIn("熵增税", text)
        self.assertIn("ROI", text)
        self.assertIn("伪需求", text)
        template_b_idx = text.find("## 模板 B")
        self.assertGreater(template_b_idx, 0)
        template_b = text[template_b_idx:]
        reply_blocks = re.findall(r"```markdown\n(.*?)\n```", template_b, re.DOTALL)
        self.assertEqual(len(reply_blocks), 2, "Expected 2 reply code blocks in Template B")
        for idx, block in enumerate(reply_blocks, start=1):
            for forbidden in ("熵增税", "ROI", "伪需求"):
                self.assertNotIn(
                    forbidden,
                    block,
                    f"Template B reply block #{idx} leaked forbidden term '{forbidden}'",
                )


class TestBashScripts(unittest.TestCase):
    """Execution tests for init_decisions.sh and repo_archaeology.sh."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.bash_exe = _find_bash()
        if not cls.bash_exe:
            raise unittest.SkipTest("bash executable not found")

    def test_bash_syntax_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for script in (INIT_DECISIONS_SH, REPO_ARCHAEOLOGY_SH):
                proc = subprocess.run(
                    [self.bash_exe, "-n", _to_bash_path(script)],
                    env=_isolated_env(tmp_path),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=False,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"bash -n failed for {script.name}: {proc.stderr}",
                )

    def test_init_decisions_help_and_invalid_cli_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            work = root / "work"
            home.mkdir()
            work.mkdir()

            help_proc = _run_bash(INIT_DECISIONS_SH, ["--help"], work, home)
            self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
            self.assertIn("--stage", help_proc.stdout)

            bad_stage = _run_bash(INIT_DECISIONS_SH, ["--stage", "invalid"], work, home)
            self.assertNotEqual(bad_stage.returncode, 0)

            for opt in ("-s", "-n", "-d"):
                missing = _run_bash(INIT_DECISIONS_SH, [opt], work, home)
                self.assertNotEqual(
                    missing.returncode,
                    0,
                    f"Option {opt} without argument should fail",
                )

    def test_init_decisions_git_vs_non_git_and_l1_meta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            non_git = root / "non-git"
            git_repo = root / "git-repo"
            subdir = git_repo / "packages" / "core"
            home.mkdir()
            non_git.mkdir()
            subdir.mkdir(parents=True)
            _init_git_repo(git_repo, home)

            p1 = _run_bash(
                INIT_DECISIONS_SH,
                ["--stage", "alpha", "--desc", "Non git desc"],
                non_git,
                home,
            )
            self.assertEqual(p1.returncode, 0, p1.stderr)
            self.assertIn("WARN", p1.stderr)
            self.assertTrue((non_git / ".decisions" / "constitution.md").is_file())
            self.assertTrue((home / ".issue-arbiter" / "meta.md").is_file())
            self.assertEqual(
                (home / ".issue-arbiter" / "meta.md").read_text(encoding="utf-8"),
                (ASSETS_DIR / "meta.md").read_text(encoding="utf-8"),
            )

            # Run inside nested subdir: must create .decisions at git root
            p2 = _run_bash(
                INIT_DECISIONS_SH,
                ["--stage", "growth", "--desc", "Git repo desc"],
                subdir,
                home,
            )
            self.assertEqual(p2.returncode, 0, p2.stderr)
            self.assertTrue((git_repo / ".decisions" / "constitution.md").is_file())
            self.assertFalse((subdir / ".decisions").exists())

    def test_init_decisions_project_name_detection_and_toml_traps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()

            # 1. package.json
            js_dir = root / "js-proj"
            js_dir.mkdir()
            _write_lf(js_dir / "package.json", '{"name": "@acme/js-engine"}\n')
            proc_js = _run_bash(INIT_DECISIONS_SH, ["--stage", "growth"], js_dir, home)
            self.assertEqual(proc_js.returncode, 0, proc_js.stderr)
            self.assertIn("@acme/js-engine", (js_dir / ".decisions" / "constitution.md").read_text(encoding="utf-8"))

            # 2. Cargo.toml with [[bin]] trap before [package] and [dependencies] trap after
            rs_dir = root / "rs-proj"
            rs_dir.mkdir()
            _write_lf(
                rs_dir / "Cargo.toml",
                '[[bin]]\nname = "bin-trap"\n\n[package]\nname = "real-crate"\nversion = "0.1.0"\n\n[dependencies]\nname = "dep-trap"\n',
            )
            proc_rs = _run_bash(INIT_DECISIONS_SH, ["--stage", "growth"], rs_dir, home)
            self.assertEqual(proc_rs.returncode, 0, proc_rs.stderr)
            rs_const = (rs_dir / ".decisions" / "constitution.md").read_text(encoding="utf-8")
            self.assertIn("real-crate", rs_const)
            self.assertNotIn("bin-trap", rs_const)

            # 3. pyproject.toml with [[project.authors]] trap before [tool.poetry]
            py_dir = root / "py-proj"
            py_dir.mkdir()
            _write_lf(
                py_dir / "pyproject.toml",
                '[[project.authors]]\nname = "author-trap"\n\n[tool.poetry]\nname = "real-poetry"\n',
            )
            proc_py = _run_bash(INIT_DECISIONS_SH, ["--stage", "growth"], py_dir, home)
            self.assertEqual(proc_py.returncode, 0, proc_py.stderr)
            py_const = (py_dir / ".decisions" / "constitution.md").read_text(encoding="utf-8")
            self.assertIn("real-poetry", py_const)
            self.assertNotIn("author-trap", py_const)

    def test_init_decisions_idempotency_partial_repair_and_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()

            p1 = _run_bash(INIT_DECISIONS_SH, ["--stage", "mature", "--name", "demo"], repo, home)
            self.assertEqual(p1.returncode, 0, p1.stderr)
            taste_path = repo / ".decisions" / "taste.jsonl"
            adr_path = repo / ".decisions" / "adr-index.md"
            sample_line = json.dumps(_make_taste_entry(), ensure_ascii=False) + "\n"
            _write_lf(taste_path, sample_line)
            adr_path.unlink()

            # Partial repair must restore adr-index.md without clobbering taste.jsonl
            p2 = _run_bash(INIT_DECISIONS_SH, [], repo, home)
            self.assertEqual(p2.returncode, 0, p2.stderr)
            self.assertTrue(adr_path.is_file())
            self.assertEqual(taste_path.read_text(encoding="utf-8"), sample_line)

            # --reset without --stage reports cleared count, truncates taste.jsonl to 0 bytes, defaults to alpha
            p3 = _run_bash(INIT_DECISIONS_SH, ["--reset"], repo, home)
            self.assertEqual(p3.returncode, 0, p3.stderr)
            self.assertIn("1", p3.stdout)
            self.assertEqual(taste_path.stat().st_size, 0)
            self.assertIn("alpha", (repo / ".decisions" / "constitution.md").read_text(encoding="utf-8"))

    def test_init_decisions_interoperates_with_issue_arbiter_py(self) -> None:
        """A repo initialized by init_decisions.sh must parse cleanly in issue_arbiter.py."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()

            p1 = _run_bash(
                INIT_DECISIONS_SH,
                ["--stage", "growth", "--name", "interop-app", "--desc", "Fast core"],
                repo,
                home,
            )
            self.assertEqual(p1.returncode, 0, p1.stderr)

            mounted = _run_py(["mount", "--repo", str(repo), "--format", "json"], repo, home)
            self.assertEqual(mounted.returncode, 0, mounted.stderr)
            payload = json.loads(mounted.stdout)
            self.assertEqual(payload["l2"]["project_name"], "interop-app")
            self.assertEqual(payload["l2"]["stage"], "growth")
            self.assertEqual(payload["l2"]["roi_threshold"], 1.8)
            self.assertEqual(payload["warnings"], [])

            # Append a deferred row matching the unified 7-column header created by init_decisions.sh
            adr_path = repo / ".decisions" / "adr-index.md"
            with adr_path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write("| ADR-01 | 2026-02-01 | #42 | Async hooks | Defer | Deferred | When React 20 ships |\n")
            audited = _run_py(["audit-deferred", "--repo", str(repo), "--format", "json"], repo, home)
            self.assertEqual(audited.returncode, 0, audited.stderr)
            aud_data = json.loads(audited.stdout)
            self.assertEqual(aud_data["counts"]["deferred_candidates"], 1)
            self.assertEqual(aud_data["deferred_candidates"][0]["topic"], "Async hooks")

            # Partial repair via init_decisions.sh on a '- **stage**: growth' constitution.md
            py_repo = root / "py-repo"
            py_repo.mkdir()
            p_py_init = _run_py(["init", "--repo", str(py_repo), "--stage", "growth"], py_repo, home)
            self.assertEqual(p_py_init.returncode, 0, p_py_init.stderr)
            (py_repo / ".decisions" / "adr-index.md").unlink()
            p_sh_repair = _run_bash(INIT_DECISIONS_SH, [], py_repo, home)
            self.assertEqual(p_sh_repair.returncode, 0, p_sh_repair.stderr)
            repaired_adr = (py_repo / ".decisions" / "adr-index.md").read_text(encoding="utf-8")
            self.assertIn("stage=growth", repaired_adr)

    def test_repo_archaeology_non_git_graceful_exit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            non_git = root / "plain"
            home.mkdir()
            non_git.mkdir()

            proc = _run_bash(REPO_ARCHAEOLOGY_SH, ["keyword"], non_git, home)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("WARN", proc.stderr)

    def test_repo_archaeology_keyword_gitignore_pickaxe_adr_and_zero_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()
            _init_git_repo(repo, home)

            _write_lf(repo / ".gitignore", "node_modules/\n")
            (repo / "node_modules").mkdir()
            _write_lf(repo / "node_modules" / "ignored.js", "// WORKAROUND: ignored\n")
            (repo / "src").mkdir()
            _write_lf(
                repo / "src" / "core.py",
                "# WORKAROUND: legacy guard\ndef run():\n    return '--flag'\n",
            )
            (repo / ".decisions").mkdir()
            _write_lf(
                repo / ".decisions" / "adr-index.md",
                "| ID | Date | Topic | Status |\n| --- | --- | --- | --- |\n| ADR-01 | 2026-01-01 | --flag support | Defer |\n",
            )
            _git(["add", ".gitignore", "src/core.py", ".decisions/adr-index.md"], cwd=repo, home_dir=home)
            _git(["commit", "-m", "feat: add --flag and guard"], cwd=repo, home_dir=home)

            # Single-arg keyword mode + gitignore check
            p_kw = _run_bash(REPO_ARCHAEOLOGY_SH, ["WORKAROUND"], repo, home)
            self.assertEqual(p_kw.returncode, 0, p_kw.stderr)
            self.assertIn("src/core.py", p_kw.stdout)
            self.assertNotIn("node_modules/ignored.js", p_kw.stdout)

            # Untracked directory scan with node_modules excluded
            untracked = repo / "scratch_untracked"
            (untracked / "node_modules").mkdir(parents=True)
            _write_lf(untracked / "node_modules" / "skip.js", "// HACK: skip me\n")
            _write_lf(untracked / "keep.js", "// HACK: keep me\n")
            p_untracked = _run_bash(REPO_ARCHAEOLOGY_SH, ["scratch_untracked"], repo, home)
            self.assertEqual(p_untracked.returncode, 0, p_untracked.stderr)
            self.assertIn("keep.js", p_untracked.stdout)
            self.assertNotIn("skip.js", p_untracked.stdout)

            # Leading-dash Pickaxe (-S) + adr-index match
            p_dash = _run_bash(REPO_ARCHAEOLOGY_SH, [".", "--flag"], repo, home)
            self.assertEqual(p_dash.returncode, 0, p_dash.stderr)
            self.assertIn("feat: add --flag and guard", p_dash.stdout)
            self.assertIn("ADR-01", p_dash.stdout)

            # Zero-match fallback lines visible without pipe-exit masking
            p_zero = _run_bash(REPO_ARCHAEOLOGY_SH, ["-foo-no-such-token"], repo, home)
            self.assertEqual(p_zero.returncode, 0, p_zero.stderr)
            self.assertIn("无代码级 Pickaxe 命中", p_zero.stdout)
            self.assertIn("无提交信息命中", p_zero.stdout)
            self.assertIn("未在 adr-index.md 中匹配到关键词", p_zero.stdout)

    def test_repo_archaeology_hard_150_line_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()
            _init_git_repo(repo, home)

            # Generate > 200 matching lines across commits/files
            lines = [f"# TODO: line {i}" for i in range(1, 220)]
            for idx in range(10):
                _write_lf(repo / f"file_{idx}.py", "\n".join(lines[:25]) + "\n")
            _git(["add", "."], cwd=repo, home_dir=home)
            for idx in range(6):
                _write_lf(repo / "churn.py", f"# TODO: churn {idx}\n")
                _git(["add", "churn.py"], cwd=repo, home_dir=home)
                _git(
                    ["commit", "-m", f"commit TODO {idx}\n\nbody line 1\nbody line 2\nbody line 3"],
                    cwd=repo,
                    home_dir=home,
                )

            # Create many matches in adr-index.md too
            adr_rows = [f"| ADR-{i:02d} | 2026-01-01 | TODO item {i} | Defer |" for i in range(30)]
            (repo / ".decisions").mkdir()
            _write_lf(repo / ".decisions" / "adr-index.md", "\n".join(adr_rows) + "\n")

            proc = _run_bash(REPO_ARCHAEOLOGY_SH, [".", "TODO"], repo, home)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out_lines = proc.stdout.splitlines()
            self.assertLessEqual(len(out_lines), 150)
            self.assertGreater(len(out_lines), 80)
            if len(out_lines) == 150:
                self.assertIn("已按 150 行上限截断", proc.stdout)


class TestIssueArbiterCLI(unittest.TestCase):
    """Comprehensive tests for all 6 subcommands of scripts/issue_arbiter.py."""

    def test_init_lifecycle_toml_traps_idempotency_and_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()

            # Cargo.toml trap
            rs_dir = root / "rust-pkg"
            rs_dir.mkdir()
            _write_lf(
                rs_dir / "Cargo.toml",
                '[[bin]]\nname = "bin-trap"\n\n[package]\nname = "my-crate"\n\n[dependencies]\nname = "dep-trap"\n',
            )
            p_init = _run_py(["init", "--repo", str(rs_dir), "--stage", "growth"], rs_dir, home)
            self.assertEqual(p_init.returncode, 0, p_init.stderr)
            self.assertTrue((home / ".issue-arbiter" / "meta.md").is_file())
            taste_path = rs_dir / ".decisions" / "taste.jsonl"
            adr_path = rs_dir / ".decisions" / "adr-index.md"
            const_path = rs_dir / ".decisions" / "constitution.md"
            self.assertEqual(taste_path.stat().st_size, 0)
            self.assertIn("my-crate", const_path.read_text(encoding="utf-8"))

            # Idempotency + partial repair
            sample = json.dumps(_make_taste_entry(), ensure_ascii=False) + "\n"
            _write_lf(taste_path, sample)
            adr_path.unlink()
            p_repair = _run_py(["init", "--repo", str(rs_dir)], rs_dir, home)
            self.assertEqual(p_repair.returncode, 0, p_repair.stderr)
            self.assertTrue(adr_path.is_file())
            self.assertEqual(taste_path.read_text(encoding="utf-8"), sample)

            # --reset reports count, truncates taste.jsonl to 0, defaults to alpha
            p_reset = _run_py(["init", "--repo", str(rs_dir), "--reset"], rs_dir, home)
            self.assertEqual(p_reset.returncode, 0, p_reset.stderr)
            self.assertIn("cleared_taste_entries=1", p_reset.stdout)
            self.assertIn("stage=alpha", p_reset.stdout)
            self.assertEqual(taste_path.stat().st_size, 0)

            # pyproject.toml trap
            py_dir = root / "py-pkg"
            py_dir.mkdir()
            _write_lf(
                py_dir / "pyproject.toml",
                '[[project.authors]]\nname = "author-trap"\n\n[project]\nname = "my-py-lib"\n',
            )
            p_py = _run_py(["init", "--repo", str(py_dir)], py_dir, home)
            self.assertEqual(p_py.returncode, 0, p_py.stderr)
            self.assertIn("my-py-lib", (py_dir / ".decisions" / "constitution.md").read_text(encoding="utf-8"))

    def test_mount_strict_repo_isolation_and_cold_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            parent = root / "parent"
            child = parent / "child"
            home.mkdir()
            child.mkdir(parents=True)

            _run_py(["init", "--repo", str(parent), "--stage", "alpha"], parent, home)
            proc = _run_py(["mount", "--repo", str(child), "--format", "json"], child, home)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertTrue(data["cold_start_needed"])
            self.assertEqual(data["l2"]["stage"], "mature")
            self.assertEqual(data["l2"]["roi_threshold"], 2.5)
            self.assertEqual(data["l3"]["total_entries"], 0)

    def test_mount_inline_comment_constitution_example_scope_ttl_and_compaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()

            _run_py(["init", "--repo", str(repo), "--stage", "alpha"], repo, home)
            shutil.copyfile(
                ASSETS_DIR / "constitution-example.md",
                repo / ".decisions" / "constitution.md",
            )

            # Create 30 entries: T-01 (matches src/core/*, TTL boundary 2026-01-01 + 90 = 2026-04-01),
            # T-02 (matches label perf), T-03..T-30 (out-of-scope), plus a forbidden '#' comment line
            entries = [
                _make_taste_entry(
                    entry_id="T-01",
                    scope=["src/core/*"],
                    entry_type="runtime-quirk",
                    created_at="2026-01-01",
                    ttl_days=90,
                ),
                _make_taste_entry(
                    entry_id="T-02",
                    scope=["perf"],
                    entry_type="arch-constraint",
                    created_at="2026-01-01",
                    ttl_days=365,
                ),
            ]
            for idx in range(3, 31):
                entries.append(
                    _make_taste_entry(
                        entry_id=f"T-{idx:02d}",
                        scope=["docs/only/*"],
                        created_at="2026-01-01",
                        ttl_days=365,
                    )
                )
            taste_path = repo / ".decisions" / "taste.jsonl"
            raw_lines = [json.dumps(e, ensure_ascii=False) for e in entries]
            raw_lines.append("# illegal comment")
            _write_lf(taste_path, "\n".join(raw_lines) + "\n")

            # Exact boundary: today == created_at + ttl_days -> [HARD_RULE]
            p_on = _run_py(
                [
                    "mount",
                    "--repo",
                    str(repo),
                    "--paths",
                    r"src\core\sub\file.ts",
                    "--labels",
                    "PERF",
                    "--today",
                    "2026-04-01",
                    "--format",
                    "json",
                ],
                repo,
                home,
            )
            self.assertEqual(p_on.returncode, 0, p_on.stderr)
            d_on = json.loads(p_on.stdout)
            self.assertEqual(d_on["l2"]["project_name"], "my-awesome-oss")
            self.assertEqual(d_on["l2"]["stage"], "growth")
            self.assertTrue(d_on["l3"]["compaction_required"])
            self.assertEqual(len(d_on["l3"]["matched_active"]), 2)
            self.assertEqual(len(d_on["l3"]["matched_stale"]), 0)
            self.assertEqual(len(d_on["l3"]["ignored_rules"]), 28)
            self.assertEqual(len(d_on["errors"]), 1)
            self.assertIn("#", d_on["errors"][0]["message"])

            # +1 day: 2026-04-02 -> T-01 becomes [STALE_HYPOTHESIS]
            p_after = _run_py(
                [
                    "mount",
                    "--repo",
                    str(repo),
                    "--paths",
                    r"src\core\sub\file.ts",
                    "--today",
                    "2026-04-02",
                    "--format",
                    "json",
                ],
                repo,
                home,
            )
            d_after = json.loads(p_after.stdout)
            self.assertEqual(len(d_after["l3"]["matched_stale"]), 1)
            self.assertEqual(d_after["l3"]["matched_stale"][0]["tag"], "[STALE_HYPOTHESIS]")

    def test_roi_boundaries_repo_lookup_exemptions_and_invalid_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()
            _run_py(["init", "--repo", str(repo), "--stage", "growth"], repo, home)

            cases = [
                ("alpha", "6", "5", "pass"),
                ("alpha", "5.9", "5", "reject_or_defer"),
                ("growth", "9", "5", "pass"),
                ("growth", "8.9", "5", "reject_or_defer"),
                ("mature", "5", "2", "pass"),
                ("mature", "4.9", "2", "reject_or_defer"),
            ]
            for stage, benefit, entropy, expected in cases:
                p = _run_py(
                    ["roi", "--stage", stage, "--benefit", benefit, "--entropy", entropy, "--format", "json"],
                    repo,
                    home,
                )
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(json.loads(p.stdout)["decision"], expected)

            # --repo reads stage from constitution.md
            p_repo = _run_py(
                ["roi", "--repo", str(repo), "--benefit", "9", "--entropy", "5", "--format", "json"],
                repo,
                home,
            )
            self.assertEqual(json.loads(p_repo.stdout)["stage"], "growth")
            self.assertEqual(json.loads(p_repo.stdout)["decision"], "pass")

            # Community-friendly exemption
            for lbl in ("docs", "DX", "good-first-issue"):
                p_ex = _run_py(
                    ["roi", "--stage", "mature", "--benefit", "1", "--entropy", "10", "--labels", lbl, "--format", "json"],
                    repo,
                    home,
                )
                self.assertEqual(json.loads(p_ex.stdout)["decision"], "exempt_gate0")

            # Stale rules prevent Gate 0 hard reject
            p_stale = _run_py(
                ["roi", "--stage", "mature", "--benefit", "1", "--entropy", "10", "--stale-count", "2", "--format", "json"],
                repo,
                home,
            )
            self.assertEqual(json.loads(p_stale.stdout)["decision"], "defer_to_gate2_refresh")

            # Invalid numeric bounds
            for bad_args in (
                ["roi", "--stage", "alpha", "--benefit", "0", "--entropy", "5"],
                ["roi", "--stage", "alpha", "--benefit", "11", "--entropy", "5"],
                ["roi", "--stage", "alpha", "--benefit", "NaN", "--entropy", "5"],
                ["roi", "--stage", "alpha", "--benefit", "5", "--entropy", "0"],
            ):
                p_bad = _run_py(bad_args, repo, home)
                self.assertNotEqual(p_bad.returncode, 0)

    def test_validate_taste_rules_and_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()

            # Missing file -> non-zero
            p_missing = _run_py(["validate-taste", "--repo", str(repo), "--format", "json"], repo, home)
            self.assertNotEqual(p_missing.returncode, 0)

            _run_py(["init", "--repo", str(repo)], repo, home)
            taste_path = repo / ".decisions" / "taste.jsonl"

            # 0-byte file -> passes
            p_empty = _run_py(["validate-taste", "--repo", str(repo), "--format", "json"], repo, home)
            self.assertEqual(p_empty.returncode, 0, p_empty.stderr)

            invalid_cases = [
                "# comment line\n",
                "\n",
                json.dumps({"id": "T-01"}) + "\n",  # missing required fields
                json.dumps({**_make_taste_entry(), "extra": 1}) + "\n",  # unknown extra field
                json.dumps(_make_taste_entry(entry_id="T-1")) + "\n",  # bad id format
                json.dumps(_make_taste_entry(entry_id="T-01")) + "\n" + json.dumps(_make_taste_entry(entry_id="T-01")) + "\n",  # duplicate id
                json.dumps(_make_taste_entry(scope=["*"])) + "\n",  # bare '*' scope
                json.dumps(_make_taste_entry(entry_type="invalid-type")) + "\n",  # invalid type
                json.dumps(_make_taste_entry(created_at="2026-02-30")) + "\n",  # invalid calendar date
                json.dumps(_make_taste_entry(ttl_days=True)) + "\n",  # boolean ttl_days
                json.dumps(_make_taste_entry(rule="too short")) if False else json.dumps(_make_taste_entry(rule="short")) + "\n",  # short rule
                json.dumps(_make_taste_entry(flip_check="no")) + "\n",  # short flip_check
            ]
            for raw in invalid_cases:
                _write_lf(taste_path, raw)
                proc = _run_py(["validate-taste", "--repo", str(repo), "--format", "json"], repo, home)
                self.assertNotEqual(proc.returncode, 0, f"Expected failure for: {raw!r}")

            # Optional source_issue + anti-ossification warning vs clean conditional rule
            abs_entry = _make_taste_entry(
                entry_id="T-01",
                rule="永远禁止使用全局共享内存对象进行通信",
                source_issue="#204",
            )
            cond_entry = _make_taste_entry(
                entry_id="T-02",
                rule="在 src/worker/* 下且负载 < 10MB 时禁止引入共享内存，因为增加宿主头要求。",
                source_issue="#205",
            )
            _write_lf(
                taste_path,
                json.dumps(abs_entry, ensure_ascii=False) + "\n" + json.dumps(cond_entry, ensure_ascii=False) + "\n",
            )
            p_warn = _run_py(["validate-taste", "--repo", str(repo), "--format", "json"], repo, home)
            self.assertEqual(p_warn.returncode, 0, p_warn.stderr)
            d_warn = json.loads(p_warn.stdout)
            self.assertTrue(d_warn["valid"])
            self.assertEqual(len(d_warn["warnings"]), 1)
            self.assertEqual(d_warn["warnings"][0]["id"], "T-01")
            self.assertEqual(d_warn["warnings"][0]["code"], "anti_ossification")

            # > 30 entries -> hard error
            many = [json.dumps(_make_taste_entry(entry_id=f"T-{i:02d}"), ensure_ascii=False) for i in range(1, 32)]
            _write_lf(taste_path, "\n".join(many) + "\n")
            p_over = _run_py(["validate-taste", "--repo", str(repo), "--format", "json"], repo, home)
            self.assertNotEqual(p_over.returncode, 0)
            self.assertTrue(json.loads(p_over.stdout)["needs_compaction"])

    def test_add_taste_confirmation_defaults_limits_and_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()
            _run_py(["init", "--repo", str(repo)], repo, home)
            taste_path = repo / ".decisions" / "taste.jsonl"

            # Without --human-confirmed -> refuses & file unchanged
            p_refuse = _run_py(
                [
                    "add-taste",
                    "--repo",
                    str(repo),
                    "--scope",
                    "src/core/*",
                    "--type",
                    "arch-constraint",
                    "--rule",
                    "在 src/core/* 下当体积 < 35KB 时禁止新依赖，因为保持零依赖。",
                    "--flip-check",
                    "预算 >= 50KB",
                ],
                repo,
                home,
            )
            self.assertNotEqual(p_refuse.returncode, 0)
            self.assertEqual(taste_path.stat().st_size, 0)

            # Auto-ID + default TTLs + Chinese UTF-8 LF
            types_and_ttls = [
                ("runtime-quirk", 90),
                ("dependency-ban", 90),
                ("arch-constraint", 365),
                ("api-ergonomics", 365),
            ]
            for idx, (rtype, expected_ttl) in enumerate(types_and_ttls, start=1):
                p_add = _run_py(
                    [
                        "add-taste",
                        "--repo",
                        str(repo),
                        "--human-confirmed",
                        "--scope",
                        "src/core/*,perf",
                        "--type",
                        rtype,
                        "--rule",
                        f"在 src/core/* 下第 {idx} 条中文规则：禁止绕过核心边界，因为维护成本高。",
                        "--flip-check",
                        "上游 v2.0 稳定版发布",
                        "--source-issue",
                        f"#{200 + idx}",
                        "--format",
                        "json",
                    ],
                    repo,
                    home,
                )
                self.assertEqual(p_add.returncode, 0, p_add.stderr)
                res = json.loads(p_add.stdout)
                self.assertEqual(res["entry"]["id"], f"T-{idx:02d}")
                self.assertEqual(res["entry"]["ttl_days"], expected_ttl)

            raw_bytes = taste_path.read_bytes()
            self.assertNotIn(b"\r", raw_bytes)
            self.assertTrue(raw_bytes.endswith(b"\n"))
            self.assertIn("第 1 条中文规则", raw_bytes.decode("utf-8"))

            # Duplicate explicit ID rejected
            p_dup = _run_py(
                [
                    "add-taste",
                    "--repo",
                    str(repo),
                    "--human-confirmed",
                    "--id",
                    "T-01",
                    "--scope",
                    "perf",
                    "--type",
                    "arch-constraint",
                    "--rule",
                    "在 perf 场景下禁止重复编号写入，因为 ID 必须唯一。",
                    "--flip-check",
                    "N/A 1234",
                ],
                repo,
                home,
            )
            self.assertNotEqual(p_dup.returncode, 0)

            # >= 30 entries refuses write
            entries = [json.dumps(_make_taste_entry(entry_id=f"T-{i:02d}"), ensure_ascii=False) for i in range(1, 31)]
            _write_lf(taste_path, "\n".join(entries) + "\n")
            p_full = _run_py(
                [
                    "add-taste",
                    "--repo",
                    str(repo),
                    "--human-confirmed",
                    "--scope",
                    "perf",
                    "--type",
                    "arch-constraint",
                    "--rule",
                    "在 perf 场景下超过 30 条必须拒绝写入，因为需要触发压缩。",
                    "--flip-check",
                    "压缩至 <= 20 条",
                ],
                repo,
                home,
            )
            self.assertNotEqual(p_full.returncode, 0)

    def test_audit_deferred_gfm_escaping_and_vagueness(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()
            _run_py(["init", "--repo", str(repo)], repo, home)

            adr_path = repo / ".decisions" / "adr-index.md"
            _write_lf(
                adr_path,
                "# ADR & Deferred Decision Index\n\n"
                "| ID | Date | Issue/PR | Topic | Verdict | Status | Flip Criteria |\n"
                "| --- | --- | --- | --- | --- | --- | --- |\n"
                "| INIT | 2026-01-01 | - | 初始化底座 | - | Pending | - |\n"
                r"| ADR-01 | 2026-01-10 | #10 | Pipe \| Escaped Topic | Defer | 暂缓 | 等以后再看 |" + "\n"
                "| ADR-02 | 2026-01-12 | #11 | Sync API | Defer | Defer | later |\n"
                "| ADR-03 | 2026-01-15 | #12 | WASM Backend | Defer | Pending | TBD |\n"
                "| ADR-04 | 2026-01-20 | #13 | WebGPU Path | Defer | Deferred | 当 Safari 19 发布且 WebGPU 覆盖率 >= 90% 时重启 |\n"
                "| ADR-05 | 2026-01-22 | #14 | Drop IE11 | Reject | Closed | - |\n",
            )

            p_json = _run_py(["audit-deferred", "--repo", str(repo), "--format", "json"], repo, home)
            self.assertEqual(p_json.returncode, 0, p_json.stderr)
            data = json.loads(p_json.stdout)
            self.assertEqual(data["counts"]["meta_rows"], 1)
            self.assertEqual(data["counts"]["deferred_candidates"], 4)
            self.assertEqual(data["counts"]["vague_deferred"], 3)
            self.assertEqual(data["counts"]["other_records"], 1)
            self.assertEqual(data["deferred_candidates"][0]["topic"], "Pipe | Escaped Topic")
            self.assertTrue(data["deferred_candidates"][0]["vague_flip_criteria"])
            self.assertTrue(data["deferred_candidates"][1]["vague_flip_criteria"])
            self.assertTrue(data["deferred_candidates"][2]["vague_flip_criteria"])
            self.assertFalse(data["deferred_candidates"][3]["vague_flip_criteria"])

            p_md = _run_py(["audit-deferred", "--repo", str(repo), "--format", "md"], repo, home)
            self.assertEqual(p_md.returncode, 0, p_md.stderr)
            self.assertIn("[VAGUE_FLIP_CRITERIA]", p_md.stdout)
            self.assertIn("ADR-04", p_md.stdout)

    def test_mount_parses_unbulleted_constitution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()
            _run_py(["init", "--repo", str(repo), "--stage", "mature"], repo, home)
            _write_lf(
                repo / ".decisions" / "constitution.md",
                "# Project Constitution (L2)\n\n"
                "project_name: raw-proj\n"
                "stage: alpha # inline comment\n"
                "initialized_at: 2026-01-01\n\n"
                "## Core Positioning\nTiny core\n\n"
                "## Non-Goals\n- No bloat\n",
            )
            proc = _run_py(["mount", "--repo", str(repo), "--format", "json"], repo, home)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["l2"]["project_name"], "raw-proj")
            self.assertEqual(data["l2"]["stage"], "alpha")
            self.assertEqual(data["l2"]["roi_threshold"], 1.2)
            self.assertEqual(data["warnings"], [])

    def test_audit_deferred_five_column_summary_no_id_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            repo = root / "repo"
            home.mkdir()
            repo.mkdir()
            _run_py(["init", "--repo", str(repo)], repo, home)
            _write_lf(
                repo / ".decisions" / "adr-index.md",
                "# ADR Index\n\n"
                "| Issue | Summary | Verdict | Status | Flip Criteria |\n"
                "| --- | --- | --- | --- | --- |\n"
                "| #99 | Defer streaming parser | Defer | Pending | When streams hit v2.0 |\n"
                "| #100 | Reject legacy shim | Reject | Closed | - |\n",
            )
            proc = _run_py(["audit-deferred", "--repo", str(repo), "--format", "json"], repo, home)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["counts"]["deferred_candidates"], 1)
            self.assertEqual(data["counts"]["other_records"], 1)
            cand = data["deferred_candidates"][0]
            self.assertEqual(cand["issue"], "#99")
            self.assertEqual(cand["topic"], "Defer streaming parser")
            self.assertFalse(cand["vague_flip_criteria"])


if __name__ == "__main__":
    unittest.main()
