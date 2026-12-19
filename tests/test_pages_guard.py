import json
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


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


if __name__ == "__main__":
    unittest.main()
