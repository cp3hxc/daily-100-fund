#!/usr/bin/env python3
"""Sanitize local live dashboard.json and publish to GitHub Pages (docs/data/dashboard.json).

Zero-intrusion design: reads the local agent's dashboard.json without modifying
any source code in the trading workspace, strips any sensitive fields, guards
against dry-run overwrites, and optionally commits & pushes to GitHub Pages.
"""

import argparse
import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
TARGET_JSON = REPO_ROOT / "docs" / "data" / "dashboard.json"
OVERVIEW_PNG = REPO_ROOT / "docs" / "assets" / "dashboard-overview.png"
DEFAULT_CHROME_PATHS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
]

ALLOWED_TOP_KEYS = {
    "generated_at",
    "mode",
    "strategy_version",
    "pool_count",
    "rules_summary",
    "unit_amount",
    "max_daily_budget",
    "max_daily_funds",
    "market_pulse",
    "us_quota_monitor",
    "dividend_spread_snapshot",
    "allocation",
    "discipline",
    "risk_summary",
    "returns_summary",
    "kpis",
    "latest_decision",
    "live_curve",
    "backtest",
    "holdings",
    "holdings_grouped",
    "recent_orders",
    "recent_decisions",
    "pool_overview",
}

FORBIDDEN_KEYS = {
    "order_id",
    "orderId",
    "subaccount_id",
    "subaccountId",
    "account_id",
    "accountId",
    "api_key",
    "apiKey",
    "token",
    "secret",
    "app_secret",
    "open_id",
    "cookie",
}

SENSITIVE_PATTERNS = [
    re.compile(r"/Users/[^/\s]+"),
    re.compile(r"/home/[^/\s]+"),
    re.compile(r"\bv00\d{6,}\b"),
    re.compile(r"gho_[A-Za-z0-9_]{10,}"),
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
]


def _strip_forbidden(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: _strip_forbidden(v)
            for k, v in obj.items()
            if k not in FORBIDDEN_KEYS
        }
    if isinstance(obj, list):
        return [_strip_forbidden(item) for item in obj]
    return obj


def sanitize_dashboard(raw: Dict[str, Any]) -> Dict[str, Any]:
    filtered = {k: raw[k] for k in ALLOWED_TOP_KEYS if k in raw}
    clean = _strip_forbidden(filtered)

    # Extra guard on recent_orders: keep only public display fields
    if isinstance(clean.get("recent_orders"), list):
        safe_orders: List[Dict[str, Any]] = []
        keep_order_keys = {
            "trade_date",
            "fund_code",
            "fund_name",
            "short_name",
            "side",
            "amount",
            "status",
        }
        for row in clean["recent_orders"]:
            if isinstance(row, dict):
                safe_orders.append({k: row[k] for k in keep_order_keys if k in row})
        clean["recent_orders"] = safe_orders

    # Verify serialized payload contains no accidental sensitive patterns
    serialized = json.dumps(clean, ensure_ascii=False)
    for pat in SENSITIVE_PATTERNS:
        m = pat.search(serialized)
        if m:
            raise ValueError(f"Blocked publish: detected sensitive pattern {pat.pattern!r}")
    return clean


def _semantic_payload(doc: Dict[str, Any]) -> Dict[str, Any]:
    copy = dict(doc)
    copy.pop("generated_at", None)
    return copy


def _detect_proxy_env() -> Dict[str, str]:
    """Build subprocess env inheriting macOS system HTTP/HTTPS proxy when shell proxy vars are unset."""
    env = dict(os.environ)
    if any(env.get(k) for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")):
        return env
    if sys.platform != "darwin":
        return env
    try:
        proc = subprocess.run(["scutil", "--proxy"], capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode != 0:
            return env
        txt = proc.stdout or ""
        m_https_en = re.search(r"HTTPSEnable\s*:\s*1", txt)
        m_https_host = re.search(r"HTTPSProxy\s*:\s*(\S+)", txt)
        m_https_port = re.search(r"HTTPSPort\s*:\s*(\d+)", txt)
        m_http_en = re.search(r"HTTPEnable\s*:\s*1", txt)
        m_http_host = re.search(r"HTTPProxy\s*:\s*(\S+)", txt)
        m_http_port = re.search(r"HTTPPort\s*:\s*(\d+)", txt)
        if m_https_en and m_https_host and m_https_port:
            proxy_url = f"http://{m_https_host.group(1)}:{m_https_port.group(1)}"
            env["HTTPS_PROXY"] = proxy_url
            env["https_proxy"] = proxy_url
        if m_http_en and m_http_host and m_http_port:
            proxy_url = f"http://{m_http_host.group(1)}:{m_http_port.group(1)}"
            env["HTTP_PROXY"] = proxy_url
            env["http_proxy"] = proxy_url
    except Exception:
        pass
    return env


def _run_git(args: List[str], use_proxy: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(REPO_ROOT),
        env=_detect_proxy_env() if use_proxy else None,
        capture_output=True,
        text=True,
        check=False,
    )


def _ahead_commit_count() -> int:
    proc = _run_git(["rev-list", "--count", "origin/main..HEAD"])
    if proc.returncode != 0:
        return 0
    try:
        return int((proc.stdout or "0").strip())
    except ValueError:
        return 0


def _ensure_relative_fetch() -> List[str]:
    """Auto-heal root-relative fetch('/data/dashboard.json') that breaks GitHub Pages subpath."""
    fixed: List[str] = []
    for rel in ("docs/app.js", "dashboard/app.js"):
        p = REPO_ROOT / rel
        if p.is_file():
            txt = p.read_text(encoding="utf-8")
            if 'fetch("/data/dashboard.json' in txt:
                p.write_text(txt.replace('fetch("/data/dashboard.json', 'fetch("./data/dashboard.json'), encoding="utf-8")
                fixed.append(rel)
    return fixed


def _find_chrome_binary() -> str:
    env_bin = os.environ.get("CHROME_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    for candidate in DEFAULT_CHROME_PATHS:
        if Path(candidate).is_file():
            return candidate
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return ""


class _QuietHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return


def _capture_overview_screenshot(
    target_png: Path,
    width: int = 1360,
    height: int = 1180,
) -> Tuple[bool, str]:
    chrome = _find_chrome_binary()
    if not chrome:
        return False, "chrome_not_found"

    docs_dir = REPO_ROOT / "docs"
    if not (docs_dir / "index.html").is_file():
        return False, "docs_index_not_found"

    handler = functools.partial(_QuietHTTPRequestHandler, directory=str(docs_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with tempfile.TemporaryDirectory(prefix="daily100_shot_") as tmp_dir:
            tmp_png = Path(tmp_dir) / "dashboard-overview.png"
            cmd = [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--hide-scrollbars",
                "--force-device-scale-factor=1",
                f"--window-size={width},{height}",
                "--virtual-time-budget=6000",
                f"--screenshot={tmp_png}",
                f"http://127.0.0.1:{port}/index.html",
            ]
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or f"exit_{proc.returncode}").strip()
                return False, f"chrome_failed: {err[:200]}"
            if not tmp_png.is_file() or tmp_png.stat().st_size <= 20_000:
                size = tmp_png.stat().st_size if tmp_png.is_file() else 0
                return False, f"screenshot_too_small ({size} bytes)"
            target_png.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(tmp_png, target_png)
            return True, ""
    except subprocess.TimeoutExpired:
        return False, "chrome_timeout"
    except Exception as exc:
        return False, f"capture_error: {exc}"
    finally:
        server.shutdown()
        server.server_close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Sanitize & sync live dashboard JSON to GitHub Pages")
    parser.add_argument(
        "--source",
        default=os.environ.get("DAILY_100_SOURCE_JSON", "").strip(),
        help="Path to local live dashboard.json (or set DAILY_100_SOURCE_JSON)",
    )
    parser.add_argument(
        "--target",
        default=str(TARGET_JSON),
        help="Target JSON path inside this repo (default: docs/data/dashboard.json)",
    )
    parser.add_argument(
        "--allow-dry-run",
        action="store_true",
        help="Allow syncing non-live dashboard JSON (disabled by default to protect public live board)",
    )
    parser.add_argument(
        "--push",
        action="store_true",
        help="Commit and push to origin main if dashboard content changed",
    )
    parser.add_argument(
        "--skip-screenshot",
        action="store_true",
        help="Skip refreshing docs/assets/dashboard-overview.png",
    )
    parser.add_argument(
        "--force-screenshot",
        action="store_true",
        help="Refresh docs/assets/dashboard-overview.png even if dashboard.json did not change",
    )
    args = parser.parse_args()

    if not args.source:
        print(json.dumps({"ok": False, "error": "Missing --source or DAILY_100_SOURCE_JSON"}, ensure_ascii=False))
        return 1

    src_path = Path(args.source).expanduser().resolve()
    if not src_path.is_file():
        print(json.dumps({"ok": False, "error": f"Source file not found: {src_path}"}, ensure_ascii=False))
        return 1

    raw = json.loads(src_path.read_text(encoding="utf-8"))
    mode = str(raw.get("mode", "")).strip().lower()
    if mode != "live" and not args.allow_dry_run:
        print(
            json.dumps(
                {
                    "ok": True,
                    "skipped": True,
                    "reason": f"Source mode is {mode!r} (not 'live'); public live dashboard preserved.",
                },
                ensure_ascii=False,
            )
        )
        return 0

    clean = sanitize_dashboard(raw)
    target_path = Path(args.target).resolve()
    target_path.parent.mkdir(parents=True, exist_ok=True)

    changed = True
    if target_path.is_file():
        try:
            existing = json.loads(target_path.read_text(encoding="utf-8"))
            if _semantic_payload(existing) == _semantic_payload(clean):
                changed = False
        except Exception:
            changed = True

    fixed_assets = _ensure_relative_fetch()
    need_screenshot = not args.skip_screenshot and (
        changed or args.force_screenshot or not OVERVIEW_PNG.is_file()
    )

    if not changed and not fixed_assets and not need_screenshot:
        pushed_pending = False
        if args.push and _ahead_commit_count() > 0:
            push = _run_git(["push", "origin", "main"], use_proxy=True)
            if push.returncode != 0:
                print(json.dumps({"ok": False, "error": push.stderr.strip()}, ensure_ascii=False))
                return 1
            pushed_pending = True
        print(
            json.dumps(
                {"ok": True, "changed": False, "overview_updated": False, "pushed": pushed_pending},
                ensure_ascii=False,
            )
        )
        return 0

    if changed:
        target_path.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    overview_updated = False
    overview_error = ""
    if need_screenshot:
        overview_updated, overview_error = _capture_overview_screenshot(OVERVIEW_PNG)

    if not changed and not fixed_assets and not overview_updated:
        res: Dict[str, Any] = {
            "ok": True,
            "changed": False,
            "overview_updated": False,
            "pushed": False,
        }
        if overview_error:
            res["overview_error"] = overview_error
        print(json.dumps(res, ensure_ascii=False))
        return 0

    pushed = False
    if args.push:
        to_stage = [str(target_path.relative_to(REPO_ROOT))] if changed else []
        to_stage.extend(fixed_assets)
        if overview_updated:
            to_stage.append(str(OVERVIEW_PNG.relative_to(REPO_ROOT)))
        trade_date = (clean.get("latest_decision") or {}).get("trade_date") or "latest"
        if to_stage:
            _run_git(["add", *to_stage])
        diff = _run_git(["diff", "--cached", "--quiet"])
        if diff.returncode != 0:
            commit = _run_git(["commit", "-m", f"chore(live): update public dashboard ({trade_date})"])
            if commit.returncode != 0:
                print(json.dumps({"ok": False, "error": commit.stderr.strip()}, ensure_ascii=False))
                return 1
        if diff.returncode != 0 or _ahead_commit_count() > 0:
            push = _run_git(["push", "origin", "main"], use_proxy=True)
            if push.returncode != 0:
                print(json.dumps({"ok": False, "error": push.stderr.strip()}, ensure_ascii=False))
                return 1
            pushed = True

    out: Dict[str, Any] = {
        "ok": True,
        "changed": changed,
        "overview_updated": overview_updated,
        "pushed": pushed,
        "trade_date": (clean.get("latest_decision") or {}).get("trade_date", ""),
        "mode": clean.get("mode", ""),
        "target": str(target_path),
    }
    if overview_error:
        out["overview_error"] = overview_error
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
