"""14:15 Decision, execution, dashboard refresh, and optional writer handoff."""

import json
import os
import subprocess
import sys
import urllib.request
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.benchmark import run_or_load_backtest
from core.broker_ths import (
    BrokerError,
    PartialExecutionError,
    check_health,
    fetch_subaccount_holdings,
    preflight_buy_check,
    preflight_sell_check,
    refresh_pending_order_statuses,
    resolve_buy_orders_with_backups,
    submit_live_buys,
    submit_live_sells,
)
from core.config import DATA_DIR, legacy_funds, load_local, load_pool, load_strategy, primary_funds, track_all_codes, us_basket_track
from core.dashboard_builder import build_and_write_outputs
from core.data_provider import create_data_client, fetch_dividend_spread_snapshot, fetch_eastmoney_intraday_snapshots, sync_incremental
from core.notifier import send_wechat_notice
from core.store import Store
from core.strategy import compute_fund_metrics, evaluate_day
from core.us_quota import evaluate_us_tier3_cleanup, plan_us_basket_sells, probe_us_quota_pool


def _maybe_sync_public_dashboard(local: Dict[str, Any], dash_path: Optional[Path], mode: str) -> Dict[str, Any]:
    """Optional public dashboard sync hook (disabled by default in public OSS edition)."""
    return {"triggered": False, "reason": "optional hook disabled in OSS"}


def _notify_writer_conversation(conversation_id: str, report_path: str, trade_date: str, headline: str) -> Dict[str, Any]:
    """Optional external notification hook (disabled by default in public OSS edition)."""
    return {"triggered": False, "reason": "optional hook disabled in OSS"}


def run_trade_pipeline(
    dry_run: bool = True,
    force_non_trading_day: bool = False,
    notify_writer: bool = False,
    allow_duplicate: bool = False,
) -> Dict[str, Any]:
    local = load_local()
    pool = load_pool()
    strategy_cfg = load_strategy()
    funds = primary_funds(pool)
    leg_funds = legacy_funds(pool)
    all_tracked_funds = funds + leg_funds

    # Safety lock: never submit real orders unless BOTH CLI flag dry_run=False AND local.json live_enabled=True
    effective_dry_run = dry_run or (not bool(local.get("live_enabled", False)))
    mode = "dry-run" if effective_dry_run else "live"

    today_str = date.today().strftime("%Y-%m-%d")
    dash_path = DATA_DIR / "dashboard.json"
    rep_path = DATA_DIR / "daily_reports" / f"{today_str}.json"

    with Store(DATA_DIR / "fund230.db") as store:
        today_orders = [
            o
            for o in store.list_orders(limit=50)
            if o.get("trade_date") == today_str
            and str(o.get("status") or "").upper() != "FAILED"
            and "失败" not in str(o.get("status") or "")
            and "撤单" not in str(o.get("status") or "")
        ]
        today_live_dec = next(
            (
                d
                for d in store.list_decisions(limit=10)
                if d.get("trade_date") == today_str and (d.get("_meta") or {}).get("mode") == "live"
            ),
            None,
        )

        # Hard lock: block same-day automatic re-runs if a previous live attempt aborted mid-execution
        exec_lock = store.get_meta("live_execution_lock") or {}
        if (
            not effective_dry_run
            and exec_lock.get("trade_date") == today_str
            and exec_lock.get("status") == "PARTIAL_ABORTED"
        ):
            raise BrokerError(
                f"当日实盘已锁死（存在部分执行异常，已成交 {exec_lock.get('completed_count', 0)} 笔）："
                f"{exec_lock.get('error', '')}；请人工核对同花顺订单并清理 meta_state.live_execution_lock 后再操作"
            )

        # Idempotent guard: prevent duplicate live orders on the same trading day
        if not effective_dry_run and not allow_duplicate and (today_orders or today_live_dec):
            return {
                "ok": True,
                "already_executed": True,
                "trade_date": today_str,
                "eval_data_date": (today_live_dec or {}).get("eval_data_date", today_str),
                "mode": "live",
                "decision": today_live_dec or {},
                "order_results": [
                    {
                        "fund_code": o["fund_code"],
                        "fund_name": o["fund_name"],
                        "amount": float(o["amount"]),
                        "status": o["status"],
                        "order_id": o.get("order_id", ""),
                    }
                    for o in reversed(today_orders)
                ],
                "outputs": {
                    "dashboard": str(dash_path),
                    "daily_report": str(rep_path),
                },
                "writer_handoff": {"triggered": False},
            }

        client = create_data_client()
        is_td = client.is_trading_day(today_str)
        if not is_td and not force_non_trading_day and effective_dry_run is False:
            return {"skipped": True, "reason": f"{today_str} 非 A 股交易日，自动跳过实盘执行"}

        sync_stats = sync_incremental(client, pool, store)
        bt = run_or_load_backtest(store, pool, strategy_cfg)

        navs = {f["thscode"]: store.load_nav_series(f["thscode"]) for f in all_tracked_funds}
        pe5ys = {f["thscode"]: store.load_pe5y_series(f["thscode"]) for f in all_tracked_funds}
        bench_code = pool["benchmark_primary"]["thscode"]
        bench_dates = sorted(navs.get(bench_code, {}).keys())
        common_dates = sorted(set.intersection(*(set(navs[f["thscode"]].keys()) for f in funds)))
        ref_dates = bench_dates or common_dates
        if not ref_dates:
            raise RuntimeError("本地净值缓存为空，请先执行 python3 workflows/cli.py init")

        eval_date = today_str if today_str in ref_dates else ref_dates[-1]

        # Intraday index/ETF snapshots (Fuyao primary + Eastmoney batch supplement for dividend/gold/bond/legacy)
        idx_codes = [f["index_thscode"] for f in all_tracked_funds if f.get("index_thscode")]
        snapshots: Dict[str, Dict[str, Any]] = {}
        try:
            snapshots = client.fetch_index_snapshots(idx_codes)
        except Exception:
            snapshots = {}

        missing_em_secids = [
            f["eastmoney_secid"]
            for f in all_tracked_funds
            if f.get("eastmoney_secid") and not (f.get("index_thscode") and f["index_thscode"] in snapshots)
        ]
        em_snapshots: Dict[str, Dict[str, Any]] = {}
        if missing_em_secids:
            try:
                em_snapshots = fetch_eastmoney_intraday_snapshots(missing_em_secids)
            except Exception:
                em_snapshots = {}

        # Fetch zero-key CSI Dividend yield vs China 10Y CGB spread (non-fatal, falls back to Bias60 if offline)
        div_spread_snap: Optional[Dict[str, Any]] = None
        div_track = next((f for f in funds if f.get("track_id") == "dividend"), None)
        if div_track and div_track.get("danjuan_index_code"):
            try:
                div_spread_snap = fetch_dividend_spread_snapshot(str(div_track["danjuan_index_code"]))
                if div_spread_snap:
                    store.set_meta("dividend_spread_snapshot", div_spread_snap)
            except Exception:
                div_spread_snap = store.get_meta("dividend_spread_snapshot")

        # Use cached subaccount_id & T+1 holdings (populated by 13:55 precheck & 09:00 reconcile)
        # to eliminate redundant serial aijijin subprocess cold starts at 14:15.
        sub_name = local.get("subaccount_name", "")
        acct_cache = store.get_meta("broker_account_cache") or {}
        cached_holdings = store.get_meta("cached_holdings")
        cached_holdings_date = store.get_meta("cached_holdings_date")
        subaccount_id = ""
        live_holdings: List[Dict[str, Any]] = []

        if (
            acct_cache.get("subaccount_name") == sub_name
            and acct_cache.get("subaccount_id")
            and cached_holdings is not None
            and cached_holdings_date == today_str
        ):
            subaccount_id = str(acct_cache["subaccount_id"])
            live_holdings = list(cached_holdings)
        else:
            try:
                if acct_cache.get("subaccount_name") == sub_name and acct_cache.get("subaccount_id"):
                    subaccount_id = str(acct_cache["subaccount_id"])
                else:
                    bh = check_health(
                        subaccount_name=sub_name,
                        sample_fund_code=pool["benchmark_primary"]["code"],
                        min_wallet_balance=float(local.get("min_wallet_balance", 300.0)),
                    )
                    subaccount_id = bh.get("subaccount_id", "")
                    if bh.get("subaccount_found") and subaccount_id:
                        store.set_meta(
                            "broker_account_cache",
                            {
                                "subaccount_name": sub_name,
                                "subaccount_id": subaccount_id,
                                "general_trade_id": bh.get("general_trade_id", ""),
                            },
                        )
                h_res = fetch_subaccount_holdings(sub_name, subaccount_id=subaccount_id)
                live_holdings = h_res.get("holdings") or []
                store.set_meta("cached_holdings", live_holdings)
                store.set_meta("cached_holdings_date", today_str)
            except (BrokerError, Exception) as exc:
                if not effective_dry_run:
                    err_msg = f"实盘持仓查询失败，硬中止当日交易（禁止回退旧缓存下单）：{exc}"
                    send_wechat_notice(f"【持仓查询异常中止】{today_str}", err_msg, local.get("notifier") or {})
                    raise BrokerError(err_msg) from exc
                live_holdings = list(cached_holdings) if cached_holdings is not None else []

        # Refresh non-terminal prior-day orders whenever broker holdings were refreshed (read-only trade detail)
        # so cached_holdings never advances ahead of orders table and causes temporary in-transit double-counting.
        if live_holdings or not effective_dry_run:
            try:
                pending_prev = [
                    o for o in store.list_pending_orders() if o.get("trade_date") != today_str
                ]
                if pending_prev:
                    status_map = refresh_pending_order_statuses([o["order_id"] for o in pending_prev])
                    for oid, new_status in status_map.items():
                        store.update_order_status(oid, new_status)
            except Exception:
                pass

        holdings_val: Dict[str, float] = {}
        holdings_by_code: Dict[str, float] = {}
        profit_pct_by_code: Dict[str, float] = {}
        us_track = us_basket_track(pool) or {}
        us_primary_ths = (us_track.get("primary") or {}).get("thscode") or "050025.OF"
        us_member_codes = set(track_all_codes(us_track)) if us_track else set()
        for h in live_holdings:
            amt_h = float(h.get("total_amount") or h.get("market_value") or 0.0)
            c6 = str(h.get("code") or str(h.get("thscode") or "").split(".")[0]).strip()
            holdings_by_code[c6] = holdings_by_code.get(c6, 0.0) + amt_h
            mv_h = float(h.get("market_value") or 0.0)
            pnl_h = float(h.get("profit") or 0.0)
            if mv_h - pnl_h > 0:
                profit_pct_by_code[c6] = round(pnl_h / (mv_h - pnl_h) * 100.0, 2)
            # Merge all US sub-fund holdings into the sp500 anchor thscode so 25% cap & rebalance evaluate combined US weight
            if c6 in us_member_codes:
                holdings_val[us_primary_ths] = round(holdings_val.get(us_primary_ths, 0.0) + amt_h, 2)
            else:
                holdings_val[h["thscode"]] = round(holdings_val.get(h["thscode"], 0.0) + amt_h, 2)

        # Probe tiered US equity quotas serially with rate-limiting (>=0.2s) before decision
        allow_us_t3 = bool(strategy_cfg.get("allow_us_tier3_buy", False))
        us_quota_monitor: Optional[Dict[str, Any]] = None
        if us_track and us_track.get("tiers"):
            try:
                us_quota_monitor = probe_us_quota_pool(
                    pool,
                    sleep_sec=float(strategy_cfg.get("us_quota_probe_interval_sec", 0.25)),
                    broker_check_fn=(preflight_buy_check if not effective_dry_run else None),
                    cap_threshold=float(strategy_cfg.get("us_basket_core_cap_threshold", 100.0)),
                    max_track_buy=float(strategy_cfg.get("unit_amount", 100.0)),
                    allow_tier3_buy=allow_us_t3,
                )
                tiers_count = len(us_track.get("tiers") or [])
                if not effective_dry_run and tiers_count > 0 and int(us_quota_monitor.get("probe_errors") or 0) >= tiers_count:
                    raise BrokerError(
                        f"美股额度探针全部失败（{us_quota_monitor.get('probe_errors')}/{tiers_count}只异常），硬中止当日交易"
                    )
                store.set_meta("us_quota_monitor", us_quota_monitor)
            except Exception as exc:
                if not effective_dry_run:
                    err_msg = f"实盘美股额度探针异常，硬中止当日交易（禁止回退旧缓存）：{exc}"
                    send_wechat_notice(f"【探针异常中止】{today_str}", err_msg, local.get("notifier") or {})
                    raise BrokerError(err_msg) from exc
                us_quota_monitor = store.get_meta("us_quota_monitor")

        # Compute rebalance cooldown days (merging any US sub-fund rebalance dates to sp500 anchor)
        last_rebal_map = store.last_rebalance_dates()
        last_gap = {}
        for f in all_tracked_funds:
            if f.get("track_id") == "sp500" and us_member_codes:
                us_dates = [last_rebal_map[c] for c in us_member_codes if c in last_rebal_map and last_rebal_map[c] in ref_dates]
                last_d = max(us_dates) if us_dates else None
            else:
                last_d = last_rebal_map.get(f["code"])
            if last_d and last_d in ref_dates:
                last_gap[f["thscode"]] = max(0, ref_dates.index(eval_date) - ref_dates.index(last_d))
            else:
                last_gap[f["thscode"]] = 999

        ma_window = int(strategy_cfg.get("ma_window", 60))
        metrics_by_code = {}
        for f in all_tracked_funds:
            c = f["thscode"]
            if not navs.get(c):
                continue
            idx_c = f.get("index_thscode")
            em_sec = f.get("eastmoney_secid")
            intraday_pct = None
            if idx_c and idx_c in snapshots:
                intraday_pct = snapshots[idx_c].get("price_change_ratio_pct")
            elif em_sec and em_sec in em_snapshots:
                intraday_pct = em_snapshots[em_sec].get("price_change_ratio_pct")
            f_dates = sorted(navs[c].keys())
            f_eligible_dates = [d for d in f_dates if d <= eval_date]
            f_target_date = f_eligible_dates[-1] if f_eligible_dates else eval_date
            sp_val = (div_spread_snap or {}).get("spread_pct") if f.get("track_id") == "dividend" else None
            metrics_by_code[c] = compute_fund_metrics(
                navs[c],
                pe5ys[c],
                f_dates,
                f_target_date,
                ma_window=ma_window,
                intraday_pct=intraday_pct,
                use_pe5y=bool(f.get("has_pe5y", True)),
                pe5y_jump_alert=float(strategy_cfg.get("pe5y_jump_alert_pct", 15.0)),
                dividend_spread_pct=sp_val,
            )

        tiers_by_code = {f["thscode"]: f.get("redeem_tiers") for f in all_tracked_funds}
        settle_days_by_code = {f["thscode"]: int(f.get("redeem_settle_days", 2)) for f in all_tracked_funds}
        for t_item in (us_track.get("tiers") or []):
            t_ths = t_item.get("thscode") or f"{t_item['code']}.OF"
            if t_item.get("redeem_tiers"):
                tiers_by_code[t_ths] = t_item["redeem_tiers"]
            settle_days_by_code[t_ths] = int(t_item.get("redeem_settle_days", 4))
        # Calendar-day FIFO fee protection (natural days) vs. trading-day rebalance cooldown
        min_hold_calendar_days = int(
            strategy_cfg.get("rebalance_min_hold_calendar_days", strategy_cfg.get("rebalance_min_hold_days", 7))
        )
        min_sell_amt = float(strategy_cfg.get("rebalance_min_sell_amount", 100.0))
        min_reb_val = float(strategy_cfg.get("rebalance_min_holding_val", 1000.0))
        trim_ratio = float(strategy_cfg.get("rebalance_trim_ratio", 0.20))
        cooldown_trading_days = int(
            strategy_cfg.get("rebalance_cooldown_trading_days", strategy_cfg.get("rebalance_cooldown_days", 20))
        )
        sb_rule = (strategy_cfg.get("track_rules") or {}).get("short_bond") or {}
        piggy_reload = bool(strategy_cfg.get("enable_piggybank_reload", True))
        piggy_min_val = float(sb_rule.get("reload_min_val", 400.0))
        piggy_cool_trading_days = int(sb_rule.get("reload_cooldown_days", 10))
        piggy_ratio = float(sb_rule.get("reload_ratio", 0.30))

        fallback_lots = store.confirmed_buy_lots_by_code(navs)
        eligible_sell_val: Dict[str, float] = {}
        expected_sell_fee_rates: Dict[str, float] = {}
        us_sub_eligible: Dict[str, float] = {}
        us_sub_fee_rates: Dict[str, float] = {}
        for f in all_tracked_funds:
            cls = f["asset_class"]
            c = f["thscode"]
            val = holdings_val.get(c, 0.0)
            if not subaccount_id or val <= 0:
                continue
            is_leg = bool(f.get("legacy_hold_only"))
            if is_leg:
                l_rule = (strategy_cfg.get("legacy_sell_rules") or {}).get(str(f.get("track_id") or "")) or {}
                l_min = float(l_rule.get("min_holding_val", 500.0))
                if not l_rule or val < l_min or last_gap.get(c, 999) < cooldown_trading_days:
                    continue
                target_sell = round(val * trim_ratio, 2)
            elif cls in ("equity", "gold"):
                if val < min_reb_val or last_gap.get(c, 999) < cooldown_trading_days:
                    continue
                target_sell = round(val * trim_ratio, 2)
            elif cls == "short_bond" and piggy_reload:
                if val < piggy_min_val or last_gap.get(c, 999) < piggy_cool_trading_days:
                    continue
                target_sell = round(val * piggy_ratio, 2)
            else:
                continue

            if f.get("track_id") == "sp500" and us_member_codes:
                us_total_elig = 0.0
                weighted_fee_num = 0.0
                for sub_c in us_member_codes:
                    sub_val = holdings_by_code.get(sub_c, 0.0)
                    if sub_val <= 0:
                        continue
                    sub_ths = f"{sub_c}.OF"
                    try:
                        pf_sub = preflight_sell_check(
                            fund_code=sub_c,
                            target_amount=min(sub_val, target_sell),
                            subaccount_id=subaccount_id,
                            redeem_tiers=tiers_by_code.get(sub_ths),
                            min_hold_days=min_hold_calendar_days,
                            min_sell_amount=1.0,
                            fallback_lots=fallback_lots.get(sub_ths),
                            as_of_date=today_str,
                        )
                        us_sub_eligible[sub_c] = pf_sub["eligible_value"]
                        us_sub_fee_rates[sub_c] = pf_sub["est_fee_rate"]
                        us_total_elig += pf_sub["eligible_value"]
                        weighted_fee_num += pf_sub["eligible_value"] * pf_sub["est_fee_rate"]
                    except BrokerError:
                        pass
                if us_sub_eligible:
                    eligible_sell_val[c] = round(us_total_elig, 2)
                    expected_sell_fee_rates[c] = round(weighted_fee_num / us_total_elig, 4) if us_total_elig > 0 else 0.0
                continue

            try:
                pf_sell = preflight_sell_check(
                    fund_code=f["code"],
                    target_amount=target_sell,
                    subaccount_id=subaccount_id,
                    redeem_tiers=tiers_by_code.get(c),
                    min_hold_days=min_hold_calendar_days,
                    min_sell_amount=min_sell_amt,
                    fallback_lots=fallback_lots.get(c),
                    as_of_date=today_str,
                )
                eligible_sell_val[c] = pf_sell["eligible_value"]
                expected_sell_fee_rates[c] = pf_sell["est_fee_rate"]
            except BrokerError:
                pass

        pending_rebal_cash = store.available_settled_rebalance_cash(
            as_of_date=today_str,
            settle_days_by_code=settle_days_by_code,
            trading_dates=ref_dates,
        )

        recent_buy_ctx = store.recent_equity_buy_context(
            nav_series_by_code=navs,
            ref_dates=ref_dates,
            as_of_date=today_str,
            unit_amount=float(strategy_cfg.get("unit_amount", 100.0)),
            us_member_codes=us_member_codes,
            us_anchor_thscode=us_primary_ths,
        )

        us_t3_hints: List[Dict[str, Any]] = []
        if bool(strategy_cfg.get("enable_us_tier3_cleanup_hint", True)) and us_track.get("tiers"):
            us_t3_hints = evaluate_us_tier3_cleanup(
                holdings_by_code=holdings_by_code,
                quota_monitor=us_quota_monitor,
                pool=pool,
                eligible_sell_by_code=us_sub_eligible or None,
                fee_rates_by_code=us_sub_fee_rates or None,
                profit_pct_by_code=profit_pct_by_code,
                cap_threshold=float(strategy_cfg.get("us_basket_core_cap_threshold", 100.0)),
            )

        decision = evaluate_day(
            trade_date=today_str,
            funds=funds,
            metrics_by_code=metrics_by_code,
            holdings_value=holdings_val,
            last_rebal_gap_days=last_gap,
            pending_rebal_cash=pending_rebal_cash,
            cfg=strategy_cfg,
            eligible_sell_value=eligible_sell_val or None,
            expected_sell_fee_rates=expected_sell_fee_rates or None,
            us_quota_monitor=us_quota_monitor,
            recent_buy_context=recent_buy_ctx,
            us_tier3_cleanup_hints=us_t3_hints,
            legacy_funds=leg_funds or None,
        )
        decision["eval_data_date"] = eval_date
        if div_spread_snap:
            decision["dividend_spread_snapshot"] = div_spread_snap

        # Execute or dry-run orders (sells first, then buys; persist each real leg immediately to SQLite)
        order_results: List[Dict[str, Any]] = []
        sell_results: List[Dict[str, Any]] = []
        submitted_sells_count = 0
        submitted_buys_count = 0

        def _update_persisted_status(res_item: Dict[str, Any]) -> None:
            oid = str(res_item.get("order_id") or "").strip()
            if oid and res_item.get("status"):
                store.update_order_status(oid, str(res_item["status"]))

        if decision["sells"]:
            expanded_sells: List[Dict[str, Any]] = []
            for s_item in decision["sells"]:
                if s_item.get("track_id") == "sp500" and us_track.get("tiers"):
                    us_s_legs, us_s_blocked = plan_us_basket_sells(
                        target_sell_amount=float(s_item["sell_amount"]),
                        holdings_by_code=holdings_by_code,
                        pool=pool,
                        eligible_sell_by_code=us_sub_eligible or None,
                        fee_rates_by_code=us_sub_fee_rates or None,
                        min_sell_amount=min_sell_amt,
                    )
                    if us_s_legs:
                        s_item["basket_sell_legs"] = us_s_legs
                        expanded_sells.extend(us_s_legs)
                    if us_s_blocked:
                        decision.setdefault("blocked_sells", []).extend(us_s_blocked)
                else:
                    expanded_sells.append(s_item)

            def _persist_sell_immediately(res_item: Dict[str, Any]) -> None:
                nonlocal submitted_sells_count
                if res_item.get("order_id"):
                    store.record_order(
                        trade_date=today_str,
                        fund_code=res_item["fund_code"],
                        fund_name=res_item["fund_name"],
                        side="SELL",
                        amount=res_item["amount"],
                        status=res_item["status"],
                        order_id=res_item.get("order_id", ""),
                        raw_obj=res_item,
                    )
                    submitted_sells_count += 1

            try:
                sell_results = submit_live_sells(
                    expanded_sells,
                    subaccount_id=subaccount_id,
                    dry_run=effective_dry_run,
                    redeem_tiers_by_code=tiers_by_code,
                    min_hold_days=min_hold_calendar_days,
                    min_sell_amount=1.0 if any(x.get("track_id") == "sp500" for x in expanded_sells) else min_sell_amt,
                    fallback_lots_by_code=fallback_lots,
                    as_of_date=today_str,
                    on_order_submitted=(None if effective_dry_run else _persist_sell_immediately),
                    on_order_status_updated=(None if effective_dry_run else _update_persisted_status),
                )
            except Exception as exc:
                is_partial = isinstance(exc, PartialExecutionError) or submitted_sells_count > 0
                if not effective_dry_run and is_partial:
                    store.set_meta(
                        "live_execution_lock",
                        {
                            "trade_date": today_str,
                            "status": "PARTIAL_ABORTED",
                            "side": "SELL",
                            "completed_count": submitted_sells_count,
                            "error": str(exc),
                            "locked_at": datetime.now().isoformat(timespec="seconds"),
                        },
                    )
                    err_msg = f"当日赎回部分执行异常（已成交 {submitted_sells_count} 笔并已落盘，已锁死当日自动重跑）：{exc}"
                    send_wechat_notice(f"【赎回部分执行锁死】{today_str}", err_msg, local.get("notifier") or {})
                else:
                    err_msg = f"当日赎回校验/提交中止：{exc}"
                    send_wechat_notice(f"【赎回异常中止】{today_str}", err_msg, local.get("notifier") or {})
                raise

        all_buys = decision["buys"] + decision["rebalance_buys"]
        quota_fallback_notes: List[Dict[str, Any]] = []
        if all_buys:
            def _persist_buy_immediately(res_item: Dict[str, Any]) -> None:
                nonlocal submitted_buys_count
                store.record_order(
                    trade_date=today_str,
                    fund_code=res_item["fund_code"],
                    fund_name=res_item["fund_name"],
                    side="BUY",
                    amount=res_item["amount"],
                    status=res_item["status"],
                    order_id=res_item.get("order_id", ""),
                    raw_obj=res_item,
                )
                submitted_buys_count += 1

            try:
                resolved_buys, quota_fallback_notes = resolve_buy_orders_with_backups(
                    all_buys,
                    pool=pool,
                    unit_amount=float(strategy_cfg.get("unit_amount", 100.0)),
                    preflight_fn=((lambda _c, _a: {"ok": True, "dry_run": True}) if effective_dry_run else None),
                    us_quota_monitor=us_quota_monitor,
                    cap_threshold=float(strategy_cfg.get("us_basket_core_cap_threshold", 100.0)),
                    allow_us_tier3_buy=allow_us_t3,
                )
                if quota_fallback_notes:
                    decision["quota_fallback_notes"] = quota_fallback_notes
                    # Attach transparent US basket breakdown back onto decision buys & board row
                    for note in quota_fallback_notes:
                        if note.get("action") == "us_basket_split":
                            legs = note.get("legs") or []
                            actual_amt = round(float(note.get("actual_amount") or 0.0), 2)
                            summary_txt = str(note.get("summary_text") or "")
                            for b_item in decision["buys"]:
                                if b_item.get("track_id") == "sp500" or str(b_item.get("code")) == str(note.get("from_code")):
                                    b_item["basket_legs"] = legs
                                    b_item["basket_summary"] = summary_txt
                                    b_item["amount"] = actual_amt
                            for row in decision.get("board") or []:
                                if row.get("track_id") == "sp500" or str(row.get("code")) == str(note.get("from_code")):
                                    row["buy_amount"] = actual_amt
                                    row["basket_leg_count"] = len(legs)
                                    row["basket_summary"] = summary_txt
                                    if len(legs) > 1:
                                        row["today_action"] = f"买入 {int(round(actual_amt))} 元 · 拼盘{len(legs)}只"
                                    else:
                                        row["today_action"] = f"买入 {int(round(actual_amt))} 元"
                    decision["daily_new_cash"] = round(sum(float(b["amount"]) for b in decision["buys"]), 2)
                    decision["total_buy_amount"] = round(
                        decision["daily_new_cash"] + float(decision.get("rebalance_cash_used") or 0.0), 2
                    )
                order_results = submit_live_buys(
                    resolved_buys,
                    subaccount_id=subaccount_id,
                    dry_run=effective_dry_run,
                    on_order_submitted=(None if effective_dry_run else _persist_buy_immediately),
                    on_order_status_updated=(None if effective_dry_run else _update_persisted_status),
                )
            except Exception as exc:
                is_partial = isinstance(exc, PartialExecutionError) or submitted_buys_count > 0 or submitted_sells_count > 0
                if not effective_dry_run and is_partial:
                    store.set_meta(
                        "live_execution_lock",
                        {
                            "trade_date": today_str,
                            "status": "PARTIAL_ABORTED",
                            "side": "BUY",
                            "completed_count": submitted_buys_count,
                            "sell_completed_count": submitted_sells_count,
                            "error": str(exc),
                            "locked_at": datetime.now().isoformat(timespec="seconds"),
                        },
                    )
                    err_msg = (
                        f"当日下单部分执行异常（买入已成交 {submitted_buys_count} 笔 / 赎回已成交 {submitted_sells_count} 笔"
                        f"，均已逐笔落盘，已锁死当日自动重跑）：{exc}"
                    )
                    send_wechat_notice(f"【下单部分执行锁死】{today_str}", err_msg, local.get("notifier") or {})
                else:
                    err_msg = f"当日下单校验/提交中止：{exc}"
                    send_wechat_notice(f"【下单异常中止】{today_str}", err_msg, local.get("notifier") or {})
                raise
        order_results = sell_results + order_results

        # Never let a dry-run overwrite today's recorded live decision or dashboard outputs
        if effective_dry_run and today_live_dec is not None:
            return {
                "ok": True,
                "preserved_live_record": True,
                "trade_date": today_str,
                "eval_data_date": eval_date,
            **({"non_trading_day_note": f"今日（{today_str}）非A股交易日，以下按最近交易日 {eval_date} 净值模拟演练"} if (not is_td and effective_dry_run) else {}),
                "mode": mode,
                "sync_stats": sync_stats,
                "decision": decision,
                "order_results": order_results,
                "outputs": {
                    "dashboard": str(dash_path),
                    "daily_report": str(rep_path),
                },
                "writer_handoff": {"triggered": False},
            }

        store.save_decision(
            trade_date=today_str,
            mode=mode,
            summary=decision["headline"],
            total_buy=decision["total_buy_amount"],
            decision=decision,
        )

        out_paths = build_and_write_outputs(
            store=store,
            pool=pool,
            strategy_cfg=strategy_cfg,
            backtest_data=bt,
            latest_decision=decision,
            live_holdings=live_holdings,
            mode=mode,
        )

        public_sync_res = _maybe_sync_public_dashboard(local, out_paths.get("dashboard"), mode)

        if not effective_dry_run:
            send_wechat_notice(
                f"【14:18 实盘完成】{decision['headline']}",
                "\n".join(f"- {b['name']}({b['code']}): {int(b['amount'])}元 — {b['reason']}" for b in all_buys)
                or decision["headline"],
                local.get("notifier") or {},
            )

        writer_res = {"triggered": False}
        if notify_writer and (local.get("writer_handoff") or {}).get("enabled"):
            writer_res = _notify_writer_conversation(
                conversation_id=local["writer_handoff"].get("conversation_id", ""),
                report_path=str(out_paths.get("daily_report", "")),
                trade_date=today_str,
                headline=decision["headline"],
            )

        return {
            "trade_date": today_str,
            "eval_data_date": eval_date,
            **({"non_trading_day_note": f"今日（{today_str}）非A股交易日，以下按最近交易日 {eval_date} 净值模拟演练"} if (not is_td and effective_dry_run) else {}),
            "mode": mode,
            "sync_stats": sync_stats,
            "decision": decision,
            "order_results": order_results,
            "outputs": {k: str(v) for k, v in out_paths.items()},
            "public_dashboard_sync": public_sync_res,
            "writer_handoff": writer_res,
        }
