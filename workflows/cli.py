"""Unified CLI for daily-100-fund."""

import argparse
import functools
import http.server
import json
import os
import platform
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.benchmark import run_or_load_backtest
from core.config import DATA_DIR, load_local, load_pool, load_strategy
from core.dashboard_builder import _short_fund_name, build_and_write_outputs
from core.data_provider import create_data_client, resolve_fuyao_key, sync_incremental
from core.store import Store
from workflows.precheck_1355 import run_precheck
from workflows.reconcile_0900 import run_reconcile
from workflows.trade_1415 import run_trade_pipeline


def cmd_init(force_backtest: bool = False) -> None:
    pool = load_pool()
    strategy_cfg = load_strategy()
    local = load_local()
    client = create_data_client()
    with Store(DATA_DIR / "fund230.db") as store:
        sync_stats = sync_incremental(client, pool, store)
        bt = run_or_load_backtest(store, pool, strategy_cfg, force=force_backtest)
        out = build_and_write_outputs(
            store=store,
            pool=pool,
            strategy_cfg=strategy_cfg,
            backtest_data=bt,
            mode="live" if local.get("live_enabled") else "dry-run",
        )
    print(
        json.dumps(
            {
                "ok": True,
                "sync_stats": sync_stats,
                "backtest_summary": bt.get("summary"),
                "outputs": {k: str(v) for k, v in out.items()},
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def _find_free_port(start_port: int, max_tries: int = 10) -> int:
    for p in range(start_port, start_port + max_tries):
        if not _is_port_open(p):
            return p
    return start_port


def cmd_serve(port: int, demo: bool = False) -> None:
    live_json = DATA_DIR / "dashboard.json"
    demo_json = PROJECT_ROOT / "demo" / "dashboard.demo.json"
    use_demo = demo or (not live_json.is_file() and demo_json.is_file())
    active_json = demo_json if use_demo else live_json

    class DashboardHandler(http.server.SimpleHTTPRequestHandler):
        def translate_path(self, path: str) -> str:
            clean = path.split("?", 1)[0].split("#", 1)[0]
            if clean in ("/data/dashboard.json", "data/dashboard.json"):
                return str(active_json)
            rel = clean.lstrip("/") or "index.html"
            return str(PROJECT_ROOT / "dashboard" / rel)

    class ReusableTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

    httpd = None
    bound_port = port
    last_err = None
    for candidate in range(port, port + 11):
        try:
            httpd = ReusableTCPServer(("127.0.0.1", candidate), DashboardHandler)
            bound_port = candidate
            break
        except OSError as exc:
            last_err = exc
            continue

    if httpd is None:
        print(f"无法启动本地看板：端口 {port}~{port + 10} 均被占用（{last_err}）。请用 --port 指定其他空闲端口。")
        sys.exit(1)

    with httpd:
        mode_hint = " [DEMO DATA]" if use_demo else ""
        if bound_port != port:
            print(f"端口 {port} 已被其他程序占用，已自动切换至 http://127.0.0.1:{bound_port}", flush=True)
        print(f"Serving daily-100-fund dashboard{mode_hint} at http://127.0.0.1:{bound_port}", flush=True)
        if use_demo and not demo:
            print("Tip: data/dashboard.json not found yet, automatically showing built-in demo data.", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nDashboard server stopped.")


def cmd_render() -> None:
    """Fast, offline rebuild of dashboard.json from local SQLite state (zero network/orders)."""
    pool = load_pool()
    strategy_cfg = load_strategy()
    local = load_local()
    with Store(DATA_DIR / "fund230.db") as store:
        bt = run_or_load_backtest(store, pool, strategy_cfg)
        decs = store.list_decisions(limit=1)
        mode = ((decs[0].get("_meta") or {}).get("mode") if decs else None) or (
            "live" if local.get("live_enabled") else "dry-run"
        )
        cached_holdings = store.get_meta("cached_holdings", [])
        out = build_and_write_outputs(
            store=store,
            pool=pool,
            strategy_cfg=strategy_cfg,
            backtest_data=bt,
            latest_decision=decs[0] if decs else None,
            live_holdings=cached_holdings,
            mode=mode,
        )
    print(json.dumps({"ok": True, "mode": mode, "outputs": {k: str(v) for k, v in out.items()}}, ensure_ascii=False, indent=2))


def _is_port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def cmd_daily(dry_run: bool = False, force: bool = False, port: int = 8230) -> None:
    """One-shot pre-close routine: signal -> optional live order & verify -> dashboard JSON -> concise handoff summary."""
    t0 = time.monotonic()
    local = load_local()
    if not dry_run and not bool(local.get("live_enabled", False)):
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "config/local.json 中 live_enabled 为 false，请开启后再执行 daily，或追加 --dry-run 演练",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        sys.exit(1)

    res = run_trade_pipeline(
        dry_run=dry_run,
        force_non_trading_day=force,
        notify_writer=False,
    )
    elapsed_sec = round(time.monotonic() - t0, 2)
    port_occupied = _is_port_open(port)
    recommended_port = port if not port_occupied else _find_free_port(port + 1)
    dashboard_online = False
    base_url = f"http://127.0.0.1:{recommended_port}"
    if port_occupied:
        try:
            import urllib.request
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/data/dashboard.json", timeout=1) as resp:
                if resp.status == 200:
                    payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
                    if isinstance(payload, dict) and payload.get("generated_at") == (
                        json.loads((DATA_DIR / "dashboard.json").read_text(encoding="utf-8")).get("generated_at")
                        if (DATA_DIR / "dashboard.json").is_file()
                        else None
                    ):
                        dashboard_online = True
                        base_url = f"http://127.0.0.1:{port}"
        except Exception:
            dashboard_online = False

    if res.get("skipped"):
        print(
            json.dumps(
                {
                    "ok": True,
                    "handoff_summary": {
                        "skipped": True,
                        "reason": res.get("reason", ""),
                        "elapsed_sec": elapsed_sec,
                        "dashboard_url": f"{base_url}/",
                        "dashboard_online": dashboard_online,
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    decision = res.get("decision") or {}
    outputs = res.get("outputs") or {}
    orders = [
        {
            "short_name": _short_fund_name(o.get("fund_code", ""), o.get("fund_name", "")),
            "fund_code": o.get("fund_code", ""),
            "amount": o.get("amount", 0.0),
            "status": o.get("status", ""),
        }
        for o in (res.get("order_results") or [])
    ]

    summary = {
        "trade_date": res.get("trade_date", ""),
        "eval_data_date": res.get("eval_data_date", ""),
        **({"non_trading_day_note": res["non_trading_day_note"]} if res.get("non_trading_day_note") else {}),
        "mode": res.get("mode", "dry-run"),
        "elapsed_sec": elapsed_sec,
        "already_executed": bool(res.get("already_executed", False)),
        "preserved_live_record": bool(res.get("preserved_live_record", False)),
        "headline": decision.get("headline", ""),
        "valuation_alerts": decision.get("valuation_alerts", []),
        "intraday_blocked": decision.get("intraday_blocked", []),
        "cap_blocked": decision.get("cap_blocked", []),
        "dividend_spread_snapshot": decision.get("dividend_spread_snapshot"),
        "orders": orders,
        "daily_report": outputs.get("daily_report", ""),
        "dashboard_json": outputs.get("dashboard", ""),
        "dashboard_url": f"{base_url}/",
        "dashboard_online": dashboard_online,
        "recommended_port": recommended_port,
        "shot_urls": {
            "radar_wechat": f"{base_url}/?shot=card-radar&w=680",
            "radar_xhs": f"{base_url}/?shot=card-radar&w=460",
            "poster_wechat": f"{base_url}/?shot=card-daily-poster&w=680",
            "poster_xhs": f"{base_url}/?shot=card-daily-poster&w=460",
            "returns_wechat": f"{base_url}/?shot=card-returns&w=680",
            "perf_wechat": f"{base_url}/?shot=card-perf&w=680",
        },
    }
    print(json.dumps({"ok": True, "handoff_summary": summary}, ensure_ascii=False, indent=2))


def _scheduler_template_for_os(system_name: str) -> str:
    lower = system_name.lower()
    if lower == "darwin":
        return "ops/install_macos_launchd.sh"
    if lower == "windows":
        return "ops/windows_task_scheduler.ps1"
    return "ops/crontab.example"


def _detect_aijijin_version(aijijin_path: str) -> tuple:
    """Safely read `aijijin --version` without ever failing offline or leaking tracebacks."""
    if not aijijin_path:
        return None, False
    try:
        proc = subprocess.run(
            [aijijin_path, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return None, False
        raw = (proc.stdout or proc.stderr or "").strip()
        m = re.search(r"(\d+)\.(\d+)\.(\d+)", raw)
        if not m:
            return None, False
        ver_tuple = tuple(int(x) for x in m.groups())
        return ".".join(m.groups()), ver_tuple >= (0, 3, 0)
    except Exception:
        return None, False


def build_doctor_report() -> dict:
    """Fast, offline environment & onboarding check for humans and AI agents."""
    local = load_local()
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 9)
    system_name = platform.system()
    local_cfg_path = PROJECT_ROOT / "config" / "local.json"
    db_path = DATA_DIR / "fund230.db"
    dash_path = DATA_DIR / "dashboard.json"

    fuyao_key, _ = resolve_fuyao_key()
    fuyao_configured = bool(fuyao_key)
    aijijin_path = shutil.which("aijijin") or ""
    broker_ver, broker_ver_ok = _detect_aijijin_version(aijijin_path)
    live_enabled = bool(local.get("live_enabled", False))
    port = int(local.get("dashboard_port", 8230))
    py_cmd = "py -3" if system_name.lower() == "windows" else "python3"
    scheduler_tpl = _scheduler_template_for_os(system_name)
    port_occupied = _is_port_open(port)
    dashboard_online = bool(port_occupied and dash_path.is_file())
    recommended_port = port if not port_occupied else _find_free_port(port + 1)

    if not py_ok:
        stage = "python_missing"
        stage_label = "需要先安装 Python 3.9 及以上版本"
    elif not db_path.is_file():
        stage = "not_initialized"
        stage_label = "环境已就绪，先运行 init 拉取免费公开净值并跑历史回测"
    elif live_enabled and broker_ver_ok:
        stage = "live_ready"
        stage_label = "已具备实盘条件（建议先运行 precheck 核对独立分仓与登录状态）"
    elif fuyao_configured:
        stage = "full_valuation_ready"
        stage_label = "已接入近 5 年 PE 估值源，可运行模拟决策或按需配置爱基金实盘"
    else:
        stage = "dry_run_ready"
        stage_label = "已可免费跑模拟演练与本地看板（无需任何账号和 API Key）"

    next_steps = []
    if not db_path.is_file():
        next_steps.append(f"{py_cmd} workflows/cli.py init")
    next_steps.append(f"{py_cmd} workflows/cli.py daily --dry-run")
    if not dashboard_online:
        serve_port = recommended_port if port_occupied else port
        next_steps.append(f"{py_cmd} workflows/cli.py serve --port {serve_port}")

    upgrade_menu = [
        {
            "id": "valuation_source",
            "title": "升级更细的 PE 估值源（可选）",
            "status": "已配置" if fuyao_configured else "当前使用免费公开净值（60日均线判断）",
            "action": "设置环境变量 FUYAO_API_KEY 后，自动开启近 5 年 PE 分位和盘中涨跌防追高",
        },
        {
            "id": "live_broker",
            "title": "接入同花顺爱基金实盘（可选）",
            "status": (
                f"已安装 aijijin {broker_ver}" + ("（已开启实盘）" if live_enabled else "（当前保持只读模拟）")
                if (aijijin_path and broker_ver)
                else (
                    "免费模拟暂不需要；若后续开实盘，请确认 aijijin >= 0.3.0 与当前 Python 环境一致"
                    if aijijin_path
                    else "免费模拟暂不需要；若后续开实盘，需安装官方 ThsFund-Skill（aijijin >= 0.3.0）"
                )
            ),
            "action": "准备爱基金账户和独立分仓，安装官方 Hithink-Tech-Org/ThsFund-Skill (>=0.3.0)，先跑 precheck 验证；聊天模式默认先出方案等你回复确认再下单",
        },
        {
            "id": "auto_schedule",
            "title": "开启每天自动定时运行（可选）",
            "status": f"已匹配当前系统模板：{scheduler_tpl}",
            "action": "详见 docs/AUTO_TRADING_GUIDE.md，配置定时任务与微信/飞书异常提醒",
        },
        {
            "id": "custom_pool",
            "title": "改成自己的基金池和每天预算（可选）",
            "status": "默认 9 类资产，基础 100 元/份，单日封顶 300 元",
            "action": "按需修改 config/pool.json（基金清单）与 config/strategy.json（金额与规则阈值）",
        },
    ]

    return {
        "ok": py_ok,
        "stage": stage,
        "stage_label": stage_label,
        "python": {"version": py_ver, "ok": py_ok, "recommended_cmd": py_cmd, "executable": sys.executable},
        "platform": {
            "system": system_name,
            "scheduler_template": scheduler_tpl,
        },
        "config": {
            "local_json_exists": local_cfg_path.is_file(),
            "live_enabled": live_enabled,
            "mode": "live" if live_enabled else "dry-run",
        },
        "providers": {
            "fuyao_key_configured": fuyao_configured,
            "active_data_provider": "fuyao_api" if fuyao_configured else "public_nav_fallback (zero-key)",
            "broker_cli_installed": bool(aijijin_path),
            "broker_cli_version": broker_ver,
            "broker_cli_version_ok": broker_ver_ok,
        },
        "state": {
            "db_initialized": db_path.is_file(),
            "dashboard_json_exists": dash_path.is_file(),
            "dashboard_port": port,
            "port_occupied": port_occupied,
            "recommended_port": recommended_port,
            "dashboard_online": dashboard_online,
        },
        "next_steps": next_steps,
        "upgrade_menu": upgrade_menu,
    }


def cmd_doctor() -> None:
    report = build_doctor_report()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["ok"]:
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="daily-100-fund CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="Fast offline environment and onboarding check for users and AI agents")

    p_init = sub.add_parser("init", help="Incremental sync + cached 3y backtest + dashboard JSON")
    p_init.add_argument("--force-backtest", action="store_true", help="Force recompute historical backtest")

    sub.add_parser("precheck", help="Pre-close health check (trading day, data source, subaccount, US quota)")

    p_run = sub.add_parser("run", help="Generate daily decision, optional live execution, and refresh dashboard")
    p_run.add_argument("--dry-run", action="store_true", help="Do not submit real orders")
    p_run.add_argument("--force", action="store_true", help="Run even on non-trading days")
    p_run.add_argument("--notify-writer", action="store_true", help="Trigger writer conversation handoff")

    p_daily = sub.add_parser("daily", help="Fast daily routine returning concise handoff_summary")
    p_daily.add_argument("--dry-run", action="store_true", help="Do not submit real orders")
    p_daily.add_argument("--force", action="store_true", help="Run even on non-trading days")
    p_daily.add_argument("--port", type=int, default=int(load_local().get("dashboard_port", 8230)))

    sub.add_parser("reconcile", help="Next-morning T+1 holdings & benchmark reconciliation")
    sub.add_parser("render", help="Rebuild dashboard JSON from cached SQLite state (offline)")

    p_serve = sub.add_parser("serve", help="Start local dashboard web server")
    p_serve.add_argument("--port", type=int, default=int(load_local().get("dashboard_port", 8230)))
    p_serve.add_argument("--demo", action="store_true", help="Serve built-in sanitized demo data without API keys")

    args = parser.parse_args()
    if args.command == "doctor":
        cmd_doctor()
    elif args.command == "init":
        cmd_init(force_backtest=args.force_backtest)
    elif args.command == "precheck":
        print(json.dumps(run_precheck(), ensure_ascii=False, indent=2))
    elif args.command == "run":
        res = run_trade_pipeline(
            dry_run=args.dry_run,
            force_non_trading_day=args.force,
            notify_writer=args.notify_writer,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.command == "daily":
        cmd_daily(dry_run=args.dry_run, force=args.force, port=args.port)
    elif args.command == "reconcile":
        print(json.dumps(run_reconcile(), ensure_ascii=False, indent=2))
    elif args.command == "render":
        cmd_render()
    elif args.command == "serve":
        cmd_serve(args.port, demo=args.demo)


if __name__ == "__main__":
    main()
