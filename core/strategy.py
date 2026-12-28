"""Stateless, plain-language V3.0 ultra-simple investment decision engine.

V3.0 design principles (approved 2026-12-28):
1. Flat 100 RMB per fund, max 3 funds / 300 RMB per day (zero 1.5x/2.0x multipliers, zero spacing cooldown).
2. Asset-native deep-value buy rules across 6 core tracks + 1 zero-fee short-bond piggybank:
   - hs300: PE5Y < 35% & Bias60 <= +2% (cap: 700 RMB startup / 28% mature)
   - dividend: DY - 10Y CGB >= 2.0% (when available) & Bias60 <= -1.5% (cap: 700 RMB / 28%)
   - sp500: Bias60 <= -1.0%, pure Tier 1+2 core QDII only, never buys high-fee Tier 3 (cap: 700 RMB / 28%)
   - cyb: PE5Y < 30% & Bias60 <= -3.0% (cap: 500 RMB / 20%)
   - gold: Bias60 <= 0.0% (cap: 400 RMB / 15%)
   - bond: companion 100 RMB on deep-value days if budget remains & bond < 18% & Bias60 <= +1.5% (cap: 800 RMB / 40%)
   - short_bond: auto-save 100 RMB on zero-deep-value days (cap: 30% mature); 0-fee auto-reload on deep-value days.
3. Hard caps ONLY pause new buys — NEVER force-sell for exceeding weight cap!
4. Only TWO sell triggers (both strictly respecting >= 7 calendar-day FIFO fee guard):
   - Overheat take-profit: single holding >= 1,000 RMB & asset overheat redline -> sell 20% (20-trading-day cooldown).
   - Short-bond piggybank reload: deep-value day & short_bond >= 400 RMB -> 0-fee redeem 30% (200~500 RMB, 10d cooldown).
5. Legacy hold-only tracks (e.g. removed kc50/zz500) are NEVER bought and NEVER force-sold at low prices;
   they only trim 20% if they reach genuine overheat redlines.
"""

import math
from typing import Any, Dict, List, Optional, Tuple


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
    dividend_spread_pct: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Compute valuation percentile, 60-day MA bias, and optional dividend spread for one fund on target_date."""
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
        "dividend_spread_pct": round(float(dividend_spread_pct), 2) if dividend_spread_pct is not None else None,
    }


def _track_rule(tid: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    rules = cfg.get("track_rules") or {}
    return dict(rules.get(tid) or {})


def _is_overheat(tid: str, m: Dict[str, Any], cfg: Dict[str, Any], use_pe5y: bool = True) -> Tuple[bool, str]:
    """Check asset-native overheat redline for take-profit (never triggered by weight cap alone)."""
    rule = _track_rule(tid, cfg)
    bias = float(m.get("bias60_pct") or 0.0)
    pe = m.get("pe5y")
    pe_anom = bool(m.get("pe5y_anomaly", False))

    sell_b = rule.get("sell_bias60_ge")
    sell_pe = rule.get("sell_pe5y_ge")
    sell_pe_min_b = float(rule.get("sell_pe5y_min_bias60", 2.0))

    if use_pe5y and sell_pe is not None and not pe_anom and pe is not None:
        if float(pe) >= float(sell_pe) and bias >= sell_pe_min_b:
            return (
                True,
                f"近5年PE分位升至{float(pe):.1f}%（≥{float(sell_pe):.0f}%过热线）且60日偏离{bias:+.1f}%",
            )
    if sell_b is not None and bias >= float(sell_b):
        return (
            True,
            f"60日均线偏离升至{bias:+.1f}%（≥+{float(sell_b):.0f}%过热红线）",
        )
    return False, ""


def _eval_deep_value(
    tid: str,
    m: Dict[str, Any],
    cfg: Dict[str, Any],
    use_pe5y: bool = True,
) -> Tuple[bool, float, str]:
    """Return (is_deep_undervalued, rank_score_lower_is_cheaper, plain_reason)."""
    rule = _track_rule(tid, cfg)
    mode = str(rule.get("valuation_mode") or ("pe5y" if use_pe5y else "bias60"))
    bias = float(m.get("bias60_pct") or 0.0)
    pe = m.get("pe5y")
    pe_anom = bool(m.get("pe5y_anomaly", False))

    if mode == "pe5y":
        if pe_anom:
            return False, 999.0, ""
        buy_pe = float(rule.get("buy_pe5y_lt", 35.0))
        buy_b = float(rule.get("buy_bias60_le", 2.0))
        if use_pe5y and pe is not None:
            if float(pe) < buy_pe and bias <= buy_b:
                score = float(pe) / max(1.0, buy_pe) + bias / 10.0
                return (
                    True,
                    round(score, 4),
                    f"近5年PE分位{float(pe):.1f}%（<{buy_pe:.0f}%）且60日均线偏离{bias:+.2f}%（≤{buy_b:+.0f}%），处于极度低估区",
                )
            return False, 999.0, ""
        # Zero-key OSS fallback when PE5Y series is unavailable (and not tripped by anomaly breaker)
        fb_b = float(rule.get("buy_fallback_bias60_le", -3.0))
        if bias <= fb_b:
            score = bias / max(1.0, abs(fb_b))
            return (
                True,
                round(score, 4),
                f"60日均线偏离{bias:+.2f}%（≤{fb_b:+.0f}%深度低估线，免Key均线口径）",
            )
        return False, 999.0, ""

    if mode == "dividend_spread_bias60":
        buy_b = float(rule.get("buy_bias60_le", -1.5))
        min_sp = float(rule.get("min_dividend_spread_pct", 2.0))
        sp = m.get("dividend_spread_pct")
        if sp is not None and float(sp) < min_sp:
            return False, 999.0, ""
        if bias <= buy_b:
            score = bias / max(0.5, abs(buy_b))
            sp_txt = f"股息率与10Y国债利差+{float(sp):.2f}%（≥+{min_sp:.1f}%）且" if sp is not None else ""
            return (
                True,
                round(score, 4),
                f"{sp_txt}60日均线偏离{bias:+.2f}%（≤{buy_b:+.1f}%），处于高股息回撤低估区",
            )
        return False, 999.0, ""

    if mode == "bias60":
        buy_b = float(rule.get("buy_bias60_le", -1.0))
        if bias <= buy_b:
            if tid == "gold":
                score = (bias - 0.5) / 2.5
                reason = f"黄金回踩60日均线（偏离{bias:+.2f}% ≤ {buy_b:+.0f}%），低位定投100元"
            else:
                score = bias / 1.5
                reason = f"60日均线偏离{bias:+.2f}%（≤{buy_b:+.1f}%），处于回撤低估区"
            return True, round(score, 4), reason
        return False, 999.0, ""

    return False, 999.0, ""


def _is_extreme_deep_value(
    tid: str,
    m: Dict[str, Any],
    cfg: Dict[str, Any],
    use_pe5y: bool = True,
) -> Tuple[bool, str]:
    """Check whether an asset has fallen into extreme deep value where cap override (+100 RMB) is allowed."""
    rule = _track_rule(tid, cfg)
    mode = str(rule.get("valuation_mode") or ("pe5y" if use_pe5y else "bias60"))
    bias = float(m.get("bias60_pct") or 0.0)
    pe = m.get("pe5y")
    pe_anom = bool(m.get("pe5y_anomaly", False))

    if mode == "pe5y":
        if pe_anom:
            return False, ""
        ex_b = rule.get("extreme_override_bias60_le")
        ex_pe = rule.get("extreme_override_pe5y_lt")
        if ex_b is None:
            return False, ""
        if use_pe5y and pe is not None and ex_pe is not None:
            if float(pe) < float(ex_pe) and bias <= float(ex_b):
                return True, f"PE分位{float(pe):.1f}%<{float(ex_pe):.0f}%且偏离{bias:+.2f}%≤{float(ex_b):+.0f}%"
            return False, ""
        fb_b = rule.get("extreme_override_fallback_bias60_le", ex_b)
        if fb_b is not None and bias <= float(fb_b):
            return True, f"偏离{bias:+.2f}%≤{float(fb_b):+.0f}%"
        return False, ""

    if mode == "dividend_spread_bias60":
        ex_b = rule.get("extreme_override_bias60_le")
        if ex_b is None:
            return False, ""
        ex_sp = float(rule.get("extreme_override_min_spread_pct", rule.get("min_dividend_spread_pct", 2.0)))
        sp = m.get("dividend_spread_pct")
        if sp is not None and float(sp) < ex_sp:
            return False, ""
        if bias <= float(ex_b):
            return True, f"偏离{bias:+.2f}%≤{float(ex_b):+.0f}%"
        return False, ""

    if mode == "bias60":
        ex_b = rule.get("extreme_override_bias60_le")
        if ex_b is not None and bias <= float(ex_b):
            return True, f"偏离{bias:+.2f}%≤{float(ex_b):+.0f}%"
        return False, ""

    return False, ""


def _valuation_label(
    asset_class: str,
    pe5y: Optional[float],
    bias60: float,
    cfg: Dict[str, Any],
    use_pe5y: bool = True,
    fund: Optional[Dict[str, Any]] = None,
    dividend_spread_pct: Optional[float] = None,
) -> str:
    if asset_class == "short_bond":
        return "存钱罐"
    tid = str((fund or {}).get("track_id") or "")
    rule = _track_rule(tid, cfg)
    if asset_class == "bond":
        max_b = float(rule.get("buy_bias60_le", 1.5))
        if bias60 > max_b:
            return "偏高"
        if bias60 <= 0.0:
            return "偏便宜"
        return "合理"

    m_stub = {
        "pe5y": pe5y,
        "bias60_pct": bias60,
        "pe5y_anomaly": False,
        "dividend_spread_pct": dividend_spread_pct,
    }
    overheat, _ = _is_overheat(tid, m_stub, cfg, use_pe5y=use_pe5y)
    if overheat:
        return "偏贵"

    is_deep, _, _ = _eval_deep_value(tid, m_stub, cfg, use_pe5y=use_pe5y)
    if is_deep:
        return "很便宜"

    if use_pe5y and pe5y is not None:
        buy_pe = float(rule.get("buy_pe5y_lt", 35.0))
        if float(pe5y) < buy_pe + 15.0:
            return "偏便宜"
        return "中等"
    buy_b = float(rule.get("buy_bias60_le", 0.0))
    if bias60 <= buy_b + 1.5:
        return "偏便宜"
    return "中等"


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
    us_quota_monitor: Optional[Dict[str, Any]] = None,
    recent_buy_context: Optional[Dict[str, Dict[str, Any]]] = None,
    us_tier3_cleanup_hints: Optional[List[Dict[str, Any]]] = None,
    legacy_funds: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Pure V3.0 ultra-simple strategy evaluation for one trading day.

    Day-unit conventions:
    - `last_rebal_gap_days`, `rebalance_cooldown_days`, and `short_bond.reload_cooldown_days`
      are counted in **trading days** (交易日).
    - `rebalance_min_hold_days` and FIFO lot age in `core/fees.py` are counted in **calendar days** (自然日, >= 7d).
    """
    unit = float(cfg.get("unit_amount", 100.0))
    max_funds = int(cfg.get("max_daily_funds", 3))
    max_daily_budget = float(cfg.get("max_daily_budget", 300.0))
    mature_total = float(cfg.get("mature_total_val", 3000.0))
    max_intraday = float(cfg.get("max_intraday_buy_pct", 2.0))
    allow_us_t3 = bool(cfg.get("allow_us_tier3_buy", False))
    us_min_core_buy = float(cfg.get("us_min_core_buy_yuan", 10.0))

    trim_ratio = float(cfg.get("rebalance_trim_ratio", 0.20))
    cooldown_days = int(cfg.get("rebalance_cooldown_trading_days", cfg.get("rebalance_cooldown_days", 20)))
    min_hold_days = int(cfg.get("rebalance_min_hold_calendar_days", cfg.get("rebalance_min_hold_days", 7)))
    min_sell_amt = float(cfg.get("rebalance_min_sell_amount", 100.0))
    min_reb_val = float(cfg.get("rebalance_min_holding_val", 1000.0))

    f_by_tid = {str(f.get("track_id") or ""): f for f in funds}
    total_val = round(sum(float(v) for v in holdings_value.values()) + max(0.0, float(pending_rebal_cash)), 2)
    weights = {
        f["thscode"]: (float(holdings_value.get(f["thscode"], 0.0)) / total_val if total_val > 0 else 0.0)
        for f in funds
    }

    def _cap_check(tid: str, cur_holdings: Dict[str, float], cur_total: float) -> Tuple[bool, str]:
        """Return (is_at_cap, plain_cap_reason). Caps ONLY pause buys — NEVER trigger sells."""
        f = f_by_tid.get(tid)
        if not f:
            return False, ""
        rule = _track_rule(tid, cfg)
        val = float(cur_holdings.get(f["thscode"], 0.0))
        if cur_total < mature_total:
            s_cap = float(rule.get("startup_cap_yuan") or 0.0)
            if s_cap > 0 and val >= s_cap - 1e-6:
                return True, f"冷启动持仓{val:.0f}元已达{s_cap:.0f}元上限，暂停新买（不强卖）"
            return False, ""
        w_cap = float(rule.get("mature_weight_cap") or 0.0)
        if w_cap > 0 and (val / max(cur_total, 1.0)) >= w_cap - 1e-6:
            return True, f"持仓占比{val / max(cur_total, 1.0) * 100:.1f}%已达{w_cap * 100:.0f}%上限，暂停新买（不强卖）"
        return False, ""

    # --- 1. OVERHEAT TAKE-PROFIT SELLS ONLY (NO overweight forced sell) ---
    sells: List[Dict[str, Any]] = []
    blocked_sells: List[Dict[str, Any]] = []

    def _evaluate_overheat_sell(f: Dict[str, Any], min_val_override: Optional[float] = None, is_legacy: bool = False) -> None:
        tid = str(f.get("track_id") or "")
        code = f["thscode"]
        m = metrics_by_code.get(code)
        val = float(holdings_value.get(code, 0.0))
        min_v = float(min_val_override) if min_val_override is not None else min_reb_val
        if not m or val < min_v:
            return
        if last_rebal_gap_days.get(code, 999) < cooldown_days:
            return

        if is_legacy:
            l_rule = (cfg.get("legacy_sell_rules") or {}).get(tid) or {}
            bias = float(m.get("bias60_pct") or 0.0)
            pe = m.get("pe5y")
            pe_anom = bool(m.get("pe5y_anomaly", False))
            over = False
            over_reason = ""
            if l_rule.get("sell_pe5y_ge") is not None and not pe_anom and pe is not None:
                if float(pe) >= float(l_rule["sell_pe5y_ge"]) and bias >= float(l_rule.get("sell_pe5y_min_bias60", 2.0)):
                    over = True
                    over_reason = f"老仓近5年PE分位升至{float(pe):.1f}%且60日偏离{bias:+.1f}%进入过热区"
            if not over and l_rule.get("sell_bias60_ge") is not None and bias >= float(l_rule["sell_bias60_ge"]):
                over = True
                over_reason = f"老仓60日均线偏离升至{bias:+.1f}%（≥+{float(l_rule['sell_bias60_ge']):.0f}%过热红线）"
        else:
            over, over_reason = _is_overheat(tid, m, cfg, use_pe5y=bool(f.get("has_pe5y", True)))

        if not over:
            return

        target_sell = math.floor(val * trim_ratio / unit) * unit
        if target_sell < min_sell_amt:
            return

        fee_guard_applied = False
        sell_amt = target_sell
        if eligible_sell_value is not None and code in eligible_sell_value:
            avail_elig = round(max(0.0, float(eligible_sell_value[code])), 2)
            if avail_elig < target_sell:
                fee_guard_applied = True
            sell_amt = min(target_sell, avail_elig)
            if sell_amt < max(1.0, min_sell_amt):
                blocked_sells.append(
                    {
                        "thscode": code,
                        "code": f["code"],
                        "name": f["name"],
                        "track_id": tid,
                        "track_name": f["track_name"],
                        "asset_class": f["asset_class"],
                        "target_amount": target_sell,
                        "eligible_value": avail_elig,
                        "reason": f"触发过热止盈但满{min_hold_days}天免惩罚费可用仅{avail_elig:.2f}元（不足{min_sell_amt:.0f}元起卖），暂缓减仓规避1.5%惩罚费",
                    }
                )
                return

        fee_rate = float((expected_sell_fee_rates or {}).get(code, 0.0))
        est_fee = round(sell_amt * fee_rate, 2)
        est_net = round(max(0.0, sell_amt - est_fee), 2)
        trim_pct_int = int(round(trim_ratio * 100))
        reason = f"{over_reason}，分批止盈卖出{trim_pct_int}%锁定利润"
        if eligible_sell_value is not None and code in eligible_sell_value:
            fee_note = (
                f"仅卖满{min_hold_days}天份额（预估赎回费{fee_rate*100:.2f}%，约{est_fee:.2f}元）"
                if fee_rate > 0
                else f"仅卖满{min_hold_days}天份额（预估0赎回费）"
            )
            reason = f"{reason}；{fee_note}"

        sells.append(
            {
                "thscode": code,
                "code": f["code"],
                "name": f["name"],
                "track_id": tid,
                "track_name": f["track_name"],
                "asset_class": f["asset_class"],
                "sell_kind": "legacy_take_profit" if is_legacy else ("gold_rebalance" if f["asset_class"] == "gold" else "take_profit"),
                "sell_amount": round(float(sell_amt), 2),
                "sell_ratio": trim_ratio,
                "est_fee_rate": round(fee_rate, 4),
                "est_fee": est_fee,
                "est_net_amount": est_net,
                "fee_guard_applied": fee_guard_applied,
                "reason": reason,
            }
        )

    for f in funds:
        if f["asset_class"] in ("equity", "gold"):
            _evaluate_overheat_sell(f, is_legacy=False)

    for lf in (legacy_funds or []):
        l_rule = (cfg.get("legacy_sell_rules") or {}).get(str(lf.get("track_id") or "")) or {}
        if l_rule:
            _evaluate_overheat_sell(lf, min_val_override=float(l_rule.get("min_holding_val", 500.0)), is_legacy=True)

    # --- 2. FIND GENUINELY DEEPLY-UNDERVALUED CANDIDATES (NO SPACING COOLDOWN, NO MULTIPLIER) ---
    deep_cands: List[Tuple[float, str, Dict[str, Any], float, str]] = []
    intraday_blocked: List[Dict[str, Any]] = []
    intraday_blocked_codes = set()
    cap_blocked: List[Dict[str, Any]] = []
    cap_blocked_codes = set()

    for f in funds:
        tid = str(f.get("track_id") or "")
        if f["asset_class"] in ("bond", "short_bond"):
            continue
        code = f["thscode"]
        m = metrics_by_code.get(code)
        if not m:
            continue

        is_deep, rank_score, deep_reason = _eval_deep_value(tid, m, cfg, use_pe5y=bool(f.get("has_pe5y", True)))
        if not is_deep:
            continue

        intraday = m.get("intraday_pct")
        if intraday is not None and float(intraday) >= max_intraday:
            intraday_blocked_codes.add(code)
            intraday_blocked.append(
                {
                    "thscode": code,
                    "code": f["code"],
                    "track_id": tid,
                    "track_name": f["track_name"],
                    "intraday_pct": round(float(intraday), 2),
                    "threshold": max_intraday,
                    "reason": f"{f['track_name']}盘中急拉{float(intraday):+.2f}%（≥+{max_intraday:.1f}%防追高红线），今日跳过不追",
                }
            )
            continue

        capped, cap_reason = _cap_check(tid, holdings_value, total_val)
        if capped:
            ex_ok, ex_note = _is_extreme_deep_value(tid, m, cfg, use_pe5y=bool(f.get("has_pe5y", True)))
            if ex_ok:
                deep_reason = f"{deep_reason}（已触超级极度低估破上限线：{ex_note}，放行继续定投100元）"
            else:
                cap_blocked_codes.add(code)
                cap_blocked.append(
                    {
                        "thscode": code,
                        "code": f["code"],
                        "track_id": tid,
                        "track_name": f["track_name"],
                        "current_value": round(float(holdings_value.get(code, 0.0)), 2),
                        "current_weight_pct": round(weights.get(code, 0.0) * 100.0, 1),
                        "reason": f"{f['track_name']}{cap_reason}",
                    }
                )
                continue

        max_amt = unit
        is_us = f.get("basket_mode") == "tiered_us" or tid == "sp500"
        if is_us and us_quota_monitor is not None and not allow_us_t3:
            core_av = float(us_quota_monitor.get("core_avail") or 0.0)
            if core_av < us_min_core_buy:
                continue
            max_amt = float(math.floor(min(unit, core_av) / 5.0) * 5.0)
            if max_amt < us_min_core_buy:
                continue
            if max_amt < unit:
                deep_reason = f"{deep_reason}（美股纯核心可用额度{int(round(core_av))}元，买满核心即止、不动用高费等权）"

        deep_cands.append((rank_score, tid, f, max_amt, deep_reason))

    deep_cands.sort(key=lambda x: x[0])
    picked = deep_cands[:max_funds]

    # --- 3. SHORT-BOND PIGGYBANK 0-FEE RELOAD ON DEEP-VALUE DAYS ---
    sb_fund = f_by_tid.get("short_bond")
    sb_rule = _track_rule("short_bond", cfg)
    if picked and bool(cfg.get("enable_piggybank_reload", True)) and sb_fund:
        sb_code = sb_fund["thscode"]
        sb_val = float(holdings_value.get(sb_code, 0.0))
        sb_min_val = float(sb_rule.get("reload_min_val", 400.0))
        sb_cool = int(sb_rule.get("reload_cooldown_days", 10))
        sb_ratio = float(sb_rule.get("reload_ratio", 0.30))
        sb_min_amt = float(sb_rule.get("reload_min_amount", 200.0))
        sb_max_amt = float(sb_rule.get("reload_max_amount", 500.0))
        if sb_val >= sb_min_val and last_rebal_gap_days.get(sb_code, 999) >= sb_cool:
            raw_draw = max(sb_min_amt, min(sb_max_amt, math.floor(sb_val * sb_ratio / unit) * unit))
            raw_draw = min(raw_draw, math.floor(sb_val / unit) * unit)
            fee_guard_applied = False
            avail = sb_val
            if eligible_sell_value is not None and sb_code in eligible_sell_value:
                avail = round(max(0.0, float(eligible_sell_value[sb_code])), 2)
                if avail < raw_draw:
                    fee_guard_applied = True
            draw = math.floor(min(raw_draw, avail) / unit) * unit
            if draw >= unit:
                fee_rate = float((expected_sell_fee_rates or {}).get(sb_code, 0.0))
                est_fee = round(draw * fee_rate, 2)
                est_net = round(max(0.0, draw - est_fee), 2)
                sells.append(
                    {
                        "thscode": sb_code,
                        "code": sb_fund["code"],
                        "name": sb_fund["name"],
                        "track_id": "short_bond",
                        "track_name": sb_fund["track_name"],
                        "asset_class": "short_bond",
                        "sell_kind": "piggybank_reload",
                        "sell_amount": float(draw),
                        "sell_ratio": sb_ratio,
                        "est_fee_rate": round(fee_rate, 4),
                        "est_fee": est_fee,
                        "est_net_amount": est_net,
                        "fee_guard_applied": fee_guard_applied,
                        "reason": (
                            f"今日出现极度低估标的（{picked[0][2]['track_name']}），"
                            f"从超短债存钱罐0费赎回{int(draw)}元满{min_hold_days}天弹药（T+1到账补仓抄底）"
                        ),
                    }
                )

    # --- 4. ALLOCATE DAILY NEW CASH (FLAT 100/FUND, MAX 300/DAY) ---
    buys: List[Dict[str, Any]] = []
    spent = 0.0
    sim_holdings = dict(holdings_value)
    sim_total = float(total_val)

    if picked:
        for _, tid, f, max_amt, reason in picked:
            amt = round(min(max_amt, max_daily_budget - spent), 2)
            if amt < (us_min_core_buy if tid == "sp500" else unit):
                continue
            buys.append(
                {
                    "thscode": f["thscode"],
                    "code": f["code"],
                    "name": f["name"],
                    "track_id": tid,
                    "track_name": f["track_name"],
                    "asset_class": f["asset_class"],
                    "amount": amt,
                    "multiplier": 1.0,
                    "is_piggybank": False,
                    "source": "daily_budget",
                    "reason": reason,
                }
            )
            spent = round(spent + amt, 2)
            sim_holdings[f["thscode"]] = round(sim_holdings.get(f["thscode"], 0.0) + amt, 2)
            sim_total = round(sim_total + amt, 2)

        # Companion bond slot on deep-value days if budget & slot remain and bond < 18%
        bond_f = f_by_tid.get("bond")
        if bond_f and len(buys) < max_funds and (max_daily_budget - spent) >= unit - 1e-6:
            bc = bond_f["thscode"]
            bm = metrics_by_code.get(bc)
            b_rule = _track_rule("bond", cfg)
            b_target = float(b_rule.get("companion_target_weight", 0.18))
            b_min_tot = float(b_rule.get("companion_min_total_val", 600.0))
            b_max_bias = float(b_rule.get("buy_bias60_le", 1.5))
            b_capped, _ = _cap_check("bond", sim_holdings, sim_total)
            bw = (float(holdings_value.get(bc, 0.0)) / total_val) if total_val >= b_min_tot else 0.0
            b_intra = bm.get("intraday_pct") if bm else None
            if bm and not b_capped and bw < b_target and float(bm["bias60_pct"]) <= b_max_bias:
                if b_intra is not None and float(b_intra) >= max_intraday:
                    intraday_blocked_codes.add(bc)
                    intraday_blocked.append(
                        {
                            "thscode": bc,
                            "code": bond_f["code"],
                            "track_id": "bond",
                            "track_name": bond_f["track_name"],
                            "intraday_pct": round(float(b_intra), 2),
                            "threshold": max_intraday,
                            "reason": f"{bond_f['track_name']}盘中急拉{float(b_intra):+.2f}%，跳过不追",
                        }
                    )
                else:
                    buys.append(
                        {
                            "thscode": bc,
                            "code": bond_f["code"],
                            "name": bond_f["name"],
                            "track_id": "bond",
                            "track_name": bond_f["track_name"],
                            "asset_class": "bond",
                            "amount": unit,
                            "multiplier": 1.0,
                            "is_piggybank": False,
                            "source": "daily_budget",
                            "reason": f"利率债仓位{bw*100:.1f}%低于{b_target*100:.0f}%均衡底仓线，且60日偏离{bm['bias60_pct']:+.2f}%平稳，顺带配100元压舱",
                        }
                    )
                    spent = round(spent + unit, 2)
                    sim_holdings[bc] = round(sim_holdings.get(bc, 0.0) + unit, 2)
                    sim_total = round(sim_total + unit, 2)
    else:
        # Zero-deep-value day: save 100 RMB into short-bond piggybank (cap 30% mature)
        if bool(cfg.get("enable_piggybank_save", True)) and sb_fund:
            sbc = sb_fund["thscode"]
            sb_max_w = float(sb_rule.get("max_weight", 0.30))
            sbw = (float(holdings_value.get(sbc, 0.0)) / total_val) if total_val >= mature_total else 0.0
            if sbw < sb_max_w:
                buys.append(
                    {
                        "thscode": sbc,
                        "code": sb_fund["code"],
                        "name": sb_fund["name"],
                        "track_id": "short_bond",
                        "track_name": sb_fund["track_name"],
                        "asset_class": "short_bond",
                        "amount": unit,
                        "multiplier": 1.0,
                        "is_piggybank": True,
                        "source": "piggybank_save",
                        "reason": "今日全池无极度低估标的（或已达仓位上限），照常存100元至超短债零钱罐攒弹药（0申购费、满7天0赎回费）",
                    }
                )
                spent = round(spent + unit, 2)
                sim_holdings[sbc] = round(sim_holdings.get(sbc, 0.0) + unit, 2)
                sim_total = round(sim_total + unit, 2)

    # --- 5. DEPLOY SETTLED TAKE-PROFIT / PIGGYBANK RELOAD CASH ---
    rebalance_buys: List[Dict[str, Any]] = []
    rebal_units = int(float(pending_rebal_cash) // unit)
    if rebal_units > 0:
        alloc_map: Dict[str, Dict[str, Any]] = {}
        if picked:
            deploy_targets = [
                (tid, f)
                for _, tid, f, _, _ in picked
                if not (tid == "sp500" and us_quota_monitor is not None)
            ]
            rr_ptr = 0
            for _ in range(rebal_units):
                chosen = None
                for off in range(len(deploy_targets)):
                    idx_t = (rr_ptr + off) % len(deploy_targets)
                    t_tid, t_f = deploy_targets[idx_t]
                    is_c, _ = _cap_check(t_tid, sim_holdings, sim_total)
                    if not is_c:
                        chosen = (t_tid, t_f)
                        rr_ptr = (idx_t + 1) % len(deploy_targets)
                        break
                if chosen is None:
                    break
                t_tid, t_f = chosen
                c = t_f["thscode"]
                if c not in alloc_map:
                    alloc_map[c] = {
                        "thscode": c,
                        "code": t_f["code"],
                        "name": t_f["name"],
                        "track_id": t_tid,
                        "track_name": t_f["track_name"],
                        "asset_class": t_f["asset_class"],
                        "amount": 0.0,
                        "multiplier": 1.0,
                        "is_piggybank": False,
                        "source": "rebalance_rotation",
                        "reason": "动用此前止盈或超短债抽调的到账弹药，加仓今日极度低估标的",
                    }
                alloc_map[c]["amount"] = round(alloc_map[c]["amount"] + unit, 2)
                sim_holdings[c] = round(sim_holdings.get(c, 0.0) + unit, 2)
                sim_total = round(sim_total + unit, 2)
        else:
            # Zero-deep-value day: park settled take-profit proceeds into 0-fee short-bond piggybank first
            if sb_fund:
                sbc = sb_fund["thscode"]
                deploy_amt = round(rebal_units * unit, 2)
                alloc_map[sbc] = {
                    "thscode": sbc,
                    "code": sb_fund["code"],
                    "name": sb_fund["name"],
                    "track_id": "short_bond",
                    "track_name": sb_fund["track_name"],
                    "asset_class": "short_bond",
                    "amount": deploy_amt,
                    "multiplier": 1.0,
                    "is_piggybank": True,
                    "source": "rebalance_rotation",
                    "reason": f"今日无极度低估资产，将过热止盈到账的 {int(deploy_amt)} 元转入超短债蓄水池（0申购费、满7天0赎回费），等深跌再抽弹药抄底",
                }
            else:
                bond_f = f_by_tid.get("bond")
                if bond_f:
                    bc = bond_f["thscode"]
                    bm = metrics_by_code.get(bc)
                    b_rule = _track_rule("bond", cfg)
                    safe_cap = float(b_rule.get("safe_harbor_max_weight", 0.55))
                    safe_bias = float(b_rule.get("safe_harbor_bias60_le", 1.8))
                    bw = (float(holdings_value.get(bc, 0.0)) / total_val) if total_val > 0 else 0.0
                    if bm and bw < safe_cap and float(bm["bias60_pct"]) <= safe_bias:
                        deploy_amt = round(rebal_units * unit, 2)
                        alloc_map[bc] = {
                            "thscode": bc,
                            "code": bond_f["code"],
                            "name": bond_f["name"],
                            "track_id": "bond",
                            "track_name": bond_f["track_name"],
                            "asset_class": "bond",
                            "amount": deploy_amt,
                            "multiplier": 1.0,
                            "is_piggybank": False,
                            "source": "rebalance_rotation",
                            "reason": f"今日无极度低估资产，将已到账的止盈资金 {int(deploy_amt)} 元暂存利率债避风港",
                        }
        rebalance_buys = list(alloc_map.values())

    # --- 6. FULL 7-ASSET BOARD, ALERTS & PLAIN-LANGUAGE HEADLINE ---
    buy_by_code = {b["thscode"]: b for b in buys}
    sell_by_code = {s["thscode"]: s for s in sells}
    board: List[Dict[str, Any]] = []
    valuation_alerts: List[Dict[str, Any]] = []

    for f in funds:
        tid = str(f.get("track_id") or "")
        c = f["thscode"]
        m = metrics_by_code.get(c) or {}
        use_pe = bool(f.get("has_pe5y", True))
        pe = m.get("pe5y") if use_pe else None
        bias = float(m.get("bias60_pct") or 0.0)
        div_sp = m.get("dividend_spread_pct")
        label = _valuation_label(
            f["asset_class"],
            pe,
            bias,
            cfg,
            use_pe5y=use_pe,
            fund=f,
            dividend_spread_pct=div_sp,
        )
        b_item = buy_by_code.get(c)
        s_item = sell_by_code.get(c)

        if b_item:
            amt_i = int(round(float(b_item["amount"])))
            today_action = f"存入 {amt_i} 元" if b_item.get("is_piggybank") else f"买入 {amt_i} 元"
        elif s_item:
            if s_item.get("sell_kind") == "piggybank_reload":
                today_action = f"抽弹药 {int(round(float(s_item['sell_amount'])))} 元"
            else:
                today_action = "过热止盈 20%"
        elif c in intraday_blocked_codes:
            today_action = "盘中急拉跳过"
        elif c in cap_blocked_codes:
            today_action = "满额停买"
        else:
            today_action = "观望"

        pe_delta = m.get("pe5y_delta")
        jump_alert = bool(m.get("pe5y_jump_alert", False))
        pe_anomaly = bool(m.get("pe5y_anomaly", False))
        if jump_alert or pe_anomaly:
            severity = "CRITICAL" if (pe_anomaly or (pe_delta is not None and abs(float(pe_delta)) > 30.0)) else "WARNING"
            delta_str = f"{float(pe_delta):+.1f}pct" if pe_delta is not None else "大幅突变"
            prev_str = f"{m.get('pe5y_prev')}%" if m.get("pe5y_prev") is not None else "N/A"
            cur_str = f"{pe}%" if pe is not None else "已熔断跳过PE信号"
            valuation_alerts.append(
                {
                    "thscode": c,
                    "code": f["code"],
                    "track_id": tid,
                    "track_name": f["track_name"],
                    "pe5y_prev": m.get("pe5y_prev"),
                    "pe5y": pe,
                    "pe5y_delta": pe_delta,
                    "severity": severity,
                    "reason": f"{f['track_name']}近5年PE分位单日跳变{delta_str}（{prev_str} → {cur_str}），请核查是否指数调仓或数据源异常",
                }
            )

        rule = _track_rule(tid, cfg)
        board.append(
            {
                "code": f["code"],
                "thscode": c,
                "name": f["name"],
                "track_id": tid,
                "track_name": f["track_name"],
                "asset_class": f["asset_class"],
                "style_group": f.get("style_group", ""),
                "valuation_mode": str(rule.get("valuation_mode") or f.get("valuation_mode") or ("pe5y" if use_pe else "bias60")),
                "pe5y": pe,
                "pe5y_delta": pe_delta,
                "pe5y_jump_alert": jump_alert,
                "bias60_pct": round(bias, 2),
                "dividend_spread_pct": div_sp,
                "intraday_pct": m.get("intraday_pct"),
                "intraday_blocked": c in intraday_blocked_codes,
                "cap_blocked": c in cap_blocked_codes,
                "status_label": label,
                "current_weight_pct": round(weights.get(c, 0.0) * 100.0, 1),
                "buy_amount": float(b_item["amount"]) if b_item else 0.0,
                "multiplier": 1.0 if b_item else 0.0,
                "is_piggybank": bool(b_item.get("is_piggybank")) if b_item else (f["asset_class"] == "short_bond"),
                "today_action": today_action,
            }
        )

    daily_new_cash = round(sum(float(b["amount"]) for b in buys), 2)
    rebal_cash_used = round(sum(float(b["amount"]) for b in rebalance_buys), 2)

    if len(buys) == 0 and not sells and not rebalance_buys:
        if bool(cfg.get("enable_piggybank_save", False)):
            headline = "今日全池无极度低估标的且零钱罐已满，0 元管住手观望"
        else:
            headline = "今日全池无极度低估标的，0 元管住手观望（超短债仅承接止盈资金，不主动买）"
    elif len(buys) == 1 and buys[0].get("is_piggybank"):
        headline = f"今日无极度低估标的，照常存 {int(daily_new_cash)} 元进超短债零钱罐攒弹药"
    elif buys:
        parts = []
        for b in buys:
            if b.get("track_id") == "sp500":
                parts.append(f"美股宽基（拼盘） {int(round(b['amount']))}元")
            else:
                parts.append(f"{b['track_name']}({b['code']}) {int(round(b['amount']))}元")
        headline = f"今日买入 {len(buys)} 只共 {int(round(daily_new_cash))} 元：{'、'.join(parts)}"
    else:
        headline = "今日未动用新增预算，仅执行过热止盈换仓"

    gold_weight = sum(weights.get(f["thscode"], 0.0) for f in funds if f["asset_class"] == "gold")
    bond_weight = sum(weights.get(f["thscode"], 0.0) for f in funds if f["asset_class"] == "bond")
    def_weight = sum(weights.get(f["thscode"], 0.0) for f in funds if f["asset_class"] in ("gold", "bond", "short_bond"))

    result_obj = {
        "trade_date": trade_date,
        "strategy_version": str(cfg.get("version", "3.0")),
        "headline": headline,
        "daily_buy_count": len(buys),
        "daily_new_cash": daily_new_cash,
        "rebalance_cash_used": rebal_cash_used,
        "total_buy_amount": round(daily_new_cash + rebal_cash_used, 2),
        "buys": buys,
        "rebalance_buys": rebalance_buys,
        "sells": sells,
        "blocked_sells": blocked_sells,
        "intraday_blocked": intraday_blocked,
        "cap_blocked": cap_blocked,
        "style_bucket_blocked": [],
        "cooldown_stepdowns": [],
        "us_tier3_cleanup_hints": list(us_tier3_cleanup_hints or []),
        "valuation_alerts": valuation_alerts,
        "board": board,
        "portfolio_context": {
            "total_value_before": round(total_val, 2),
            "defensive_weight_pct": round(def_weight * 100.0, 1),
            "gold_weight_pct": round(gold_weight * 100.0, 1),
            "bond_weight_pct": round(bond_weight * 100.0, 1),
        },
    }
    if us_quota_monitor is not None:
        result_obj["us_quota_monitor"] = us_quota_monitor
    return result_obj
