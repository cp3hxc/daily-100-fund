import json
import re
import unittest
from pathlib import Path

from scripts.sync_from_live import scan_privacy_and_gates

REPO_ROOT = Path(__file__).resolve().parent.parent

BANNED_DOC_JARGON = (
    "三层护栏",
    "防瞎买护栏",
    "承接漏斗",
    "底层逻辑",
    "三层用户承接",
)


class TestPagesGuard(unittest.TestCase):
    def test_dashboard_fetch_uses_relative_path(self):
        for rel in ("docs/app.js", "dashboard/app.js"):
            content = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn(
                'fetch("/data/dashboard.json',
                content,
                f"{rel} must not use root-relative /data/dashboard.json (breaks GitHub Pages subpath)",
            )
            self.assertIn(
                'fetch("./data/dashboard.json',
                content,
                f"{rel} must fetch ./data/dashboard.json via relative path",
            )

    def test_dashboard_html_keeps_github_cta(self):
        for rel in ("docs/index.html", "dashboard/index.html"):
            content = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn(
                "https://github.com/cp3hxc/daily-100-fund",
                content,
                f"{rel} must preserve the GitHub repository CTA link",
            )

    def test_public_dashboard_json_is_valid(self):
        data = json.loads((REPO_ROOT / "docs" / "data" / "dashboard.json").read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        self.assertIn("mode", data)

    def test_privacy_and_legacy_wording_gates_pass(self):
        issues = scan_privacy_and_gates(REPO_ROOT)
        self.assertEqual(issues, [], f"Privacy/brand gate issues found: {issues}")

    def test_docs_free_of_ai_jargon_and_legacy_terms(self):
        doc_paths = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "README_EN.md",
            REPO_ROOT / "SKILL.md",
            REPO_ROOT / "docs" / "MOBILE_PROMPT.md",
            REPO_ROOT / "docs" / "AUTO_TRADING_GUIDE.md",
        ]
        legacy_pat = re.compile(r"两点半不看盘|14:30|两点半|两点一刻|标普\s*500|日胜率")
        for p in doc_paths:
            self.assertTrue(p.is_file(), f"Missing required doc: {p.name}")
            text = p.read_text(encoding="utf-8")
            self.assertIsNone(legacy_pat.search(text), f"Legacy term found in {p.relative_to(REPO_ROOT)}")
            for jargon in BANNED_DOC_JARGON:
                self.assertNotIn(jargon, text, f"AI jargon {jargon!r} found in {p.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    unittest.main()
