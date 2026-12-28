"""US equity tiered quota probe (Eastmoney jjfl + broker double-check) and basket buy/sell planners."""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.config import us_basket_track

UNLIMITED_LIMIT = 999999.0
UNLIMITED_CAP_FOR_SUM = 10000.0
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def _strip_html(text: str) -> str:
    clean = re.sub(r"<[^>]+>", "", str(text or ""))
    return re.sub(r"\s+", " ", clean).strip()


def _parse_limit_amount(raw: str) -> Tuple[float, bool]:
    """Parse Chinese quota string such as '10.00元', '5万元', '无限额' -> (yuan_amount, is_unlimited)."""
    s = _strip_html(raw).replace(",", "").replace("，", "")
    if not s or s in ("--", "---", "-"):
        return 0.0, False
    if any(tok in s for tok in ("无限额", "不限", "无限制")):
        return UNLIMITED_LIMIT, True
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(亿|万)?\s*元?", s)
    if not m:
        return 0.0, False
    val = float(m.group(1))
    unit = m.group(2) or ""
    if unit == "万":
        val *= 10000.0
    elif unit == "亿":
        val *= 100000000.0
    return round(val, 2), False


def parse_eastmoney_quota_html(html: str) -> Dict[str, Any]:
    """Parse purchase status and daily cumulative purchase limit from Eastmoney jjfl_{code}.html."""
    raw = str(html or "")
    status_val = ""
    limit_raw = ""

    m_status = re.search(
        r"申购状态[^<]*</t[hd]>\s*<td[^>]*>(.*?)</td>",
        raw,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m_status:
        status_val = _strip_html(m_status.group(1))

    m_limit = re.search(
        r"(?:日累计申购限额|单日[^<]{0,8}限额)[^<]*</t[hd]>\s*<td[^>]*>(.*?)</td>",
        raw,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m_limit:
        limit_raw = _strip_html(m_limit.group(1))

    closed_tokens = ("暂停申购", "暂停交易", "封闭期", "场内交易", "停止申购", "暂不开放")
    is_closed = any(tok in status_val for tok in closed_tokens)
    is_open_word = any(tok in status_val for tok in ("开放申购", "限大额", "限制大额申购", "正常申购"))

    if is_closed:
        return {
            "purchase_status": status_val or "暂停申购",
            "daily_limit": 0.0,
            "unlimited": False,
            "open_for_buy": False,
            "limit_raw": limit_raw,
        }

    limit_val, unlimited = _parse_limit_amount(limit_raw)
    if not limit_raw and "开放申购" in status_val and "限大额" not in status_val:
        limit_val = UNLIMITED_LIMIT
        unlimited = True

    open_for_buy = (is_open_word or limit_val > 0) and (limit_val > 0 or unlimited)
    if not status_val and not limit_raw:
        return {
            "purchase_status": "解析异常",
            "daily_limit": 0.0,
            "unlimited": False,
            "open_for_buy": False,
            "limit_raw": "",
            "probe_error": "missing_quota_fields",
        }

    return {
        "purchase_status": status_val or ("开放申购" if open_for_buy else "暂停申购"),
        "daily_limit": round(limit_val, 2) if open_for_buy else 0.0,
        "unlimited": bool(unlimited and open_for_buy),
        "open_for_buy": bool(open_for_buy),
        "limit_raw": limit_raw,
    }


def fetch_eastmoney_quota(fund_code: str, timeout: float = 10.0) -> Dict[str, Any]:
    """Fetch and parse quota info for one fund from Eastmoney jjfl page (with single retry on 514/transient error)."""
    code = str(fund_code or "").split(".")[0].strip()
    url = f"https://fundf10.eastmoney.com/jjfl_{code}.html"
    last_err = ""
    for attempt in range(2):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Referer": f"https://fund.eastmoney.com/{code}.html",
                "Accept-Language": "zh-CN,zh;q=0.9",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
            parsed = parse_eastmoney_quota_html(html)
            parsed["source"] = "eastmoney"
            return parsed
        except urllib.error.HTTPError as exc:
            last_err = f"HTTP {exc.code}"
            if attempt == 0 and exc.code in (429, 500, 502, 503, 504, 514):
                time.sleep(0.6)
                continue
            break
        except Exception as exc:
            last_err = str(exc)
            if attempt == 0:
                time.sleep(0.6)
                continue
            break

    return {
        "purchase_status": "探测失败",
        "daily_limit": 0.0,
        "unlimited": False,
        "open_for_buy": False,
        "limit_raw": "",
        "probe_error": last_err or "network_error",
        "source": "eastmoney_error",
    }


def _fmt_yuan_int(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.2f}".rstrip("0").rstrip(".")


def probe_us_quota_pool(
    pool: Dict[str, Any],
    sleep_sec: float = 0.25,
    fetch_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
    broker_check_fn: Optional[Callable[[str, float], Dict[str, Any]]] = None,
    cap_threshold: float = 100.0,
    max_track_buy: float = 100.0,
    allow_tier3_buy: bool = False,
) -> Dict[str, Any]:
    """
    Serially probe all tiered US equity candidates with rate-limiting (>= 0.2s between live HTTP calls),
    optionally cross-checking open funds against broker subscribe-init, and return structured `us_quota_monitor`.
    """
    track = us_basket_track(pool) or {}
    tiers = list(track.get("tiers") or [])
    fetcher = fetch_fn or fetch_eastmoney_quota
    eff_sleep = max(0.2, float(sleep_sec)) if fetch_fn is None else max(0.0, float(sleep_sec))

    funds_out: List[Dict[str, Any]] = []
    tier_totals = {1: 0.0, 2: 0.0, 3: 0.0}
    probe_errors = 0

    for idx, cand in enumerate(tiers):
        if idx > 0 and eff_sleep > 0:
            time.sleep(eff_sleep)
        code = str(cand.get("code") or "").split(".")[0].strip()
        tier_num = int(cand.get("tier") or 3)
        min_buy = float(cand.get("min_buy") or 10.0)
        info = dict(fetcher(code) or {})
        if info.get("probe_error"):
            probe_errors += 1

        daily_limit = float(info.get("daily_limit") or 0.0)
        unlimited = bool(info.get("unlimited") or daily_limit >= UNLIMITED_LIMIT)
        open_for_buy = bool(info.get("open_for_buy")) and daily_limit > 0
        purchase_status = str(info.get("purchase_status") or ("开放申购" if open_for_buy else "暂停申购"))
        source = str(info.get("source") or "eastmoney")

        if broker_check_fn is not None and open_for_buy:
            try:
                probe_amt = min(min_buy, daily_limit) if not unlimited else min_buy
                pf = broker_check_fn(code, max(1.0, probe_amt)) or {}
                b_max = float(pf.get("max_buy") or 0.0)
                b_min = float(pf.get("min_buy") or 0.0)
                if b_min > 0:
                    min_buy = max(min_buy, b_min)
                if b_max > 0:
                    if unlimited or b_max < daily_limit:
                        daily_limit = round(b_max, 2)
                        unlimited = b_max >= UNLIMITED_LIMIT
                source = f"{source}+broker"
            except Exception as exc:
                open_for_buy = False
                daily_limit = 0.0
                unlimited = False
                purchase_status = f"爱基金暂不可买"
                info["broker_reject"] = str(exc)
                source = f"{source}+broker_reject"

        if open_for_buy and daily_limit < min_buy:
            open_for_buy = False

        if open_for_buy:
            add_val = min(daily_limit, UNLIMITED_CAP_FOR_SUM)
            tier_totals[tier_num] = round(tier_totals.get(tier_num, 0.0) + add_val, 2)

        funds_out.append(
            {
                "code": code,
                "thscode": cand.get("thscode") or f"{code}.OF",
                "name": cand.get("name") or code,
                "short_name": cand.get("short_name") or cand.get("name") or code,
                "tier": tier_num,
                "tier_label": cand.get("tier_label") or f"第{tier_num}档",
                "company": cand.get("company") or "",
                "min_buy": round(min_buy, 2),
                "purchase_status": purchase_status,
                "daily_limit": round(daily_limit, 2),
                "unlimited": unlimited,
                "open_for_buy": open_for_buy,
                "source": source,
                **({"probe_error": info["probe_error"]} if info.get("probe_error") else {}),
            }
        )

    tier1_avail = round(tier_totals.get(1, 0.0), 2)
    tier2_avail = round(tier_totals.get(2, 0.0), 2)
    core_avail = round(tier1_avail + tier2_avail, 2)
    tier3_avail = round(tier_totals.get(3, 0.0), 2)

    t1_txt = "充足" if tier1_avail >= 1000 else _fmt_yuan_int(tier1_avail)
    t2_txt = "充足" if tier2_avail >= 1000 else _fmt_yuan_int(tier2_avail)
    core_txt = "充足" if core_avail >= 1000 else f"{_fmt_yuan_int(core_avail)}元"

    if not allow_tier3_buy:
        effective_cap = round(min(float(max_track_buy), core_avail), 2) if core_avail >= 10.0 else 0.0
        mode = "core_only_v3"
        if core_avail < 10.0:
            status_badge = "核心暂停 · 今日跳过"
            summary_line = (
                f"美股核心额度：可用 {core_txt}（标普{t1_txt}+纳指{t2_txt}）"
                f"｜核心暂停不动用高费等权，今日跳过"
            )
        elif core_avail < float(cap_threshold):
            status_badge = "核心限额 · 买满即止"
            summary_line = (
                f"美股核心额度：可用 {core_txt}（标普{t1_txt}+纳指{t2_txt}）"
                f"｜只买纯核心、不动用高费等权，今日上限 {_fmt_yuan_int(effective_cap)}元"
            )
        else:
            status_badge = "核心充足 · 封顶100"
            summary_line = (
                f"美股核心额度：可用 {core_txt}（标普{t1_txt}+纳指{t2_txt}）"
                f"｜只买纯核心、不动用高费等权，单日封顶 {_fmt_yuan_int(float(max_track_buy))}元"
            )
    else:
        is_capped = core_avail < float(cap_threshold)
        effective_cap = 100.0 if is_capped else float(max_track_buy)
        mode = "capped_100" if is_capped else "core_only_stop"
        status_badge = "限额紧张 · 封顶100" if is_capped else "额度充裕 · 买满即止"
        if is_capped:
            summary_line = (
                f"美股额度监控：核心可用 {core_txt}（标普{t1_txt}+纳指{t2_txt}）"
                f"｜<{int(cap_threshold)}触发封顶，今日美股上限 100元"
            )
        else:
            summary_line = (
                f"美股额度监控：核心可用 {core_txt}（标普{t1_txt}+纳指{t2_txt}）"
                f"｜≥{int(cap_threshold)}买满核心即止，不动用等权"
            )

    return {
        "probed_at": datetime.now().isoformat(timespec="seconds"),
        "tier1_avail": tier1_avail,
        "tier2_avail": tier2_avail,
        "core_avail": core_avail,
        "tier3_avail": tier3_avail,
        "allow_tier3_buy": bool(allow_tier3_buy),
        "cap_threshold": float(cap_threshold),
        "effective_cap_today": effective_cap,
        "mode": mode,
        "status_badge": status_badge,
        "summary_line": summary_line,
        "probe_errors": probe_errors,
        "funds": funds_out,
    }


def compact_basket_fund_name(short_name: str) -> str:
    """Compact US basket sub-fund display name for tight card layouts while keeping fund house & index unmistakable."""
    name = str(short_name or "").strip()
    if not name:
        return ""
    name = name.replace("标普500等权", "标普等权").replace("标普100等权", "标普等权")
    if name.endswith("纳指100"):
        name = name[: -len("100")]
    return name


def format_basket_summary(legs: List[Dict[str, Any]]) -> str:
    """
    Format actual US basket legs into a 100% transparent summary string with 6-digit fund code on EVERY leg.
    Example: '南方纳指(016452) 10元 + 国泰纳指(160213) 10元 + 大成标普等权(096001) 50元'
    """
    if not legs:
        return ""
    segments: List[str] = []
    for cur in legs:
        raw_code = str(cur.get("code") or cur.get("fund_code") or "").split(".")[0].strip()
        raw_name = str(cur.get("short_name") or cur.get("name") or raw_code or "")
        compact_name = compact_basket_fund_name(raw_name) or raw_code
        cur_amt = round(float(cur.get("amount") or 0.0), 2)
        amt_txt = _fmt_yuan_int(cur_amt)
        if raw_code and raw_code not in compact_name:
            segments.append(f"{compact_name}({raw_code}) {amt_txt}元")
        else:
            segments.append(f"{compact_name} {amt_txt}元")
    return " + ".join(segments)


def plan_us_basket_buys(
    target_amount: float,
    quota_monitor: Dict[str, Any],
    pool: Dict[str, Any],
    remaining_daily_budget: Optional[float] = None,
    remaining_track_cap_amount: Optional[float] = None,
    preflight_fn: Optional[Callable[[str, float], Dict[str, Any]]] = None,
    cap_threshold: float = 100.0,
    allow_tier3_buy: bool = False,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Split a US equity track buy into concrete tiered sub-orders.
    - V3.0 default (`allow_tier3_buy=False`): ONLY Tier 1 (S&P 500) -> Tier 2 (Nasdaq 100) pure core QDII,
      never buys high-fee Tier 3 equal-weight funds; caps at min(target_amount, core_avail).
    - Legacy opt-in (`allow_tier3_buy=True`): allows Tier 3 backfill when core_avail < cap_threshold.
    """
    track = us_basket_track(pool) or {}
    track_name = str(track.get("track_name") or "美股宽基")
    track_id = str(track.get("track_id") or "sp500")
    tier_cfg_by_code = {str(t["code"]): dict(t) for t in (track.get("tiers") or [])}

    q_funds = list((quota_monitor or {}).get("funds") or [])
    if not q_funds and track.get("tiers"):
        q_funds = [
            {
                "code": str(t["code"]),
                "thscode": t.get("thscode") or f"{t['code']}.OF",
                "name": t.get("name") or str(t["code"]),
                "short_name": t.get("short_name") or t.get("name") or str(t["code"]),
                "tier": int(t.get("tier") or 3),
                "tier_label": t.get("tier_label") or "",
                "min_buy": float(t.get("min_buy") or 10.0),
                "daily_limit": UNLIMITED_LIMIT,
                "open_for_buy": True,
            }
            for t in track["tiers"]
        ]

    core_avail = float((quota_monitor or {}).get("core_avail") or 0.0)
    if not allow_tier3_buy:
        mode = "core_only_v3"
        eff_target = min(float(target_amount), 100.0, core_avail) if core_avail > 0 else 0.0
        allowed_tiers = (1, 2)
    else:
        is_capped = core_avail < float(cap_threshold)
        mode = "capped_100" if is_capped else "core_only_stop"
        eff_target = min(float(target_amount), 100.0) if is_capped else float(target_amount)
        allowed_tiers = (1, 2, 3) if is_capped else (1, 2)

    if remaining_daily_budget is not None:
        eff_target = min(eff_target, max(0.0, float(remaining_daily_budget)))
    if remaining_track_cap_amount is not None:
        eff_target = min(eff_target, max(0.0, float(remaining_track_cap_amount)))
    eff_target = round(max(0.0, eff_target), 2)

    ordered_cands = [f for f in q_funds if int(f.get("tier") or 3) in allowed_tiers]
    # Preserve priority order within each tier (Tier 1 -> Tier 2 -> Tier 3)
    ordered_cands.sort(key=lambda x: int(x.get("tier") or 3))

    legs: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    remaining = eff_target

    for cand in ordered_cands:
        if remaining <= 0.009:
            break
        code = str(cand.get("code") or "")
        cfg_item = tier_cfg_by_code.get(code) or {}
        if not cand.get("open_for_buy"):
            continue
        limit = float(cand.get("daily_limit") or 0.0)
        min_buy = float(cand.get("min_buy") or cfg_item.get("min_buy") or 10.0)
        if limit <= 0 or limit < min_buy:
            continue

        alloc = round(min(remaining, limit), 2)
        if alloc < min_buy:
            continue

        if preflight_fn is not None:
            try:
                pf = preflight_fn(code, alloc) or {}
                b_max = float(pf.get("max_buy") or 0.0)
                if b_max > 0 and alloc > b_max:
                    alloc = round(b_max, 2)
                if alloc < min_buy:
                    skipped.append({"code": code, "reason": f"爱基金限额{b_max}低于起购{min_buy}"})
                    continue
            except Exception as exc:
                # If broker returned a lower limit error or rejected, try checking min_buy once to see max_buy
                retried = False
                if alloc > min_buy:
                    try:
                        pf_min = preflight_fn(code, min_buy) or {}
                        b_max = float(pf_min.get("max_buy") or 0.0)
                        if b_max >= min_buy:
                            alloc = round(min(remaining, b_max), 2)
                            if alloc >= min_buy:
                                preflight_fn(code, alloc)
                                retried = True
                    except Exception:
                        retried = False
                if not retried:
                    skipped.append({"code": code, "reason": str(exc)})
                    continue

        legs.append(
            {
                "code": code,
                "thscode": cand.get("thscode") or cfg_item.get("thscode") or f"{code}.OF",
                "name": cand.get("name") or cfg_item.get("name") or code,
                "short_name": cand.get("short_name") or cfg_item.get("short_name") or cand.get("name") or code,
                "tier": int(cand.get("tier") or cfg_item.get("tier") or 3),
                "tier_label": cand.get("tier_label") or cfg_item.get("tier_label") or "",
                "track_id": track_id,
                "track_name": track_name,
                "asset_class": "equity",
                "amount": alloc,
                "is_basket_leg": True,
                "parent_track_id": track_id,
            }
        )
        remaining = round(remaining - alloc, 2)

    actual_total = round(sum(float(x["amount"]) for x in legs), 2)
    meta = {
        "planned_target": round(float(target_amount), 2),
        "effective_target": eff_target,
        "actual_total": actual_total,
        "shortfall": round(max(0.0, eff_target - actual_total), 2),
        "core_avail": core_avail,
        "mode": mode,
        "leg_count": len(legs),
        "summary_text": format_basket_summary(legs),
        "skipped_funds": skipped,
    }
    return legs, meta


def plan_us_basket_sells(
    target_sell_amount: float,
    holdings_by_code: Dict[str, float],
    pool: Dict[str, Any],
    eligible_sell_by_code: Optional[Dict[str, float]] = None,
    fee_rates_by_code: Optional[Dict[str, float]] = None,
    min_sell_amount: float = 100.0,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Allocate US equity track rebalance sell across held sub-funds:
    - Priority: Tier 3 (highest mgmt fee first: 519981 -> 096001) -> Tier 2 -> Tier 1.
    - Automatically skips immature (<7d) lots via `eligible_sell_by_code`.
    """
    track = us_basket_track(pool) or {}
    track_name = str(track.get("track_name") or "美股宽基")
    tier_cfg_by_code = {str(t["code"]): dict(t) for t in (track.get("tiers") or [])}

    # Build priority-sorted held US funds: higher tier number first (3 -> 2 -> 1), then higher mgmt_fee_pct first
    held_items: List[Tuple[int, float, int, str, float]] = []
    order_idx = {str(t["code"]): idx for idx, t in enumerate(track.get("tiers") or [])}
    for raw_code, raw_val in (holdings_by_code or {}).items():
        code = str(raw_code).split(".")[0].strip()
        val = float(raw_val or 0.0)
        if val <= 0 or code not in tier_cfg_by_code:
            continue
        cfg = tier_cfg_by_code[code]
        tier_num = int(cfg.get("tier") or 3)
        mgmt_fee = float(cfg.get("mgmt_fee_pct") or 0.0)
        held_items.append((-tier_num, -mgmt_fee, order_idx.get(code, 999), code, val))

    held_items.sort()

    sell_legs: List[Dict[str, Any]] = []
    blocked_legs: List[Dict[str, Any]] = []
    remaining = round(max(0.0, float(target_sell_amount)), 2)

    for _, _, _, code, held_val in held_items:
        if remaining <= 0.009:
            break
        cfg = tier_cfg_by_code[code]
        thscode = cfg.get("thscode") or f"{code}.OF"
        if eligible_sell_by_code is not None and (code in eligible_sell_by_code or thscode in eligible_sell_by_code):
            avail = float(eligible_sell_by_code.get(code, eligible_sell_by_code.get(thscode, 0.0)))
        else:
            avail = held_val
        avail = round(max(0.0, min(held_val, avail)), 2)

        if avail < 1.0:
            blocked_legs.append(
                {
                    "code": code,
                    "thscode": thscode,
                    "name": cfg.get("name") or code,
                    "short_name": cfg.get("short_name") or code,
                    "tier": int(cfg.get("tier") or 3),
                    "held_value": round(held_val, 2),
                    "eligible_value": avail,
                    "reason": f"{cfg.get('short_name') or code} 满7天免惩罚费可用仅{avail:.2f}元，跳过",
                }
            )
            continue

        sell_amt = round(min(remaining, avail), 2)
        if sell_amt < 1.0:
            continue
        # If this is the only leg and below min_sell_amount, we still check aggregate below
        fee_rate = float((fee_rates_by_code or {}).get(code, (fee_rates_by_code or {}).get(thscode, 0.0)))
        est_fee = round(sell_amt * fee_rate, 2)
        sell_legs.append(
            {
                "code": code,
                "thscode": thscode,
                "name": cfg.get("name") or code,
                "short_name": cfg.get("short_name") or code,
                "track_id": "sp500",
                "track_name": track_name,
                "asset_class": "equity",
                "tier": int(cfg.get("tier") or 3),
                "tier_label": cfg.get("tier_label") or "",
                "sell_kind": "take_profit",
                "sell_amount": sell_amt,
                "est_fee_rate": round(fee_rate, 4),
                "est_fee": est_fee,
                "est_net_amount": round(max(0.0, sell_amt - est_fee), 2),
                "fee_guard_applied": avail < held_val,
                "reason": (
                    f"美股拼盘减仓优先卖出第{int(cfg.get('tier') or 3)}档 {cfg.get('short_name') or code} "
                    f"{sell_amt:.2f}元（仅卖满7天份额）"
                ),
            }
        )
        remaining = round(remaining - sell_amt, 2)

    total_planned = round(sum(float(x["sell_amount"]) for x in sell_legs), 2)
    if total_planned < float(min_sell_amount):
        if sell_legs:
            blocked_legs.append(
                {
                    "code": "050025",
                    "thscode": "050025.OF",
                    "track_name": track_name,
                    "eligible_value": total_planned,
                    "reason": f"美股拼盘满7天合计可卖仅{total_planned:.2f}元（低于{min_sell_amount:.0f}元起卖门槛），暂缓减仓",
                }
            )
        return [], blocked_legs

    return sell_legs, blocked_legs


def evaluate_us_tier3_cleanup(
    holdings_by_code: Dict[str, float],
    quota_monitor: Optional[Dict[str, Any]],
    pool: Dict[str, Any],
    eligible_sell_by_code: Optional[Dict[str, float]] = None,
    fee_rates_by_code: Optional[Dict[str, float]] = None,
    profit_pct_by_code: Optional[Dict[str, float]] = None,
    cap_threshold: float = 100.0,
    min_cleanup_yuan: float = 100.0,
) -> List[Dict[str, Any]]:
    """Identify high-fee Tier 3 US equal-weight holdings ready to swap back to Tier 1/2 once core quota reopens.

    Triggers an advisory cleanup hint only when:
    1. Tier 1+2 core daily quota >= cap_threshold (so replacement capacity actually exists);
    2. Tier 3 holding (e.g. 519981 1.3% / 096001 1.2%) has >= min_cleanup_yuan penalty-free (>=7d) shares;
    3. Either redemption fee is 0% (held >= 365d) OR realized profit % >= max(1.5%, 2.5x redemption fee rate).
    """
    if not quota_monitor or float(quota_monitor.get("core_avail") or 0.0) < float(cap_threshold):
        return []
    track = us_basket_track(pool) or {}
    tier3_items = [t for t in (track.get("tiers") or []) if int(t.get("tier") or 3) == 3]
    tier3_items.sort(key=lambda t: -float(t.get("mgmt_fee_pct") or 0.0))

    hints: List[Dict[str, Any]] = []
    core_avail = float(quota_monitor.get("core_avail") or 0.0)
    for t in tier3_items:
        code = str(t.get("code") or "").split(".")[0].strip()
        val = float((holdings_by_code or {}).get(code) or 0.0)
        if val < float(min_cleanup_yuan):
            continue
        elig = float((eligible_sell_by_code or {}).get(code, val))
        if elig < float(min_cleanup_yuan):
            continue
        fee_rate = float((fee_rates_by_code or {}).get(code, 0.005))
        profit_pct = (profit_pct_by_code or {}).get(code)
        min_profit_needed = max(1.5, fee_rate * 100.0 * 2.5)
        fee_free = fee_rate <= 1e-6
        profit_covered = profit_pct is not None and float(profit_pct) >= min_profit_needed
        if not (fee_free or profit_covered):
            continue
        mgmt_fee = float(t.get("mgmt_fee_pct") or 1.2)
        why = (
            "已满免赎回费期限"
            if fee_free
            else f"当前浮盈{float(profit_pct):+.2f}%已覆盖{fee_rate*100:.2f}%赎回费"
        )
        hints.append(
            {
                "code": code,
                "thscode": t.get("thscode") or f"{code}.OF",
                "short_name": t.get("short_name") or t.get("name") or code,
                "mgmt_fee_pct": mgmt_fee,
                "held_value": round(val, 2),
                "eligible_value": round(elig, 2),
                "est_fee_rate": round(fee_rate, 4),
                "profit_pct": round(float(profit_pct), 2) if profit_pct is not None else None,
                "core_avail": round(core_avail, 2),
                "reason": (
                    f"美股核心额度已放开至{core_avail:.0f}元，高费率兜底基 {t.get('short_name') or code}({code}, 管理费{mgmt_fee:.1f}%) "
                    f"{why}，可分批置换回第1/2档低费率核心美股"
                ),
            }
        )
    return hints
