#!/usr/bin/env python3
"""One-way sanitized sync from the private live trading repo (fund-230-agent) to daily-100-fund.

Design principles:
1. Strict whitelist: ONLY core strategy/config/dashboard/test files are eligible for sync.
   Private ops helpers, local.json, SQLite databases, and publishing scripts are NEVER synced.
2. OSS feature preservation:
   - Keeps `PublicFundClient` & `create_data_client()` in `core/data_provider.py`
   - Keeps `feishu` webhook support in `core/notifier.py`
   - Automatically adapts `FuyaoClient()` -> `create_data_client()` in synced workflows
   - Keeps `./data/dashboard.json` relative path and GitHub CTA in `dashboard/` & `docs/`
3. Privacy & brand redline gate:
   - Blocks local user paths, subaccount IDs, tokens/keys, tracked secrets, and legacy brand strings.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

OSS_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LIVE_ROOT = OSS_ROOT.parent / "fund-230-agent"

# Files synced verbatim from live repo -> OSS repo
VERBATIM_FILES: Tuple[str, ...] = (
    "config/pool.json",
    "config/strategy.json",
    "core/config.py",
    "core/fees.py",
    "core/store.py",
    "core/benchmark.py",
    "core/us_quota.py",
)

# Files synced from live repo, then adapted for zero-key / zero-broker dry-run OSS compatibility
WORKFLOW_CLIENT_ADAPT_FILES: Tuple[str, ...] = (
    "core/strategy.py",
    "core/dashboard_builder.py",
    "core/broker_ths.py",
    "workflows/precheck_1355.py",
    "workflows/reconcile_0900.py",
    "workflows/trade_1415.py",
    "tests/test_strategy.py",
)

# Files explicitly protected in OSS (never overwritten blindly from live repo)
OSS_PROTECTED_FILES: Tuple[str, ...] = (
    "core/data_provider.py",
    "core/notifier.py",
    "workflows/cli.py",
    "workflows/cloud_brief.py",
)

# Files/directories that MUST NEVER exist in OSS repo
FORBIDDEN_PATHS: Tuple[str, ...] = (
    "config/local.json",
    "ops/publish_helpers",
    "ops/build_daily_pack.py",
    "ops/capture_cards.py",
    "ops/check_session_health.py",
    "ops/run_daily_bundle.py",
)

GITHUB_CTA_HTML = (
    '          <a href="https://github.com/cp3hxc/daily-100-fund" target="_blank" '
    'rel="noopener noreferrer" class="studio-btn is-active" '
    'style="text-decoration:none;">⭐ GitHub 源码 · 抄作业</a>'
)

# Privacy patterns banned across all tracked/repo source & doc files
PRIVACY_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("macos_user_path", re.compile(r"/Users/[A-Za-z0-9_.-]+")),
    ("linux_home_path", re.compile(r"/home/[A-Za-z0-9_.-]+")),
    ("subaccount_id", re.compile(r"\bv00\d{6,}\b")),
    ("github_oauth_token", re.compile(r"gho_[A-Za-z0-9_]{10,}")),
    ("openai_like_key", re.compile(r"sk-[A-Za-z0-9]{16,}")),
)

# Legacy brand / forbidden public strings scanned in docs & user-facing guides
LEGACY_DOC_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("legacy_brand_name", re.compile(r"两点半不看盘")),
    ("legacy_time_1430", re.compile(r"14:30|两点半|两点一刻")),
    ("legacy_sp500_track", re.compile(r"标普\s*500")),
    ("legacy_win_rate", re.compile(r"日胜率")),
)

TEXT_EXTENSIONS = {
    ".py",
    ".md",
    ".json",
    ".js",
    ".html",
    ".css",
    ".yml",
    ".yaml",
    ".sh",
    ".ps1",
    ".txt",
}

SCAN_SKIP_DIRS = {".git", "__pycache__", "data", "logs", ".pytest_cache"}


def _adapt_workflow_for_oss(text: str) -> str:
    """Replace direct FuyaoClient() usage with zero-key create_data_client()."""
    out = text.replace(
        "from core.data_provider import FuyaoClient, fetch_dividend_spread_snapshot, fetch_eastmoney_intraday_snapshots, sync_incremental",
        "from core.data_provider import create_data_client, fetch_dividend_spread_snapshot, fetch_eastmoney_intraday_snapshots, sync_incremental",
    )
    out = out.replace(
        "from core.data_provider import FuyaoClient, fetch_eastmoney_intraday_snapshots, sync_incremental",
        "from core.data_provider import create_data_client, fetch_eastmoney_intraday_snapshots, sync_incremental",
    )
    out = out.replace(
        "from core.data_provider import FuyaoClient, sync_incremental",
        "from core.data_provider import create_data_client, sync_incremental",
    )
    out = out.replace(
        "from core.data_provider import FuyaoClient",
        "from core.data_provider import create_data_client",
    )
    out = out.replace("client = FuyaoClient()", "client = create_data_client()")
    out = out.replace(
        'mock.patch.object(trade_1415, "FuyaoClient"',
        'mock.patch.object(trade_1415, "create_data_client"',
    )
    out = out.replace(
        """                resolved_buys, quota_fallback_notes = resolve_buy_orders_with_backups(
                    all_buys,
                    pool=pool,
                    unit_amount=float(strategy_cfg.get("unit_amount", 100.0)),
                    us_quota_monitor=us_quota_monitor,
                    cap_threshold=float(strategy_cfg.get("us_basket_core_cap_threshold", 100.0)),
                    allow_us_tier3_buy=allow_us_t3,
                )""",
        """                resolved_buys, quota_fallback_notes = resolve_buy_orders_with_backups(
                    all_buys,
                    pool=pool,
                    unit_amount=float(strategy_cfg.get("unit_amount", 100.0)),
                    preflight_fn=((lambda _c, _a: {"ok": True, "dry_run": True}) if effective_dry_run else None),
                    us_quota_monitor=us_quota_monitor,
                    cap_threshold=float(strategy_cfg.get("us_basket_core_cap_threshold", 100.0)),
                    allow_us_tier3_buy=allow_us_t3,
                )""",
    )
    out = out.replace(
        """    if not buys:
        return []

    preflights = {}
    with ThreadPoolExecutor(max_workers=min(3, len(buys))) as executor:
        fut_map = {executor.submit(preflight_buy_check, b["code"], float(b["amount"])): b["code"] for b in buys}
        for fut in as_completed(fut_map):
            code = fut_map[fut]
            preflights[code] = fut.result()

    if dry_run:
        return [
            {
                "fund_code": b["code"],
                "fund_name": b["name"],
                "amount": b["amount"],
                "source": b.get("source", "daily_budget"),
                "status": "DRY_RUN_READY",
                "order_id": "",
                "preflight": preflights[b["code"]],
            }
            for b in buys
        ]""",
        """    if not buys:
        return []

    if dry_run:
        return [
            {
                "fund_code": b["code"],
                "fund_name": b["name"],
                "amount": b["amount"],
                "source": b.get("source", "daily_budget"),
                "status": "DRY_RUN_READY",
                "order_id": "",
                "preflight": {"dry_run": True},
            }
            for b in buys
        ]

    preflights = {}
    with ThreadPoolExecutor(max_workers=min(3, len(buys))) as executor:
        fut_map = {executor.submit(preflight_buy_check, b["code"], float(b["amount"])): b["code"] for b in buys}
        for fut in as_completed(fut_map):
            code = fut_map[fut]
            preflights[code] = fut.result()""",
    )
    out = out.replace(
        """    if not sells:
        return []

    preflights: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(3, len(sells))) as executor:
        fut_map = {
            executor.submit(
                preflight_sell_check,
                s["code"],
                float(s["sell_amount"]),
                subaccount_id,
                (redeem_tiers_by_code or {}).get(s["thscode"]),
                min_hold_days,
                min_sell_amount,
                (fallback_lots_by_code or {}).get(s["thscode"]),
                as_of_date,
            ): s["code"]
            for s in sells
        }
        for fut in as_completed(fut_map):
            code = fut_map[fut]
            preflights[code] = fut.result()

    if dry_run:
        return [
            {
                "fund_code": s["code"],
                "fund_name": s["name"],
                "amount": preflights[s["code"]]["gross_amount"],
                "share_vol": preflights[s["code"]]["share_vol"],
                "est_fee": preflights[s["code"]]["est_fee"],
                "est_net_amount": preflights[s["code"]]["est_net_amount"],
                "status": "DRY_RUN_READY" if preflights[s["code"]]["can_sell"] else f"FEE_GUARD_SKIPPED: {preflights[s['code']]['blocked_reason']}",
                "order_id": "",
                "preflight": preflights[s["code"]],
            }
            for s in sells
        ]""",
        """    if not sells:
        return []

    if dry_run:
        return [
            {
                "fund_code": s["code"],
                "fund_name": s["name"],
                "amount": float(s.get("sell_amount", 0.0)),
                "share_vol": 0.0,
                "est_fee": 0.0,
                "est_net_amount": float(s.get("sell_amount", 0.0)),
                "status": "DRY_RUN_READY",
                "order_id": "",
                "preflight": {"dry_run": True},
            }
            for s in sells
        ]

    preflights: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(3, len(sells))) as executor:
        fut_map = {
            executor.submit(
                preflight_sell_check,
                s["code"],
                float(s["sell_amount"]),
                subaccount_id,
                (redeem_tiers_by_code or {}).get(s["thscode"]),
                min_hold_days,
                min_sell_amount,
                (fallback_lots_by_code or {}).get(s["thscode"]),
                as_of_date,
            ): s["code"]
            for s in sells
        }
        for fut in as_completed(fut_map):
            code = fut_map[fut]
            preflights[code] = fut.result()""",
    )
    # OSS strategy.py: zero-key free mode falls back to 60-day MA when pe5y is None (unless pe5y_anomaly circuit-breaker tripped)
    out = out.replace(
        '            over_bias = (not use_pe) and m["bias60_pct"] >= eff_bias_th',
        '            over_bias = ((not use_pe) or (m["pe5y"] is None and not m.get("pe5y_anomaly", False))) and m["bias60_pct"] >= eff_bias_th',
    )
    out = out.replace(
        """        if use_pe:
            if m["pe5y"] is None:
                # Skip PE5Y-based equity when PE5Y is missing or suppressed by the bidirectional jump circuit-breaker
                continue
            if m["pe5y"] < float(cfg["equity_pe_buy_threshold"]) and m["bias60_pct"] <= max_eq_bias:
                val_ok = True
                base_score = float(m["pe5y"])
        else:""",
        """        effective_use_pe = use_pe and (m["pe5y"] is not None)
        if use_pe and m.get("pe5y_anomaly", False):
            # Skip PE5Y-based equity when suppressed by the bidirectional jump circuit-breaker
            continue
        if effective_use_pe:
            if m["pe5y"] < float(cfg["equity_pe_buy_threshold"]) and m["bias60_pct"] <= max_eq_bias:
                val_ok = True
                base_score = float(m["pe5y"])
        else:""",
    )
    out = out.replace(
        '        entry = (rank_score, base_score, m["bias60_pct"], f, m, use_pe, f_buy_b, f_strong_b)',
        '        entry = (rank_score, base_score, m["bias60_pct"], f, m, effective_use_pe, f_buy_b, f_strong_b)',
    )
    # OSS dashboard_builder.py: show MA-based temperature label in zero-key mode instead of "等待更新"
    out = out.replace(
        """    if avg_pe5y is None:
        temp_label = "等待更新\"""",
        """    if avg_pe5y is None:
        eq_biases = [
            float(b["bias60_pct"])
            for b in board
            if b.get("asset_class") == "equity" and b.get("bias60_pct") is not None
        ]
        if not eq_biases:
            temp_label = "等待更新"
        else:
            avg_bias = sum(eq_biases) / len(eq_biases)
            if avg_bias < -4.0:
                temp_label = "偏冷 · 均线低吸（免费净值）"
            elif avg_bias < -1.0:
                temp_label = "微凉 · 适合低吸（免费净值）"
            elif avg_bias < 3.0:
                temp_label = "适中 · 挑便宜买（免费净值）"
            else:
                temp_label = "偏热 · 严防追高（免费净值）\"""",
    )
    # OSS trade_1415.py: remove private Antigravity writer hook & public dashboard sync hook, add explicit non-trading-day dry-run note
    out = re.sub(
        r"def _maybe_sync_public_dashboard\(.*?\n\n\ndef _notify_writer_conversation\(",
        '''def _maybe_sync_public_dashboard(local: Dict[str, Any], dash_path: Optional[Path], mode: str) -> Dict[str, Any]:
    """Optional public dashboard sync hook (disabled by default in public OSS edition)."""
    return {"triggered": False, "reason": "optional hook disabled in OSS"}


def _notify_writer_conversation(''',
        out,
        count=1,
        flags=re.S,
    )
    out = re.sub(
        r"def _notify_writer_conversation\(.*?\n\n\ndef run_trade_pipeline\(",
        '''def _notify_writer_conversation(conversation_id: str, report_path: str, trade_date: str, headline: str) -> Dict[str, Any]:
    """Optional external notification hook (disabled by default in public OSS edition)."""
    return {"triggered": False, "reason": "optional hook disabled in OSS"}


def run_trade_pipeline(''',
        out,
        count=1,
        flags=re.S,
    )
    out = out.replace(
        '            "eval_data_date": eval_date,',
        '            "eval_data_date": eval_date,\n            **({"non_trading_day_note": f"今日（{today_str}）非A股交易日，以下按最近交易日 {eval_date} 净值模拟演练"} if (not is_td and effective_dry_run) else {}),',
    )
    return out


def _adapt_dashboard_app_js(text: str) -> str:
    """Ensure dashboard fetches ./data/dashboard.json via relative path for GitHub Pages."""
    return text.replace('fetch("/data/dashboard.json', 'fetch("./data/dashboard.json')


def _adapt_dashboard_index_html(text: str) -> str:
    """Ensure dashboard keeps the GitHub CTA link."""
    if "https://github.com/cp3hxc/daily-100-fund" in text:
        return text
    anchor = '<button type="button" class="studio-btn studio-btn-ghost" id="btnPureShot" title="打开无工具栏纯净单卡页面">纯净截图</button>'
    if anchor in text:
        return text.replace(anchor, f"{anchor}\n{GITHUB_CTA_HTML}", 1)
    return text


def apply_sync(live_root: Path, oss_root: Path) -> List[str]:
    """Sync whitelisted files from live_root to oss_root with OSS preservation patches."""
    if not live_root.is_dir():
        raise FileNotFoundError(f"Live repository not found: {live_root}")

    updated: List[str] = []

    for rel in VERBATIM_FILES:
        src = live_root / rel
        dst = oss_root / rel
        if not src.is_file():
            raise FileNotFoundError(f"Missing live source file: {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        updated.append(rel)

    for rel in WORKFLOW_CLIENT_ADAPT_FILES:
        src = live_root / rel
        dst = oss_root / rel
        if not src.is_file():
            raise FileNotFoundError(f"Missing live workflow file: {src}")
        adapted = _adapt_workflow_for_oss(src.read_text(encoding="utf-8"))
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(adapted, encoding="utf-8")
        updated.append(rel)

    # Sync dashboard UI from live dashboard -> BOTH dashboard/ and docs/
    live_dash = live_root / "dashboard"
    if live_dash.is_dir():
        for name in ("app.js", "index.html", "styles.css"):
            src = live_dash / name
            if not src.is_file():
                continue
            raw = src.read_text(encoding="utf-8")
            if name == "app.js":
                content = _adapt_dashboard_app_js(raw)
            elif name == "index.html":
                content = _adapt_dashboard_index_html(raw)
            else:
                content = raw
            for target_dir in ("dashboard", "docs"):
                dst = oss_root / target_dir / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(content, encoding="utf-8")
                updated.append(f"{target_dir}/{name}")

    return updated


def scan_privacy_and_gates(oss_root: Path) -> List[str]:
    """Run privacy, forbidden-path, OSS-preservation, and legacy-brand checks."""
    issues: List[str] = []

    # 1. Forbidden files/dirs must not exist
    for rel in FORBIDDEN_PATHS:
        if (oss_root / rel).exists():
            issues.append(f"Forbidden private path exists in OSS repo: {rel}")

    # 2. Protected OSS capabilities must remain intact
    dp_text = (oss_root / "core" / "data_provider.py").read_text(encoding="utf-8")
    if "class PublicFundClient" not in dp_text or "def create_data_client" not in dp_text:
        issues.append("core/data_provider.py lost PublicFundClient or create_data_client")

    notif_text = (oss_root / "core" / "notifier.py").read_text(encoding="utf-8")
    if 'provider == "feishu"' not in notif_text:
        issues.append("core/notifier.py lost feishu webhook support")

    for wf_rel in WORKFLOW_CLIENT_ADAPT_FILES:
        wf_text = (oss_root / wf_rel).read_text(encoding="utf-8")
        if wf_rel.startswith("workflows/") and "client = FuyaoClient()" in wf_text:
            issues.append(f"{wf_rel} calls FuyaoClient() directly instead of create_data_client()")

    for dash_dir in ("dashboard", "docs"):
        app_js = (oss_root / dash_dir / "app.js").read_text(encoding="utf-8")
        idx_html = (oss_root / dash_dir / "index.html").read_text(encoding="utf-8")
        if 'fetch("./data/dashboard.json' not in app_js:
            issues.append(f"{dash_dir}/app.js missing relative ./data/dashboard.json fetch")
        if 'fetch("/data/dashboard.json' in app_js:
            issues.append(f"{dash_dir}/app.js uses root-relative /data/dashboard.json")
        if "https://github.com/cp3hxc/daily-100-fund" not in idx_html:
            issues.append(f"{dash_dir}/index.html missing GitHub CTA link")

    # 3. Git tracked secret files check (if .git exists)
    if (oss_root / ".git").exists():
        proc = subprocess.run(
            ["git", "-C", str(oss_root), "ls-files"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            for tracked in proc.stdout.splitlines():
                if tracked == "config/local.json" or tracked.startswith("data/") or tracked.startswith("logs/"):
                    issues.append(f"Sensitive file is tracked by git: {tracked}")

    # 4. Privacy pattern scan across repo text files
    # Skip self-definition regexes in sync scripts and guard tests
    privacy_skip_files = {
        "scripts/sync_from_live.py",
        "scripts/sync_live_dashboard.py",
        "tests/test_pages_guard.py",
    }
    for path in sorted(oss_root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(oss_root).as_posix()
        if any(part in SCAN_SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT_EXTENSIONS:
            continue
        if rel in privacy_skip_files:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, pat in PRIVACY_PATTERNS:
            m = pat.search(text)
            if m:
                issues.append(f"Privacy leak [{label}] in {rel}: {m.group(0)!r}")

    # 5. Legacy brand / track-name scan on user-facing markdown docs
    doc_targets = [
        oss_root / "README.md",
        oss_root / "README_EN.md",
        oss_root / "SKILL.md",
    ] + sorted((oss_root / "docs").glob("*.md"))
    for doc_path in doc_targets:
        if not doc_path.is_file():
            continue
        rel = doc_path.relative_to(oss_root).as_posix()
        text = doc_path.read_text(encoding="utf-8")
        for label, pat in LEGACY_DOC_PATTERNS:
            m = pat.search(text)
            if m:
                issues.append(f"Legacy wording [{label}] in {rel}: {m.group(0)!r}")

    return issues


def check_live_drift(live_root: Path, oss_root: Path) -> List[str]:
    """Report content drift between live_root and oss_root on whitelisted files."""
    if not live_root.is_dir():
        return []
    drifts: List[str] = []
    for rel in VERBATIM_FILES:
        src = live_root / rel
        dst = oss_root / rel
        if not dst.is_file() or src.read_bytes() != dst.read_bytes():
            drifts.append(rel)
    for rel in WORKFLOW_CLIENT_ADAPT_FILES:
        src = live_root / rel
        dst = oss_root / rel
        expected = _adapt_workflow_for_oss(src.read_text(encoding="utf-8"))
        if not dst.is_file() or dst.read_text(encoding="utf-8") != expected:
            drifts.append(rel)
    return drifts


def main() -> int:
    parser = argparse.ArgumentParser(description="Sanitized one-way sync from fund-230-agent to daily-100-fund.")
    parser.add_argument("--live-root", type=Path, default=DEFAULT_LIVE_ROOT, help="Path to private live repo")
    parser.add_argument("--apply", action="store_true", help="Apply whitelisted sync to OSS repo")
    parser.add_argument("--check", action="store_true", help="Check drift, OSS protections, privacy, and doc redlines")
    args = parser.parse_args()

    if not args.apply and not args.check:
        args.check = True

    if args.apply:
        updated = apply_sync(args.live_root, OSS_ROOT)
        print(f"Synced {len(updated)} files from {args.live_root.name} -> {OSS_ROOT.name}:")
        for rel in updated:
            print(f"  - {rel}")

    issues = scan_privacy_and_gates(OSS_ROOT)
    drifts = check_live_drift(args.live_root, OSS_ROOT) if args.live_root.is_dir() else []

    if drifts:
        print(f"Drift detected ({len(drifts)} files differ from live repo):")
        for d in drifts:
            print(f"  * {d}")
    if issues:
        print(f"Gate check FAILED ({len(issues)} issues):")
        for it in issues:
            print(f"  ! {it}")
        return 1

    if drifts and not args.apply:
        print("Check FAILED: run with --apply to sync whitelisted updates.")
        return 2

    print("sync_from_live check PASSED: 0 drift, 0 privacy leaks, all OSS protections intact.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
