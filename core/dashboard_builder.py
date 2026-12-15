"""Export sanitized dashboard JSON and daily structured handoff reports."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import DATA_DIR, primary_funds
from core.store import Store

SHORT_FUND_NAMES = {
    "460300": "华泰柏瑞沪深300",
    "001052": "华夏中证500",
    "011860": "南方中证1000",
    "110026": "易方达创业板",
    "011614": "工银瑞信科创50",
    "012643": "招商中证红利",
    "002610": "博时黄金",
    "003376": "广发国开债",
}

WEEKDAYS_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _short_fund_name(code: str, full_name: str = "") -> str:
    clean_code = str(code or "").split(".")[0].strip()
    if clean_code in SHORT_FUND_NAMES:
        return SHORT_FUND_NAMES[clean_code]
    name = str(full_name or "").strip()
    for suffix in ("ETF联接A", "联接指数A", "指数A", "ETF联接", "联接A"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name or clean_code


def _weekday_cn(date_str: str) -> str:
    try:
        dt = datetime.strptime(str(date_str or "")[:10], "%Y-%m-%d")
        return WEEKDAYS_CN[dt.weekday()]
    except ValueError:
        return WEEKDAYS_CN[datetime.now().weekday()]


def _compute_market_pulse(board: List[Dict[str, Any]], date_str: str) -> Dict[str, Any]:
    eq_pes = [
        float(b["pe5y"])
        for b in board
        if b.get("asset_class") == "equity" and b.get("pe5y") is not None
    ]
    avg_pe5y = round(sum(eq_pes) / len(eq_pes), 1) if eq_pes else None
    if avg_pe5y is None:
        temp_label = "等待更新"
    elif avg_pe5y < 30.0:
        temp_label = "偏冷 · 机会较多"
    elif avg_pe5y < 50.0:
        temp_label = "微凉 · 适合低吸"
    elif avg_pe5y < 70.0:
        temp_label = "适中 · 挑便宜买"
    else:
        temp_label = "偏热 · 严防追高"

    return {
        "equity_avg_pe5y": avg_pe5y,
        "temperature_label": temp_label,
        "cheap_count": sum(1 for b in board if b.get("status_label") in ("很便宜", "偏便宜")),
        "fair_count": sum(1 for b in board if b.get("status_label") in ("中等", "合理")),
        "expensive_count": sum(1 for b in board if b.get("status_label") in ("偏贵", "偏高")),
        "weekday_cn": _weekday_cn(date_str),
    }


def _track_asset_class_map(pool: Dict[str, Any]) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for track in pool.get("tracks", []):
        ac = track.get("asset_class", "equity")
        primary = track.get("primary") or {}
        if primary.get("code"):
            mapping[str(primary["code"])] = ac
        for bk in track.get("backups", []) or []:
            if bk.get("code"):
                mapping[str(bk["code"])] = ac
    return mapping


def _is_valid_live_order(order: Dict[str, Any]) -> bool:
    """Return True if an order is an effective live order (excluding failed, cancelled, or dry-run)."""
    status_str = str(order.get("status") or "").strip()
    status_upper = status_str.upper()
    if status_upper in ("FAILED", "CANCELLED", "DRY_RUN_READY") or "DRY_RUN" in status_upper:
        return False
    if "撤单" in status_str or "失败" in status_str:
        return False
    return float(order.get("amount") or 0.0) > 0.0


def _is_confirmed_order(order: Dict[str, Any]) -> bool:
    """Return True if an order has been confirmed by the fund company."""
    status_str = str(order.get("status") or "").strip()
    return status_str.upper() == "CONFIRMED" or "确认成功" in status_str


def _compute_returns_summary(
    live_curve: List[Dict[str, Any]],
    holdings: List[Dict[str, Any]],
    total_profit: float,
    live_ret_pct: float,
) -> Dict[str, Any]:
    has_data = len(live_curve) > 0
    latest_pt = live_curve[-1] if live_curve else None
    latest_date = latest_pt["trade_date"] if latest_pt else None

    if holdings:
        eff_profit = round(float(total_profit), 2)
        eff_ret = round(float(live_ret_pct), 2)
    elif latest_pt:
        eff_profit = round(
            float(latest_pt.get("portfolio_value") or 0.0) - float(latest_pt.get("invested_cum") or 0.0), 2
        )
        eff_ret = round(float(latest_pt.get("return_pct") or 0.0), 2)
    else:
        eff_profit = 0.0
        eff_ret = 0.0

    daily_series: List[Dict[str, Any]] = []
    prev_cum_profit = 0.0
    prev_ret = 0.0
    win_days = 0
    loss_days = 0
    flat_days = 0

    for pt in live_curve:
        cum_profit = round(float(pt.get("portfolio_value") or 0.0) - float(pt.get("invested_cum") or 0.0), 2)
        ret = float(pt.get("return_pct") or 0.0)
        d_profit = round(cum_profit - prev_cum_profit, 2)
        d_ret = round(ret - prev_ret, 2)
        if d_profit > 0:
            win_days += 1
        elif d_profit < 0:
            loss_days += 1
        else:
            flat_days += 1
        daily_series.append(
            {
                "date": pt["trade_date"],
                "daily_profit": d_profit,
                "cum_profit": cum_profit,
                "return_pct": round(ret, 2),
                "daily_return_delta": d_ret,
            }
        )
        prev_cum_profit = cum_profit
        prev_ret = ret

    max_drawdown_pct = 0.0
    if len(live_curve) >= 2:
        peak = -1e18
        mdd = 0.0
        for pt in live_curve:
            nav_idx = 1.0 + float(pt.get("return_pct") or 0.0) / 100.0
            if nav_idx > peak:
                peak = nav_idx
            if peak > 0:
                dd = (nav_idx / peak - 1.0) * 100.0
                if dd < mdd:
                    mdd = dd
        max_drawdown_pct = round(mdd, 2)

    active_days = win_days + loss_days
    win_rate_pct = round(win_days / active_days * 100.0, 1) if active_days > 0 else None

    last_5d_pct = (
        round(float(live_curve[-1].get("return_pct") or 0.0) - float(live_curve[-5].get("return_pct") or 0.0), 2)
        if len(live_curve) >= 5
        else None
    )
    last_20d_pct = (
        round(float(live_curve[-1].get("return_pct") or 0.0) - float(live_curve[-20].get("return_pct") or 0.0), 2)
        if len(live_curve) >= 20
        else None
    )
    ytd_pct = None
    if latest_date:
        cur_year = str(latest_date)[:4]
        ytd_pts = [pt for pt in live_curve if str(pt.get("trade_date") or "")[:4] == cur_year]
        if ytd_pts:
            ytd_pct = round(
                float(ytd_pts[-1].get("return_pct") or 0.0) - float(ytd_pts[0].get("return_pct") or 0.0), 2
            )

    fund_contributions = [
        {
            "code": str(h.get("code") or ""),
            "short_name": h.get("short_name") or _short_fund_name(str(h.get("code") or ""), str(h.get("name") or "")),
            "profit": round(float(h.get("profit") or 0.0), 2),
            "profit_pct": round(float(h.get("profit_pct") or 0.0), 2),
            "market_value": round(float(h.get("market_value") or 0.0), 2),
        }
        for h in sorted(holdings, key=lambda x: float(x.get("profit") or 0.0), reverse=True)
    ]

    return {
        "has_data": has_data,
        "live_days": len(live_curve),
        "latest_date": latest_date,
        "total_profit": eff_profit,
        "total_return_pct": eff_ret,
        "daily_profit": daily_series[-1]["daily_profit"] if daily_series else None,
        "daily_return_delta": daily_series[-1]["daily_return_delta"] if daily_series else None,
        "alpha_vs_hs300_pct": (
            round(float(latest_pt.get("return_pct") or 0.0) - float(latest_pt.get("bench_hs300_return_pct") or 0.0), 2)
            if latest_pt
            else None
        ),
        "alpha_vs_eq_pct": (
            round(float(latest_pt.get("return_pct") or 0.0) - float(latest_pt.get("bench_eq_return_pct") or 0.0), 2)
            if latest_pt
            else None
        ),
        "max_drawdown_pct": max_drawdown_pct,
        "win_days": win_days,
        "loss_days": loss_days,
        "flat_days": flat_days,
        "win_rate_pct": win_rate_pct,
        "periods": {
            "last_5d_pct": last_5d_pct,
            "last_20d_pct": last_20d_pct,
            "ytd_pct": ytd_pct,
            "since_inception_pct": eff_ret if has_data else None,
        },
        "daily_calendar": daily_series[-14:],
        "fund_contributions": fund_contributions,
    }


def build_and_write_outputs(
    store: Store,
    pool: Dict[str, Any],
    strategy_cfg: Dict[str, Any],
    backtest_data: Dict[str, Any],
    latest_decision: Optional[Dict[str, Any]] = None,
    live_holdings: Optional[List[Dict[str, Any]]] = None,
    mode: str = "dry-run",
) -> Dict[str, Path]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    reports_dir = DATA_DIR / "daily_reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    decisions = store.list_decisions(limit=200)
    if not latest_decision and decisions:
        latest_decision = decisions[0]

    orders = store.list_orders(limit=10000)
    live_curve = store.load_live_curve()
    funds = primary_funds(pool)
    asset_map = _track_asset_class_map(pool)

    # Compute live KPIs cleanly (never expose account IDs, bank cards, or total wallet cash)
    raw_holdings = live_holdings if live_holdings is not None else []
    holdings: List[Dict[str, Any]] = []
    for h in raw_holdings:
        item = dict(h)
        if float(item.get("market_value") or 0.0) <= 0 and float(item.get("shares") or 0.0) <= 0:
            continue
        code = str(item.get("code") or "")
        item["short_name"] = _short_fund_name(code, str(item.get("name") or ""))
        item["asset_class"] = asset_map.get(code, "equity")
        holdings.append(item)

    total_mv = round(sum(float(h.get("market_value") or 0.0) for h in holdings), 2)
    total_profit = round(sum(float(h.get("profit") or 0.0) for h in holdings), 2)

    today_str = datetime.now().strftime("%Y-%m-%d")
    valid_live_orders = [o for o in orders if _is_valid_live_order(o)]
    in_transit_orders: List[Dict[str, Any]] = []
    if mode == "live":
        for o in valid_live_orders:
            if str(o.get("side") or "").upper() == "BUY" and not _is_confirmed_order(o):
                in_transit_orders.append(
                    {
                        "trade_date": o.get("trade_date", ""),
                        "fund_code": o["fund_code"],
                        "fund_name": o["fund_name"],
                        "short_name": _short_fund_name(o["fund_code"], o["fund_name"]),
                        "asset_class": asset_map.get(str(o["fund_code"]), "equity"),
                        "amount": round(float(o.get("amount") or 0.0), 2),
                        "status": str(o.get("status") or "") or "已受理",
                    }
                )
    in_transit_amount = round(sum(o["amount"] for o in in_transit_orders), 2)

    # Prefer net invested amounts from effective live orders to avoid share-rounding drift (e.g. 500.01 vs 500.00).
    if valid_live_orders:
        confirmed_buy = sum(
            float(o.get("amount") or 0.0)
            for o in valid_live_orders
            if str(o.get("side") or "").upper() == "BUY" and _is_confirmed_order(o)
        )
        confirmed_sell = sum(
            float(o.get("amount") or 0.0)
            for o in valid_live_orders
            if str(o.get("side") or "").upper() == "SELL" and _is_confirmed_order(o)
        )
        total_buy = sum(
            float(o.get("amount") or 0.0)
            for o in valid_live_orders
            if str(o.get("side") or "").upper() == "BUY"
        )
        total_sell = sum(
            float(o.get("amount") or 0.0)
            for o in valid_live_orders
            if str(o.get("side") or "").upper() == "SELL"
        )
        confirmed_invested = round(max(0.0, confirmed_buy - confirmed_sell), 2)
        total_invested = round(max(0.0, total_buy - total_sell), 2)
    else:
        confirmed_invested = round(max(0.0, total_mv - total_profit), 2)
        total_invested = round(confirmed_invested + in_transit_amount, 2)

    live_ret_pct = round((total_profit / confirmed_invested * 100.0), 2) if confirmed_invested > 0 else 0.0
    total_assets = round(total_mv + in_transit_amount, 2)

    # Compute asset-class allocation combining confirmed holdings and today's in-transit orders
    alloc_buckets = {"equity": 0.0, "gold": 0.0, "bond": 0.0}
    for h in holdings:
        ac = h.get("asset_class", "equity")
        alloc_buckets[ac if ac in alloc_buckets else "equity"] += float(h.get("market_value") or 0.0)
    for o in in_transit_orders:
        ac = o.get("asset_class", "equity")
        alloc_buckets[ac if ac in alloc_buckets else "equity"] += float(o.get("amount") or 0.0)

    equity_amount = round(alloc_buckets["equity"], 2)
    gold_amount = round(alloc_buckets["gold"], 2)
    bond_amount = round(alloc_buckets["bond"], 2)
    defensive_amount = round(gold_amount + bond_amount, 2)
    alloc_total = equity_amount + defensive_amount
    allocation = {
        "equity_amount": equity_amount,
        "gold_amount": gold_amount,
        "bond_amount": bond_amount,
        "defensive_amount": defensive_amount,
        "equity_pct": round(equity_amount / alloc_total * 100.0, 1) if alloc_total > 0 else 0.0,
        "defensive_pct": round(defensive_amount / alloc_total * 100.0, 1) if alloc_total > 0 else 0.0,
        "defensive_target_pct": round(float(strategy_cfg.get("defensive_target_weight", 0.30)) * 100.0, 1),
        "in_transit_orders": in_transit_orders,
    }

    live_decisions = [d for d in decisions if (d.get("_meta") or {}).get("mode") == "live"]
    live_order_count = len(valid_live_orders)
    skip_days_count = sum(1 for d in live_decisions if int(d.get("daily_buy_count") or 0) == 0)
    live_days = max(len(live_curve), len({d.get("trade_date") for d in live_decisions if d.get("trade_date")}))

    today_pending_amt = float((latest_decision or {}).get("total_buy_amount") or 0.0)
    bt_summary = backtest_data.get("summary") or {}
    bt_series = backtest_data.get("series") or []

    board = (latest_decision or {}).get("board") or []
    market_pulse = _compute_market_pulse(board, (latest_decision or {}).get("trade_date") or today_str)
    returns_summary = _compute_returns_summary(live_curve, holdings, total_profit, live_ret_pct)

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "mode": mode,
        "rules_summary": strategy_cfg.get("plain_summary", ""),
        "unit_amount": strategy_cfg.get("unit_amount", 100.0),
        "max_daily_funds": strategy_cfg.get("max_daily_funds", 3),
        "market_pulse": market_pulse,
        "allocation": allocation,
        "returns_summary": returns_summary,
        "kpis": {
            "has_live_curve": len(live_curve) > 0,
            "live_days": live_days,
            "confirmed_invested": confirmed_invested,
            "total_invested": total_invested,
            "total_market_value": total_mv,
            "in_transit_amount": in_transit_amount,
            "total_assets": total_assets,
            "total_profit": total_profit,
            "total_return_pct": live_ret_pct,
            "live_order_count": live_order_count,
            "skip_days_count": skip_days_count,
            "today_action_amount": today_pending_amt,
            "today_buy_count": (latest_decision or {}).get("daily_buy_count", 0),
        },
        "latest_decision": latest_decision,
        "live_curve": live_curve,
        "backtest": {
            "summary": bt_summary,
            "series": bt_series,
        },
        "holdings": holdings,
        "recent_orders": [
            {
                "trade_date": o["trade_date"],
                "fund_code": o["fund_code"],
                "fund_name": o["fund_name"],
                "short_name": _short_fund_name(o["fund_code"], o["fund_name"]),
                "side": o["side"],
                "amount": o["amount"],
                "status": o["status"],
            }
            for o in orders[:30]
        ],
        "recent_decisions": [
            {
                "trade_date": d["trade_date"],
                "mode": (d.get("_meta") or {}).get("mode", "dry-run"),
                "headline": d["headline"],
                "daily_buy_count": d["daily_buy_count"],
                "total_buy_amount": d["total_buy_amount"],
                "buys": [
                    {
                        "code": b.get("code"),
                        "track_name": b.get("track_name"),
                        "short_name": _short_fund_name(b.get("code", ""), b.get("name", "")),
                        "amount": b.get("amount"),
                    }
                    for b in (d.get("buys") or [])
                ],
            }
            for d in decisions[:30]
        ],
        "pool_overview": [
            {
                "track_name": f["track_name"],
                "code": f["code"],
                "name": f["name"],
                "short_name": _short_fund_name(f["code"], f["name"]),
                "company": f.get("company", ""),
                "asset_class": f["asset_class"],
                "min_buy": f["min_buy"],
                "risk_level": f["risk_level"],
            }
            for f in funds
        ],
    }

    dash_path = DATA_DIR / "dashboard.json"
    dash_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    out_paths = {"dashboard": dash_path}
    if latest_decision and latest_decision.get("trade_date"):
        d_str = latest_decision["trade_date"]
        rep_path = reports_dir / f"{d_str}.json"
        rep_payload = {
            "trade_date": d_str,
            "mode": mode,
            "headline": latest_decision["headline"],
            "buys": latest_decision["buys"],
            "rebalance_buys": latest_decision["rebalance_buys"],
            "sells": latest_decision["sells"],
            "board": latest_decision["board"],
            "kpis": payload["kpis"],
            "backtest_summary": bt_summary,
        }
        rep_path.write_text(json.dumps(rep_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        out_paths["daily_report"] = rep_path

    return out_paths
