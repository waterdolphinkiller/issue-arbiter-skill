#!/usr/bin/env python3
"""Tests for zero-LLM CI workflow invariants and scripts/ci_guard.py."""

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


def _run_guard(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CI_GUARD), *args],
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

    def test_audit_summary_clean_empty_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mount_p = pathlib.Path(tmp) / "mount.json"
            audit_p = pathlib.Path(tmp) / "audit.json"
            mount_p.write_text(
                json.dumps(
                    {
                        "today": "2026-12-31",
                        "cold_start_needed": False,
                        "l2": {"project_name": "demo", "stage": "growth", "roi_threshold": 1.8},
                        "l3": {"total_entries": 0, "compaction_required": False, "stale_rules": []},
                    }
                ),
                encoding="utf-8",
            )
            audit_p.write_text(json.dumps({"deferred_candidates": []}), encoding="utf-8")
            res = _run_guard(["audit-summary", "--mount-json", str(mount_p), "--audit-json", str(audit_p)])
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("$0", res.stdout)
            self.assertIn("暂无待唤醒 `Defer` 议题", res.stdout)

    def test_audit_summary_reports_deferred_stale_and_compaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mount_p = pathlib.Path(tmp) / "mount.json"
            audit_p = pathlib.Path(tmp) / "audit.json"
            mount_p.write_text(
                json.dumps(
                    {
                        "today": "2026-12-31",
                        "cold_start_needed": False,
                        "l2": {"project_name": "sao-100-floors", "stage": "growth", "roi_threshold": 1.8},
                        "l3": {
                            "total_entries": 30,
                            "compaction_required": True,
                            "stale_rules": [
                                {
                                    "id": "T-01",
                                    "type": "runtime-quirk",
                                    "scope": ["docs/demos/floor-001/*"],
                                    "expires_at": "2026-12-01",
                                    "flip_check": "Three.js r180 发布后重审",
                                }
                            ],
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            audit_p.write_text(
                json.dumps(
                    {
                        "deferred_candidates": [
                            {
                                "id": "ADR-01",
                                "issue": "#88",
                                "topic": "全局音频|总线",
                                "status": "Defer",
                                "flip_criteria": "等以后再看",
                                "vague_flip_criteria": True,
                                "vague_reasons": ["missing_quantified_threshold"],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            res = _run_guard(["audit-summary", "--mount-json", str(mount_p), "--audit-json", str(audit_p)])
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("需要蒸馏", res.stdout)
            self.assertIn("全局音频\\|总线", res.stdout)
            self.assertIn("模糊条件", res.stdout)
            self.assertIn("T-01", res.stdout)
            self.assertIn("/audit-deferred", res.stdout)


class TestWorkflowZeroCostSecurityInvariants(unittest.TestCase):
    def test_zero_secrets_zero_llm_read_only_and_pinned_shas(self) -> None:
        for wf_path in (REUSABLE_WF, CI_WF):
            raw = wf_path.read_text(encoding="utf-8")
            active_text = "\n".join(line for line in raw.splitlines() if not line.lstrip().startswith("#"))

            for forbidden in (
                "ANTHROPIC_API_KEY",
                "CLAUDE_CODE_OAUTH_TOKEN",
                "claude-code-action",
                "create-pull-request",
                "id-token: write",
                "contents: write",
                "issues: write",
                "pull-requests: write",
                "secrets:",
            ):
                self.assertNotIn(forbidden, active_text, f"{wf_path.name} must not contain '{forbidden}'")

            uses_matches = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", active_text, re.MULTILINE)
            self.assertTrue(uses_matches, f"{wf_path.name} should declare uses:")
            for ref in uses_matches:
                self.assertIn("@", ref, f"{wf_path.name}: unpinned action {ref}")
                sha = ref.rsplit("@", 1)[1]
                self.assertRegex(sha, SHA_RE, f"{wf_path.name}: floating action ref {ref}")

        reusable_text = REUSABLE_WF.read_text(encoding="utf-8")
        self.assertIn("validate-decisions:", reusable_text)
        self.assertIn("weekly-audit:", reusable_text)
        self.assertIn("archaeology-dossier:", reusable_text)
        self.assertIn("timeout-minutes: 5", reusable_text)
        self.assertIn("default: 100", reusable_text)
        self.assertIn("persist-credentials: false", reusable_text)


if __name__ == "__main__":
    unittest.main()
