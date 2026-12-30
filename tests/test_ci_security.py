#!/usr/bin/env python3
"""Tests for CI workflow security invariants and scripts/ci_guard.py."""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

SKILL_ROOT = pathlib.Path(__file__).resolve().parent.parent
CI_GUARD = SKILL_ROOT / "scripts" / "ci_guard.py"
REUSABLE_WF = SKILL_ROOT / ".github" / "workflows" / "arbiter-reusable.yml"
CI_WF = SKILL_ROOT / ".github" / "workflows" / "ci.yml"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _run_guard(args: list[str], stdin_text: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CI_GUARD), *args],
        input=stdin_text,
        text=True,
        capture_output=True,
        encoding="utf-8",
    )


class TestCIGuard(unittest.TestCase):
    def test_extract_safe_keyword_strips_flags_and_noise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = pathlib.Path(tmp) / "payload.json"
            payload.write_text(
                json.dumps({"title": "feat: --exec=evil rendering cache leak"}),
                encoding="utf-8",
            )
            res = _run_guard(["extract-keyword", "--payload", str(payload)])
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.stdout, "exec")
            self.assertNotIn("=", res.stdout)

            payload.write_text(json.dumps({"title": "fix: --dry-run"}), encoding="utf-8")
            res2 = _run_guard(["extract-keyword", "--payload", str(payload)])
            self.assertEqual(res2.returncode, 0)
            self.assertFalse(res2.stdout.startswith("-"))

            payload.write_text(json.dumps({"title": "第43層 渲染效能優化"}), encoding="utf-8")
            res3 = _run_guard(["extract-keyword", "--payload", str(payload)])
            self.assertEqual(res3.returncode, 0)
            self.assertTrue(res3.stdout)

    def test_sanitize_reply_blocks_jargon_and_dangerous_urls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = pathlib.Path(tmp) / "out"
            bad_payload = json.dumps(
                {
                    "mode": "issue_triage",
                    "status": "wontfix",
                    "internal_verdict_md": "# Internal ROI",
                    "public_reply_md": "因为熵增税太高且属于伪需求，参考 http://evil.example/?token=abc",
                },
                ensure_ascii=False,
            )
            res = _run_guard(["sanitize-reply", "--input", "-", "--out-dir", str(out_dir)], stdin_text=bad_payload)
            self.assertEqual(res.returncode, 0, res.stderr)
            report = json.loads((out_dir / "sanitize_report.json").read_text(encoding="utf-8"))
            self.assertFalse(report["ok"])
            self.assertIn("forbidden_term:熵增税", report["reasons"])
            self.assertIn("forbidden_term:伪需求", report["reasons"])
            self.assertIn("suspicious_url_query_param", report["reasons"])
            self.assertIn("insecure_http_url", report["reasons"])
            self.assertEqual((out_dir / "public_reply.md").read_text(encoding="utf-8").strip(), "")

    def test_sanitize_reply_neutralizes_mentions_and_preserves_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = pathlib.Path(tmp) / "out"
            good_payload = json.dumps(
                {
                    "mode": "issue_triage",
                    "status": "deferred",
                    "internal_verdict_md": "# Internal",
                    "public_reply_md": "感谢 @everyone 与 @alice，也保留 `@bob` 与 ```\n@carol\n``` 以及 user@example.com。",
                },
                ensure_ascii=False,
            )
            res = _run_guard(["sanitize-reply", "--input", "-", "--out-dir", str(out_dir)], stdin_text=good_payload)
            self.assertEqual(res.returncode, 0, res.stderr)
            report = json.loads((out_dir / "sanitize_report.json").read_text(encoding="utf-8"))
            self.assertTrue(report["ok"])
            self.assertEqual(report["neutralized_mentions"], 2)
            sanitized = (out_dir / "public_reply.md").read_text(encoding="utf-8")
            self.assertIn("`@everyone`", sanitized)
            self.assertIn("`@alice`", sanitized)
            self.assertIn("`@bob`", sanitized)
            self.assertNotIn("``@bob``", sanitized)
            self.assertIn("user@example.com", sanitized)

    def test_apply_taste_writes_atomically_and_blocks_at_30(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp) / "repo"
            repo.mkdir()
            init_res = subprocess.run(
                [sys.executable, str(SKILL_ROOT / "scripts" / "issue_arbiter.py"), "init", "--repo", str(repo), "--stage", "growth", "--desc", "test"],
                text=True,
                capture_output=True,
                encoding="utf-8",
            )
            self.assertEqual(init_res.returncode, 0, init_res.stderr)

            payload = json.dumps(
                {
                    "action": "add",
                    "scope": ["docs/demos/floor-001/*"],
                    "type": "dependency-ban",
                    "rule": "在首屏静态 Demo 负载 <5MB 时禁止引入重型运行时依赖，以保持加载体积可控。",
                    "flip_check": "当单层资产平均体积超过 50MB 时重审",
                    "ttl_days": 90,
                },
                ensure_ascii=False,
            )
            res = _run_guard(["apply-taste", "--input", "-", "--repo", str(repo), "--source-issue", "#99"], stdin_text=payload)
            self.assertEqual(res.returncode, 0, res.stderr)
            out = json.loads(res.stdout)
            self.assertTrue(out["applied"])
            taste_lines = [l for l in (repo / ".decisions" / "taste.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual(len(taste_lines), 1)
            entry = json.loads(taste_lines[0])
            self.assertEqual(entry["source_issue"], "#99")

            # Fill up to 30 entries and verify apply-taste refuses to write #31.
            existing = json.loads(taste_lines[0])
            with (repo / ".decisions" / "taste.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
                for i in range(1, 31):
                    item = dict(existing)
                    item["id"] = f"T-{i:02d}"
                    fh.write(json.dumps(item, ensure_ascii=False) + "\n")

            res_full = _run_guard(["apply-taste", "--input", "-", "--repo", str(repo), "--source-issue", "#100"], stdin_text=payload)
            self.assertEqual(res_full.returncode, 0, res_full.stderr)
            out_full = json.loads(res_full.stdout)
            self.assertFalse(out_full["applied"])
            self.assertEqual(out_full["status"], "needs_compaction")


class TestWorkflowSecurityInvariants(unittest.TestCase):
    def test_no_id_token_write_and_pinned_shas(self) -> None:
        for wf_path in (REUSABLE_WF, CI_WF):
            text = wf_path.read_text(encoding="utf-8")
            active_lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
            active_text = "\n".join(active_lines)
            self.assertNotIn("id-token: write", active_text, f"{wf_path.name} must not grant id-token: write")
            uses_matches = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", active_text, re.MULTILINE)
            self.assertTrue(uses_matches, f"{wf_path.name} should declare uses:")
            for ref in uses_matches:
                self.assertIn("@", ref, f"{wf_path.name}: unpinned action {ref}")
                sha = ref.rsplit("@", 1)[1]
                self.assertRegex(sha, SHA_RE, f"{wf_path.name}: floating action ref {ref}")

    def test_reusable_workflow_removes_bash_write_edit_webfetch_and_defaults_dry_run(self) -> None:
        text = REUSABLE_WF.read_text(encoding="utf-8")
        self.assertIn("timeout-minutes: 10", text)
        self.assertIn("concurrency:", text)
        self.assertIn("--max-turns 12", text)
        self.assertIn("--max-turns 8", text)
        self.assertIn('default: true', text)
        self.assertIn('["OWNER","MEMBER"]', text)
        self.assertNotIn('["OWNER","MEMBER","COLLABORATOR"]', text.split("record-taste:")[1])

        allowed_lines = re.findall(r'--allowedTools\s+"([^"]+)"', text)
        self.assertEqual(len(allowed_lines), 2)
        for allowed in allowed_lines:
            tools = {t.strip() for t in allowed.split(",")}
            for forbidden in ("Bash", "Write", "Edit", "MultiEdit", "NotebookEdit", "WebFetch"):
                self.assertNotIn(forbidden, tools, f"Forbidden tool {forbidden} in --allowedTools: {allowed}")
                self.assertFalse(any(t.startswith(f"{forbidden}(") for t in tools), f"Forbidden patterned tool {forbidden} in {allowed}")

        schemas = re.findall(r"--json-schema '([^']+)'", text)
        self.assertEqual(len(schemas), 2)
        for raw_schema in schemas:
            parsed = json.loads(raw_schema)
            self.assertEqual(parsed.get("type"), "object")
            self.assertIs(parsed.get("additionalProperties"), False)


if __name__ == "__main__":
    unittest.main()
