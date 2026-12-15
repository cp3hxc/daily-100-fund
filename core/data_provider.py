"""Incremental Fuyao market data client using Python standard library only."""

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.config import primary_funds
from core.store import Store

FUYAO_BASE = "https://fuyao.aicubes.cn"


def _credentials_env_path() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", "")
        return Path(base) / "hithink-finance" / "credentials.env"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "hithink-finance" / "credentials.env"
    return Path.home() / ".config" / "hithink-finance" / "credentials.env"


def resolve_fuyao_key() -> Tuple[str, str]:
    """Resolve Fuyao API key without ever logging or copying the secret."""
    for env_name, src in (("FUYAO_API_KEY", "env:FUYAO_API_KEY"), ("HITHINK_FINANCE_API_KEY", "env:HITHINK_FINANCE_API_KEY")):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val, src
    env_file = _credentials_env_path()
    if env_file.is_file():
        try:
            for line in env_file.read_text(encoding="utf-8").splitlines():
                k, _, v = line.partition("=")
                if k.strip() == "HITHINK_FINANCE_API_KEY" and v.strip():
                    return v.strip(), f"file:{env_file.name}"
        except OSError:
            pass
    return "", "missing"


def _ms_to_date(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0).strftime("%Y-%m-%d")


def _date_to_ms(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").timestamp() * 1000)


class FuyaoClient:
    def __init__(self, api_key: Optional[str] = None, timeout: int = 20):
        resolved, source = resolve_fuyao_key()
        self.api_key = (api_key or resolved).strip()
        self.key_source = "arg" if api_key else source
        self.timeout = timeout
        if not self.api_key:
            raise RuntimeError(
                "未找到 Fuyao 数据凭证。请设置环境变量 FUYAO_API_KEY / HITHINK_FINANCE_API_KEY，"
                "或运行 hithink-finance / 策略授权完成登录。"
            )

    def get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        qs = ("?" + urllib.parse.urlencode(params, doseq=True)) if params else ""
        url = f"{FUYAO_BASE}{path}{qs}"
        req = urllib.request.Request(
            url,
            headers={
                "X-api-key": self.api_key,
                "User-Agent": "fund-230-agent/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        code = payload.get("code", 0)
        if code != 0:
            raise RuntimeError(f"Fuyao API error on {path}: code={code}, msg={payload.get('message')}")
        return payload.get("data") or {}

    def is_trading_day(self, target_date: Optional[str] = None) -> bool:
        d_str = target_date or date.today().strftime("%Y-%m-%d")
        ymd = d_str.replace("-", "")
        data = self.get(
            "/api/a-share/calendar/trading-days",
            {"start_date": ymd, "end_date": ymd},
        )
        items = data.get("item") or []
        return any(str(it.get("date")) == ymd for it in items)

    def recent_trading_days(self, lookback_days: int = 15) -> List[str]:
        end_d = date.today()
        start_d = end_d - timedelta(days=lookback_days)
        data = self.get(
            "/api/a-share/calendar/trading-days",
            {"start_date": start_d.strftime("%Y%m%d"), "end_date": end_d.strftime("%Y%m%d")},
        )
        out = []
        for it in data.get("item") or []:
            raw = str(it.get("date") or "")
            if len(raw) == 8:
                out.append(f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}")
        return sorted(out)

    def fetch_nav(self, thscode: str, nav_range: str = "fyear") -> List[Tuple[str, float]]:
        data = self.get(
            "/api/fund/performance/nav",
            {"thscode": thscode, "fund_type": "otc", "range": nav_range, "nav_type": "adj"},
        )
        rows = []
        for it in data.get("item") or []:
            t = it.get("nav_date")
            v = it.get("adj_nav") or it.get("unit_nav")
            if t and v is not None:
                rows.append((_ms_to_date(int(t)), float(v)))
        return rows

    def fetch_indicators_range(
        self, thscode: str, start_date: str, end_date: str
    ) -> List[Tuple[str, Optional[float], Optional[float], Optional[float]]]:
        """Fetch historical indicators in <= 2-year chunks as required by Fuyao."""
        start_ms = _date_to_ms(start_date)
        end_ms = _date_to_ms(end_date) + 86399 * 1000
        step_ms = 365 * 24 * 3600 * 1000 * 2
        cur = start_ms
        rows = []
        while cur <= end_ms:
            nxt = min(cur + step_ms, end_ms)
            data = self.get(
                "/api/fund/performance/indicators-historical",
                {"thscode": thscode, "fund_type": "otc", "start": cur, "end": nxt},
            )
            for it in data.get("item") or []:
                t = it.get("date_ms")
                if not t:
                    continue
                rows.append(
                    (
                        _ms_to_date(int(t)),
                        it.get("track_index_pe_ttm_five_year_percentile"),
                        it.get("rsi_pct"),
                        it.get("donchian_channel"),
                    )
                )
            cur = nxt + 86400 * 1000
        return rows

    def fetch_index_snapshots(self, index_thscodes: List[str]) -> Dict[str, Dict[str, Any]]:
        valid = [c for c in index_thscodes if c]
        if not valid:
            return {}
        data = self.get("/api/a-share-index/prices/snapshot", {"thscodes": ",".join(valid)})
        return {it["thscode"]: it for it in (data.get("item") or []) if it.get("thscode")}


def _pick_nav_range(last_date: Optional[str], today_str: str) -> Optional[str]:
    if not last_date:
        return "fyear"
    days_gap = (datetime.strptime(today_str, "%Y-%m-%d") - datetime.strptime(last_date, "%Y-%m-%d")).days
    if days_gap <= 0:
        return None
    if days_gap <= 25:
        return "month"
    if days_gap <= 80:
        return "tmonth"
    if days_gap <= 350:
        return "year"
    return "fyear"


def latest_closed_trading_day(client: FuyaoClient, today_dt: Optional[datetime] = None) -> Optional[str]:
    """Return latest trading day whose OTC NAV should already be published (cutoff ~15:30)."""
    now = today_dt or datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    try:
        days = client.recent_trading_days(lookback_days=14)
    except Exception:
        return None
    if not days:
        return None
    if days[-1] == today_str and now.hour * 60 + now.minute < 15 * 60 + 30:
        return days[-2] if len(days) >= 2 else None
    return days[-1]


def sync_incremental(
    client: FuyaoClient,
    pool: Dict[str, Any],
    store: Store,
    history_years: int = 4,
    force_refresh_recent_days: int = 2,
    latest_closed_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Incrementally sync NAV and valuation indicators per fund, skipping up-to-date funds and fetching concurrently."""
    funds = primary_funds(pool)
    today_d = date.today()
    today_str = today_d.strftime("%Y-%m-%d")
    default_start = (today_d - timedelta(days=365 * history_years)).strftime("%Y-%m-%d")

    closed_target = latest_closed_date or latest_closed_trading_day(client)
    stats = {"synced_funds": 0, "nav_rows_added": 0, "indicator_rows_added": 0, "skipped_up_to_date": 0}

    jobs = []
    for f in funds:
        code = f["thscode"]
        last_nav = store.latest_nav_date(code)
        last_ind = store.latest_indicator_date(code)

        if closed_target and last_nav and last_ind and last_nav >= closed_target and last_ind >= closed_target:
            stats["skipped_up_to_date"] += 1
            stats["synced_funds"] += 1
            continue

        nav_range = _pick_nav_range(last_nav, today_str)
        ind_start = (
            default_start
            if not last_ind
            else (datetime.strptime(last_ind, "%Y-%m-%d") - timedelta(days=force_refresh_recent_days)).strftime(
                "%Y-%m-%d"
            )
        )
        jobs.append((code, last_nav, nav_range, ind_start))

    if not jobs:
        return stats

    def _fetch_one(job):
        code, last_nav, nav_range, ind_start = job
        nav_rows: List[Tuple[str, float]] = []
        if nav_range:
            nav_rows = client.fetch_nav(code, nav_range=nav_range)
            if last_nav:
                cutoff = (datetime.strptime(last_nav, "%Y-%m-%d") - timedelta(days=force_refresh_recent_days)).strftime(
                    "%Y-%m-%d"
                )
                nav_rows = [(d, v) for d, v in nav_rows if d >= cutoff]
        ind_rows = client.fetch_indicators_range(code, ind_start, today_str) if ind_start <= today_str else []
        return code, nav_rows, ind_rows

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(_fetch_one, j) for j in jobs]
        for fut in as_completed(futures):
            code, nav_rows, ind_rows = fut.result()
            stats["nav_rows_added"] += store.upsert_nav_rows(code, nav_rows)
            stats["indicator_rows_added"] += store.upsert_indicator_rows(code, ind_rows)
            stats["synced_funds"] += 1

    return stats
