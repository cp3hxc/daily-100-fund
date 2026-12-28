"""Incremental Fuyao market data client using Python standard library only."""

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.config import legacy_funds, load_local, primary_funds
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
    try:
        local_val = str(load_local().get("fuyao_api_key") or "").strip()
        if local_val:
            return local_val, "file:config/local.json"
    except Exception:
        pass
    return "", "missing"


def _ms_to_date(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0).strftime("%Y-%m-%d")


def _date_to_ms(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").timestamp() * 1000)


class FuyaoClient:
    provider_name = "fuyao"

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


class PublicFundClient:
    """Zero-key fallback data provider using public Eastmoney OTC fund NAV endpoints.

    Allows any user who clones the repo to run `init`, 3-year backtests, `run --dry-run`,
    and the full 8-card dashboard immediately without registering any API key.
    Equity tracks automatically evaluate via 60-day MA bias when PE-5Y is unavailable.
    """

    provider_name = "public_eastmoney"

    def __init__(self, timeout: int = 20):
        self.timeout = timeout
        self.key_source = "public:no-key"

    def is_trading_day(self, target_date: Optional[str] = None) -> bool:
        d_str = target_date or date.today().strftime("%Y-%m-%d")
        d = datetime.strptime(d_str, "%Y-%m-%d").date()
        return d.weekday() < 5

    def recent_trading_days(self, lookback_days: int = 15) -> List[str]:
        end_d = date.today()
        out = []
        for delta in range(lookback_days, -1, -1):
            d = end_d - timedelta(days=delta)
            if d.weekday() < 5:
                out.append(d.strftime("%Y-%m-%d"))
        return out

    def fetch_nav(self, thscode: str, nav_range: str = "fyear") -> List[Tuple[str, float]]:
        fund_code = thscode.split(".")[0].strip()
        url = f"https://fund.eastmoney.com/pingzhongdata/{fund_code}.js"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; daily-100-fund/1.0)"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")

        rows: List[Tuple[str, float]] = []
        m_ac = re.search(r"Data_ACWorthTrend\s*=\s*(\[\[.*?\]\]);", raw, re.S)
        if m_ac:
            for item in json.loads(m_ac.group(1)):
                if isinstance(item, list) and len(item) >= 2 and item[0] and item[1] is not None:
                    rows.append((_ms_to_date(int(item[0])), float(item[1])))
        else:
            m_nw = re.search(r"Data_netWorthTrend\s*=\s*(\[\{.*?\}\]);", raw, re.S)
            if m_nw:
                for item in json.loads(m_nw.group(1)):
                    if isinstance(item, dict) and item.get("x") and item.get("y") is not None:
                        rows.append((_ms_to_date(int(item["x"])), float(item["y"])))

        if nav_range == "fyear" and rows:
            cutoff = (date.today() - timedelta(days=365 * 5)).strftime("%Y-%m-%d")
            rows = [(d, v) for d, v in rows if d >= cutoff]
        return rows

    def fetch_indicators_range(
        self, thscode: str, start_date: str, end_date: str
    ) -> List[Tuple[str, Optional[float], Optional[float], Optional[float]]]:
        return []

    def fetch_index_snapshots(self, index_thscodes: List[str]) -> Dict[str, Dict[str, Any]]:
        return {}


def fetch_eastmoney_intraday_snapshots(
    secids: List[str],
    timeout: float = 6.0,
) -> Dict[str, Dict[str, Any]]:
    """Fetch real-time intraday snapshots for indices/ETFs via Eastmoney's batch quote API (zero-key)."""
    valid = [str(s).strip() for s in secids if s and str(s).strip()]
    if not valid:
        return {}
    unique_secids = list(dict.fromkeys(valid))
    by_code = {s.split(".", 1)[1]: s for s in unique_secids if "." in s}
    qs = urllib.parse.urlencode(
        {
            "fltt": "2",
            "secids": ",".join(unique_secids),
            "fields": "f12,f14,f2,f3",
        }
    )
    url = f"https://push2.eastmoney.com/api/qt/ulist.np/get?{qs}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Referer": "https://quote.eastmoney.com/",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return {}

    diff = ((payload or {}).get("data") or {}).get("diff") or []
    out: Dict[str, Dict[str, Any]] = {}
    for row in diff:
        if not isinstance(row, dict):
            continue
        code = str(row.get("f12") or "").strip()
        secid = by_code.get(code)
        if not secid:
            continue
        try:
            pct = float(row.get("f3"))
        except (TypeError, ValueError):
            continue
        try:
            last_price = float(row.get("f2"))
        except (TypeError, ValueError):
            last_price = None
        out[secid] = {
            "secid": secid,
            "code": code,
            "name": str(row.get("f14") or ""),
            "last_price": last_price,
            "price_change_ratio_pct": round(pct, 2),
            "source": "eastmoney",
        }
    return out


def fetch_dividend_spread_snapshot(
    index_code: str = "SH000922",
    timeout: float = 6.0,
) -> Optional[Dict[str, Any]]:
    """Fetch live CSI Dividend yield minus China 10Y Treasury yield (zero-key: DanJuan + Eastmoney).

    Returns None gracefully on network/parse error so strategy can fall back to Bias60 without blocking.
    """
    ua = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
    div_yield_pct: Optional[float] = None
    div_name = ""
    try:
        req_dj = urllib.request.Request(
            "https://danjuanfunds.com/djapi/index_eva/dj",
            headers={"User-Agent": ua, "Referer": "https://danjuanfunds.com/"},
        )
        with urllib.request.urlopen(req_dj, timeout=timeout) as resp:
            dj_data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        for it in ((dj_data or {}).get("data") or {}).get("items") or []:
            if str(it.get("index_code") or "").upper() == index_code.upper():
                raw_y = it.get("yeild")
                if raw_y is None:
                    raw_y = it.get("yield")
                if raw_y is not None:
                    y_val = float(raw_y)
                    div_yield_pct = round(y_val * 100.0 if y_val <= 1.0 else y_val, 2)
                    div_name = str(it.get("name") or "")
                break
    except Exception:
        div_yield_pct = None

    cgb10_yield_pct: Optional[float] = None
    cgb10_date = ""
    # Primary: Eastmoney ChinaBond 10Y Treasury Yield datacenter API (stable, zero-key)
    try:
        qs_dc = urllib.parse.urlencode(
            {
                "reportName": "RPTA_WEB_TREASURYYIELD",
                "columns": "SOLAR_DATE,EMM00166466",
                "sortColumns": "SOLAR_DATE",
                "sortTypes": "-1",
                "pageSize": "3",
            }
        )
        req_dc = urllib.request.Request(
            f"https://datacenter-web.eastmoney.com/api/data/v1/get?{qs_dc}",
            headers={"User-Agent": ua, "Referer": "https://data.eastmoney.com/"},
        )
        with urllib.request.urlopen(req_dc, timeout=timeout) as resp:
            dc_data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        rows_dc = ((dc_data or {}).get("result") or {}).get("data") or []
        for row in rows_dc:
            val = row.get("EMM00166466")
            if val is not None:
                cgb10_date = str(row.get("SOLAR_DATE") or "")[:10]
                cgb10_yield_pct = round(float(val), 2)
                break
    except Exception:
        cgb10_yield_pct = None

    # Fallback: Eastmoney CN10Y kline endpoint
    if cgb10_yield_pct is None:
        try:
            qs = urllib.parse.urlencode(
                {
                    "secid": "171.CN10Y",
                    "fields1": "f1,f2,f3",
                    "fields2": "f51,f52,f53",
                    "klt": "101",
                    "fqt": "0",
                    "lmt": "3",
                    "end": "20500101",
                }
            )
            req_bond = urllib.request.Request(
                f"https://push2his.eastmoney.com/api/qt/stock/kline/get?{qs}",
                headers={"User-Agent": ua, "Referer": "https://quote.eastmoney.com/"},
            )
            with urllib.request.urlopen(req_bond, timeout=timeout) as resp:
                em_data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            klines = ((em_data or {}).get("data") or {}).get("klines") or []
            if klines:
                parts = str(klines[-1]).split(",")
                if len(parts) >= 3:
                    cgb10_date = parts[0]
                    cgb10_yield_pct = round(float(parts[2]), 2)
        except Exception:
            cgb10_yield_pct = None

    if div_yield_pct is None or cgb10_yield_pct is None:
        return None
    return {
        "index_code": index_code.upper(),
        "index_name": div_name or "中证红利",
        "dividend_yield_pct": div_yield_pct,
        "cgb10y_yield_pct": cgb10_yield_pct,
        "cgb_date": cgb10_date,
        "spread_pct": round(div_yield_pct - cgb10_yield_pct, 2),
        "source": "danjuan+eastmoney",
    }


def create_data_client(prefer_fuyao: bool = True, timeout: int = 20):
    """Return FuyaoClient if an API key is configured; otherwise fall back to zero-key PublicFundClient."""
    if prefer_fuyao:
        key, _ = resolve_fuyao_key()
        if key:
            return FuyaoClient(api_key=key, timeout=timeout)
    return PublicFundClient(timeout=timeout)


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
    funds = primary_funds(pool) + legacy_funds(pool)
    today_d = date.today()
    today_str = today_d.strftime("%Y-%m-%d")
    default_start = (today_d - timedelta(days=365 * history_years)).strftime("%Y-%m-%d")

    closed_target = latest_closed_date or latest_closed_trading_day(client)
    has_indicators = getattr(client, "provider_name", "fuyao") == "fuyao"
    stats = {
        "provider": getattr(client, "provider_name", "fuyao"),
        "synced_funds": 0,
        "nav_rows_added": 0,
        "indicator_rows_added": 0,
        "skipped_up_to_date": 0,
    }

    jobs = []
    for f in funds:
        code = f["thscode"]
        use_pe = has_indicators and bool(f.get("has_pe5y", True))
        last_nav = store.latest_nav_date(code)
        last_ind = store.latest_indicator_date(code)

        nav_ready = bool(closed_target and last_nav and last_nav >= closed_target)
        ind_ready = (not use_pe) or bool(closed_target and last_ind and last_ind >= closed_target)
        if nav_ready and ind_ready:
            stats["skipped_up_to_date"] += 1
            stats["synced_funds"] += 1
            continue

        nav_range = _pick_nav_range(last_nav, today_str)
        ind_start = (
            ""
            if not use_pe
            else (
                default_start
                if not last_ind
                else (datetime.strptime(last_ind, "%Y-%m-%d") - timedelta(days=force_refresh_recent_days)).strftime(
                    "%Y-%m-%d"
                )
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
        ind_rows = client.fetch_indicators_range(code, ind_start, today_str) if (ind_start and ind_start <= today_str) else []
        return code, nav_rows, ind_rows

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(_fetch_one, j) for j in jobs]
        for fut in as_completed(futures):
            code, nav_rows, ind_rows = fut.result()
            stats["nav_rows_added"] += store.upsert_nav_rows(code, nav_rows)
            stats["indicator_rows_added"] += store.upsert_indicator_rows(code, ind_rows)
            stats["synced_funds"] += 1

    return stats
