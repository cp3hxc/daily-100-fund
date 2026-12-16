"""Stateless, plain-language investment decision engine (0-3 funds x 100 RMB/day)."""

from typing import Any, Dict, List, Optional


def compute_fund_metrics(
    nav_series: Dict[str, float],
    pe5y_series: Dict[str, float],
    ordered_dates: List[str],
    target_date: str,
    ma_window: int = 60,
    intraday_pct: Optional[float] = None,
    use_pe5y: bool = True,
    pe5y_max_jump: float = 30.0,
    pe5y_jump_alert: float = 15.0,
) -> Optional[Dict[str, Any]]:
    """Compute valuation percentile and 60-day MA bias for one fund on target_date."""
    if target_date not in nav_series:
        return None
    try:
        idx = ordered_dates.index(target_date)
    except ValueError:
        return None
    if idx + 1 < ma_window:
        return None

    window_dates = ordered_dates[idx - ma_window + 1 : idx + 1]
    prices = [nav_series[d] for d in window_dates if d in nav_series]
    if len(prices) < ma_window:
        return None

    last_nav = prices[-1]
    est_nav = last_nav * (1.0 + intraday_pct / 100.0) if intraday_pct is not None else last_nav
    ma60 = sum(prices) / float(len(prices))
    bias60_pct = (est_nav / ma60 - 1.0) * 100.0

    # Find latest available PE5Y on or before target_date (within 3 trading days)
    pe5y = None
    pe5y_date_idx = None
    if use_pe5y:
        for back in range(0, 4):
            if idx - back >= 0:
                d_check = ordered_dates[idx - back]
                if d_check in pe5y_series:
                    pe5y = pe5y_series[d_check]
                    pe5y_date_idx = idx - back
                    break

    prev_pe5y = None
    pe5y_delta = None
    pe5y_anomaly = False
    pe5y_jump_alert_triggered = False
    if use_pe5y and pe5y is not None and pe5y_date_idx is not None:
        raw_pe5y = pe5y
        for j in range(pe5y_date_idx - 1, max(-1, pe5y_date_idx - 10), -1):
            d_prev = ordered_dates[j]
            if d_prev in pe5y_series:
                prev_pe5y = pe5y_series[d_prev]
                break
        if prev_pe5y is not None:
            pe5y_delta = round(raw_pe5y - prev_pe5y, 2)
            if abs(pe5y_delta) > pe5y_jump_alert:
                pe5y_jump_alert_triggered = True
            if abs(pe5y_delta) > pe5y_max_jump:
                pe5y_anomaly = True
                if raw_pe5y < prev_pe5y - pe5y_max_jump:
                    # Suppress suspicious sudden cliff-drop glitch so strategy falls back to 60-day MA bias
                    pe5y = None

    return {
        "last_nav": round(last_nav, 4),
        "est_nav": round(est_nav, 4),
        "ma60": round(ma60, 4),
        "bias60_pct": round(bias60_pct, 2),
        "pe5y": round(pe5y, 2) if pe5y is not None else None,
        "pe5y_prev": round(prev_pe5y, 2) if prev_pe5y is not None else None,
        "pe5y_delta": pe5y_delta,
        "pe5y_jump_alert": pe5y_jump_alert_triggered,
        "pe5y_anomaly": pe5y_anomaly,
        "intraday_pct": round(intraday_pct, 2) if intraday_pct is not None else None,
    }


def _valuation_label(
    asset_class: str,
    pe5y: Optional[float],
    bias60: float,
    cfg: Dict[str, Any],
    use_pe5y: bool = True,
) -> str:
    if asset_class == "equity":
        if use_pe5y and pe5y is not None:
            if pe5y < cfg["equity_pe_strong_threshold"]:
                return "很便宜"
            if pe5y < cfg["equity_pe_buy_threshold"]:
                return "偏便宜"
            if pe5y >= cfg["rebalance_pe_threshold"]:
                return "偏贵"
            return "中等"
        strong_b = float(cfg.get("equity_bias60_strong_threshold", -6.0))
        buy_b = float(cfg.get("equity_bias60_buy_threshold", -3.0))
        reb_b = float(cfg.get("equity_bias60_rebalance_threshold", 10.0))
        if bias60 < strong_b:
            return "很便宜"
        if bias60 < buy_b:
            return "偏便宜"
        if bias60 >= reb_b:
            return "偏贵"
        return "中等"
    max_b = cfg["max_bias60_pct"].get(asset_class, 3.0)
    if bias60 <= 0:
        return "偏便宜"
    if bias60 <= max_b:
        return "合理"
    return "偏高"


def evaluate_day(
    trade_date: str,
    funds: List[Dict[str, Any]],
    metrics_by_code: Dict[str, Dict[str, Any]],
    holdings_value: Dict[str, float],
    last_rebal_gap_days: Dict[str, int],
    pending_rebal_cash: float,
    cfg: Dict[str, Any],
    eligible_sell_value: Optional[Dict[str, float]] = None,
    expected_sell_fee_rates: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Pure strategy evaluation for one trading day.

    Rules (plain language):
    1. Cheap broad-index equities (PE5Y < 50% and bias60 <= +5%, single equity weight < 25%):
       Buy the cheapest 1 (100 RMB); if 2nd cheapest also has PE5Y < 35%, buy 2nd (100 RMB).
    2. Defensive gold/bond (bias60 <= threshold):
       If gold + bond < 30% of portfolio (or no equity bought today), buy the calmer 1 (100 RMB).
       If all assets are expensive/overheated, buy 0 (观望).
    3. Rebalance (take-profit = rotate):
       If an equity holding has PE5Y >= 75% (with bias60 > 0) or weight >= 25% (with bias60 > 2%),
       holding >= 1000 RMB, and cooldown >= 15 trading days: sell 20%.
       Settled rebalance cash >= 100 RMB rotates in 100-RMB units into today's cheapest target(s).
    """
    unit = float(cfg["unit_amount"])
    max_funds = int(cfg["max_daily_funds"])
    total_val = sum(holdings_value.get(f["thscode"], 0.0) for f in funds)
    weights = {
        f["thscode"]: (holdings_value.get(f["thscode"], 0.0) / total_val if total_val > 0 else 0.0)
        for f in funds
    }
    def_weight = sum(weights.get(f["thscode"], 0.0) for f in funds if f["asset_class"] in ("gold", "bond"))

    # 1. Check Rebalance Sells (FIFO >= 7-day penalty-free guard when eligible_sell_value provided)
    reb_bias_th = float(cfg.get("equity_bias60_rebalance_threshold", 10.0))
    min_hold_days = int(cfg.get("rebalance_min_hold_days", 7))
    min_sell_amt = float(cfg.get("rebalance_min_sell_amount", 100.0))
    sells = []
    blocked_sells = []
    for f in funds:
        if f["asset_class"] != "equity":
            continue
        code = f["thscode"]
        m = metrics_by_code.get(code)
        val = holdings_value.get(code, 0.0)
        if not m or val < float(cfg["rebalance_min_holding_val"]):
            continue
        gap = last_rebal_gap_days.get(code, 999)
        if gap < int(cfg["rebalance_cooldown_days"]):
            continue
        use_pe = bool(f.get("has_pe5y", True))
        over_pe = use_pe and m["pe5y"] is not None and m["pe5y"] >= float(cfg["rebalance_pe_threshold"]) and m["bias60_pct"] > 0
        over_bias = (not use_pe) and m["bias60_pct"] >= reb_bias_th
        over_wt = (
            total_val >= float(cfg["weight_cap_min_total_val"])
            and weights[code] >= float(cfg["rebalance_weight_threshold"])
            and m["bias60_pct"] > 2.0
        )
        if over_pe or over_bias or over_wt:
            raw_sell_amt = round(val * float(cfg["rebalance_trim_ratio"]), 2)
            fee_guard_applied = False
            sell_amt = raw_sell_amt
            if eligible_sell_value is not None and code in eligible_sell_value:
                avail_elig = round(max(0.0, float(eligible_sell_value[code])), 2)
                if avail_elig < raw_sell_amt:
                    fee_guard_applied = True
                sell_amt = min(raw_sell_amt, avail_elig)
                if sell_amt < max(1.0, min_sell_amt):
                    blocked_sells.append(
                        {
                            "thscode": code,
                            "code": f["code"],
                            "name": f["name"],
                            "track_name": f["track_name"],
                            "target_amount": raw_sell_amt,
                            "eligible_value": avail_elig,
                            "reason": f"触发减仓但满{min_hold_days}天免惩罚费可用仅{avail_elig:.2f}元（不足{min_sell_amt:.0f}元起卖），暂缓减仓规避1.5%惩罚费",
                        }
                    )
                    continue

            fee_rate = float((expected_sell_fee_rates or {}).get(code, 0.0))
            est_fee = round(sell_amt * fee_rate, 2)
            est_net = round(max(0.0, sell_amt - est_fee), 2)
            if over_pe:
                reason = (
                    f"近5年PE分位升至{m['pe5y']:.1f}%（高于{cfg['rebalance_pe_threshold']:.0f}%），"
                    f"先卖出{int(cfg['rebalance_trim_ratio']*100)}%锁定利润，保留80%底仓"
                )
            elif over_bias:
                reason = (
                    f"60日均线偏离升至{m['bias60_pct']:+.1f}%（高于+{reb_bias_th:.0f}%偏贵线），"
                    f"先卖出{int(cfg['rebalance_trim_ratio']*100)}%锁定利润，保留80%底仓"
                )
            else:
                reason = (
                    f"单只占总仓位已达{weights[code]*100:.1f}%（超{cfg['rebalance_weight_threshold']*100:.0f}%上限），"
                    f"减仓{int(cfg['rebalance_trim_ratio']*100)}%防单只过重"
                )
            if eligible_sell_value is not None and code in eligible_sell_value:
                fee_note = f"仅卖满{min_hold_days}天份额规避1.5%惩罚费"
                if fee_rate > 0:
                    fee_note += f"（预估赎回费率{fee_rate*100:.2f}%，约{est_fee:.2f}元）"
                else:
                    fee_note += "（预估0赎回费）"
                reason = f"{reason}；{fee_note}"
            sells.append(
                {
                    "thscode": code,
                    "code": f["code"],
                    "name": f["name"],
                    "track_name": f["track_name"],
                    "sell_amount": sell_amt,
                    "sell_ratio": float(cfg["rebalance_trim_ratio"]),
                    "est_fee_rate": round(fee_rate, 4),
                    "est_fee": est_fee,
                    "est_net_amount": est_net,
                    "fee_guard_applied": fee_guard_applied,
                    "reason": reason,
                }
            )

    # 2. Rank Equity Candidates (with intraday anti-chasing guard & dip preference)
    buy_bias_th = float(cfg.get("equity_bias60_buy_threshold", -3.0))
    strong_bias_th = float(cfg.get("equity_bias60_strong_threshold", -6.0))
    max_eq_bias = float(cfg["max_bias60_pct"]["equity"])
    max_intraday = float(cfg.get("max_intraday_buy_pct", 2.0))
    dip_bonus_th = float(cfg.get("intraday_dip_bonus_pct", -1.5))
    eq_cands = []
    intraday_blocked = []
    intraday_blocked_codes = set()
    for f in funds:
        if f["asset_class"] != "equity":
            continue
        code = f["thscode"]
        m = metrics_by_code.get(code)
        if not m:
            continue
        if total_val >= float(cfg["weight_cap_min_total_val"]) and weights[code] >= float(cfg["single_equity_weight_cap"]):
            continue
        use_pe = bool(f.get("has_pe5y", True))
        val_ok = False
        base_score = 0.0
        if use_pe:
            if m["pe5y"] is None:
                continue
            if m["pe5y"] < float(cfg["equity_pe_buy_threshold"]) and m["bias60_pct"] <= max_eq_bias:
                val_ok = True
                base_score = float(m["pe5y"])
        else:
            if m["bias60_pct"] < buy_bias_th and m["bias60_pct"] <= max_eq_bias:
                val_ok = True
                base_score = round(
                    max(
                        0.0,
                        50.0 + (m["bias60_pct"] - buy_bias_th) * (15.0 / max(0.5, buy_bias_th - strong_bias_th)),
                    ),
                    4,
                )
        if not val_ok:
            continue

        intraday = m.get("intraday_pct")
        if intraday is not None and float(intraday) > max_intraday:
            intraday_blocked_codes.add(code)
            intraday_blocked.append(
                {
                    "thscode": code,
                    "code": f["code"],
                    "track_name": f["track_name"],
                    "intraday_pct": round(float(intraday), 2),
                    "threshold": max_intraday,
                    "reason": f"{f['track_name']}盘中急拉{float(intraday):+.2f}%（超+{max_intraday:.1f}%防追高红线），今日跳过不追",
                }
            )
            continue

        dip_bonus = 5.0 if (intraday is not None and float(intraday) <= dip_bonus_th) else 0.0
        rank_score = round(base_score - dip_bonus, 4)
        eq_cands.append((rank_score, base_score, m["bias60_pct"], f, m, use_pe))
    eq_cands.sort(key=lambda x: (x[0], x[2]))

    # 3. Rank Defensive Candidates (Gold / Bond)
    def_cands = []
    for f in funds:
        if f["asset_class"] not in ("gold", "bond"):
            continue
        code = f["thscode"]
        m = metrics_by_code.get(code)
        if not m:
            continue
        max_b = float(cfg["max_bias60_pct"][f["asset_class"]])
        if m["bias60_pct"] <= max_b:
            def_cands.append((m["bias60_pct"], f, m))
    def_cands.sort(key=lambda x: x[0])

    # 4. Pick 0~3 funds x 100 RMB
    buys = []
    picked_codes = set()
    if eq_cands:
        _, _, _, f1, m1, use_pe1 = eq_cands[0]
        r1 = (
            f"全池估值最便宜（近5年PE分位{m1['pe5y']:.1f}%，低于50%低估线），且60日均线偏离{m1['bias60_pct']:+.2f}%未追高"
            if use_pe1
            else f"全池估值最便宜（60日均线偏离{m1['bias60_pct']:+.2f}%，低于{buy_bias_th:+.0f}%低估线）"
        )
        buys.append(
            {
                "thscode": f1["thscode"],
                "code": f1["code"],
                "name": f1["name"],
                "track_name": f1["track_name"],
                "asset_class": f1["asset_class"],
                "amount": unit,
                "source": "daily_budget",
                "reason": r1,
            }
        )
        picked_codes.add(f1["thscode"])

        if len(eq_cands) >= 2 and eq_cands[1][1] < float(cfg["equity_pe_strong_threshold"]):
            _, _, _, f2, m2, use_pe2 = eq_cands[1]
            r2 = (
                f"第二低估且处于深度便宜区（近5年PE分位{m2['pe5y']:.1f}%，低于35%线），60日偏离{m2['bias60_pct']:+.2f}%，顺势加买1份"
                if use_pe2
                else f"第二低估且处于深度便宜区（60日均线偏离{m2['bias60_pct']:+.2f}%，低于{strong_bias_th:+.0f}%深度线），顺势加买1份"
            )
            buys.append(
                {
                    "thscode": f2["thscode"],
                    "code": f2["code"],
                    "name": f2["name"],
                    "track_name": f2["track_name"],
                    "asset_class": f2["asset_class"],
                    "amount": unit,
                    "source": "daily_budget",
                    "reason": r2,
                }
            )
            picked_codes.add(f2["thscode"])

    need_def = def_weight < float(cfg["defensive_target_weight"]) or len(buys) == 0
    if def_cands and need_def and len(buys) < max_funds:
        _, fd, md = def_cands[0]
        if fd["thscode"] not in picked_codes:
            why_prefix = (
                f"黄金+国债合计占比{def_weight*100:.1f}%（低于30%打底线）"
                if len(buys) > 0
                else "今天宽基都不在便宜区间，改用防守资产打底"
            )
            buys.append(
                {
                    "thscode": fd["thscode"],
                    "code": fd["code"],
                    "name": fd["name"],
                    "track_name": fd["track_name"],
                    "asset_class": fd["asset_class"],
                    "amount": unit,
                    "source": "daily_budget",
                    "reason": f"{why_prefix}，{fd['track_name']}60日偏离仅{md['bias60_pct']:+.2f}%处于平稳位置",
                }
            )
            picked_codes.add(fd["thscode"])

    # 5. Allocate settled rebalance cash (in 100-RMB units) if any
    rebalance_buys = []
    rebal_units = int(pending_rebal_cash // unit)
    if rebal_units > 0:
        targets = [f for f in ([x[3] for x in eq_cands] + [x[1] for x in def_cands])]
        if not targets:
            targets = [f for f in funds if f["asset_class"] == "bond"] or funds[:1]
        alloc_map: Dict[str, Dict[str, Any]] = {}
        for k in range(rebal_units):
            tf = targets[k % len(targets)]
            c = tf["thscode"]
            if c not in alloc_map:
                alloc_map[c] = {
                    "thscode": c,
                    "code": tf["code"],
                    "name": tf["name"],
                    "track_name": tf["track_name"],
                    "asset_class": tf["asset_class"],
                    "amount": 0.0,
                    "source": "rebalance_rotation",
                    "reason": "使用此前高估减仓回笼的资金，按100元整数倍轮动换入当前更便宜标的",
                }
            alloc_map[c]["amount"] += unit
        rebalance_buys = list(alloc_map.values())

    # 6. Full 8-fund status table & valuation jump alerts for explainability
    board = []
    valuation_alerts = []
    for f in funds:
        c = f["thscode"]
        m = metrics_by_code.get(c) or {}
        use_pe = bool(f.get("has_pe5y", True))
        pe = m.get("pe5y") if use_pe else None
        bias = m.get("bias60_pct", 0.0)
        label = _valuation_label(f["asset_class"], pe, bias, cfg, use_pe5y=use_pe)
        if c in picked_codes:
            today_action = "买入 100 元"
        elif any(s["thscode"] == c for s in sells):
            today_action = "高估减仓 20%"
        elif c in intraday_blocked_codes:
            today_action = "盘中急拉跳过"
        else:
            today_action = "观望"

        pe_delta = m.get("pe5y_delta")
        jump_alert = bool(m.get("pe5y_jump_alert", False))
        pe_anomaly = bool(m.get("pe5y_anomaly", False))
        if jump_alert or pe_anomaly:
            severity = "CRITICAL" if (pe_anomaly or (pe_delta is not None and abs(float(pe_delta)) > 30.0)) else "WARNING"
            delta_str = f"{float(pe_delta):+.1f}pct" if pe_delta is not None else "大幅突变"
            prev_str = f"{m.get('pe5y_prev')}%" if m.get("pe5y_prev") is not None else "N/A"
            cur_str = f"{pe}%" if pe is not None else "已熔断回退均线"
            valuation_alerts.append(
                {
                    "thscode": c,
                    "code": f["code"],
                    "track_name": f["track_name"],
                    "pe5y_prev": m.get("pe5y_prev"),
                    "pe5y": pe,
                    "pe5y_delta": pe_delta,
                    "severity": severity,
                    "reason": f"{f['track_name']}近5年PE分位单日跳变{delta_str}（{prev_str} → {cur_str}），请核查是否指数调仓或数据源异常",
                }
            )

        board.append(
            {
                "code": f["code"],
                "thscode": c,
                "name": f["name"],
                "track_name": f["track_name"],
                "asset_class": f["asset_class"],
                "valuation_mode": "pe5y" if (f["asset_class"] == "equity" and use_pe) else "bias60",
                "pe5y": pe,
                "pe5y_delta": pe_delta,
                "pe5y_jump_alert": jump_alert,
                "bias60_pct": bias,
                "intraday_pct": m.get("intraday_pct"),
                "intraday_blocked": c in intraday_blocked_codes,
                "status_label": label,
                "current_weight_pct": round(weights.get(c, 0.0) * 100.0, 1),
                "today_action": today_action,
            }
        )

    daily_new_cash = round(sum(b["amount"] for b in buys), 2)
    rebal_cash_used = round(sum(b["amount"] for b in rebalance_buys), 2)

    if len(buys) == 0 and not sells and not rebalance_buys:
        headline = "今日市场整体偏贵或处于短期高位，决定 0 元观望，管住手不乱买"
    elif buys:
        names = "、".join(f"{b['track_name']}({b['code']})" for b in buys)
        headline = f"今日买入 {len(buys)} 只共 {int(daily_new_cash)} 元（每只100元）：{names}"
    else:
        headline = "今日未动用新增预算，仅执行高切低换仓"

    return {
        "trade_date": trade_date,
        "headline": headline,
        "daily_buy_count": len(buys),
        "daily_new_cash": daily_new_cash,
        "rebalance_cash_used": rebal_cash_used,
        "total_buy_amount": daily_new_cash + rebal_cash_used,
        "buys": buys,
        "rebalance_buys": rebalance_buys,
        "sells": sells,
        "blocked_sells": blocked_sells,
        "intraday_blocked": intraday_blocked,
        "valuation_alerts": valuation_alerts,
        "board": board,
        "portfolio_context": {
            "total_value_before": round(total_val, 2),
            "defensive_weight_pct": round(def_weight * 100.0, 1),
        },
    }
