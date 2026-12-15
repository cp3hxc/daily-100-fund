"""SQLite persistence layer for incremental market data, orders, snapshots, and backtest cache."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS nav_cache (
    thscode TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    adj_nav REAL NOT NULL,
    PRIMARY KEY (thscode, trade_date)
);

CREATE TABLE IF NOT EXISTS indicator_cache (
    thscode TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    pe5y REAL,
    rsi_pct REAL,
    donchian REAL,
    PRIMARY KEY (thscode, trade_date)
);

CREATE TABLE IF NOT EXISTS daily_decisions (
    trade_date TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    action_summary TEXT NOT NULL,
    total_buy_amount REAL NOT NULL,
    decision_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_date TEXT NOT NULL,
    fund_code TEXT NOT NULL,
    fund_name TEXT NOT NULL,
    side TEXT NOT NULL,
    amount REAL NOT NULL,
    status TEXT NOT NULL,
    order_id TEXT,
    raw_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS live_curve (
    trade_date TEXT PRIMARY KEY,
    invested_cum REAL NOT NULL,
    portfolio_value REAL NOT NULL,
    return_pct REAL NOT NULL,
    bench_hs300_value REAL NOT NULL,
    bench_hs300_return_pct REAL NOT NULL,
    bench_eq_value REAL NOT NULL,
    bench_eq_return_pct REAL NOT NULL,
    bench_hs300_shares REAL NOT NULL,
    bench_eq_shares_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS backtest_cache (
    cfg_hash TEXT PRIMARY KEY,
    as_of_date TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    series_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class Store:
    """Thin SQLite repository supporting incremental reads and writes."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA_SQL)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def latest_nav_date(self, thscode: str) -> Optional[str]:
        row = self.conn.execute(
            "SELECT MAX(trade_date) AS d FROM nav_cache WHERE thscode = ?", (thscode,)
        ).fetchone()
        return row["d"] if row and row["d"] else None

    def latest_indicator_date(self, thscode: str) -> Optional[str]:
        row = self.conn.execute(
            "SELECT MAX(trade_date) AS d FROM indicator_cache WHERE thscode = ?", (thscode,)
        ).fetchone()
        return row["d"] if row and row["d"] else None

    def upsert_nav_rows(self, thscode: str, rows: List[Tuple[str, float]]) -> int:
        if not rows:
            return 0
        self.conn.executemany(
            "INSERT OR REPLACE INTO nav_cache (thscode, trade_date, adj_nav) VALUES (?, ?, ?)",
            [(thscode, d, v) for d, v in rows],
        )
        self.conn.commit()
        return len(rows)

    def upsert_indicator_rows(
        self, thscode: str, rows: List[Tuple[str, Optional[float], Optional[float], Optional[float]]]
    ) -> int:
        if not rows:
            return 0
        self.conn.executemany(
            """
            INSERT OR REPLACE INTO indicator_cache (thscode, trade_date, pe5y, rsi_pct, donchian)
            VALUES (?, ?, ?, ?, ?)
            """,
            [(thscode, d, pe, rsi, don) for d, pe, rsi, don in rows],
        )
        self.conn.commit()
        return len(rows)

    def load_nav_series(self, thscode: str) -> Dict[str, float]:
        rows = self.conn.execute(
            "SELECT trade_date, adj_nav FROM nav_cache WHERE thscode = ? ORDER BY trade_date ASC",
            (thscode,),
        ).fetchall()
        return {r["trade_date"]: float(r["adj_nav"]) for r in rows}

    def load_pe5y_series(self, thscode: str) -> Dict[str, float]:
        rows = self.conn.execute(
            """
            SELECT trade_date, pe5y FROM indicator_cache
            WHERE thscode = ? AND pe5y IS NOT NULL ORDER BY trade_date ASC
            """,
            (thscode,),
        ).fetchall()
        return {r["trade_date"]: float(r["pe5y"]) for r in rows}

    def get_backtest_cache(self, cfg_hash: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "SELECT as_of_date, summary_json, series_json, updated_at FROM backtest_cache WHERE cfg_hash = ?",
            (cfg_hash,),
        ).fetchone()
        if not row:
            return None
        return {
            "cfg_hash": cfg_hash,
            "as_of_date": row["as_of_date"],
            "summary": json.loads(row["summary_json"]),
            "series": json.loads(row["series_json"]),
            "updated_at": row["updated_at"],
        }

    def save_backtest_cache(
        self, cfg_hash: str, as_of_date: str, summary: Dict[str, Any], series: List[Dict[str, Any]]
    ) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        self.conn.execute(
            """
            INSERT OR REPLACE INTO backtest_cache (cfg_hash, as_of_date, summary_json, series_json, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                cfg_hash,
                as_of_date,
                json.dumps(summary, ensure_ascii=False),
                json.dumps(series, ensure_ascii=False),
                now,
            ),
        )
        self.conn.commit()

    def save_decision(
        self, trade_date: str, mode: str, summary: str, total_buy: float, decision: Dict[str, Any]
    ) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        self.conn.execute(
            """
            INSERT OR REPLACE INTO daily_decisions
            (trade_date, mode, action_summary, total_buy_amount, decision_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (trade_date, mode, summary, total_buy, json.dumps(decision, ensure_ascii=False), now),
        )
        self.conn.commit()

    def list_decisions(self, limit: int = 30) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT trade_date, mode, action_summary, total_buy_amount, decision_json, created_at "
            "FROM daily_decisions ORDER BY trade_date DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            d = json.loads(r["decision_json"])
            d["_meta"] = {
                "mode": r["mode"],
                "action_summary": r["action_summary"],
                "total_buy_amount": r["total_buy_amount"],
                "created_at": r["created_at"],
            }
            out.append(d)
        return out

    def record_order(
        self,
        trade_date: str,
        fund_code: str,
        fund_name: str,
        side: str,
        amount: float,
        status: str,
        order_id: str = "",
        raw_obj: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        self.conn.execute(
            """
            INSERT INTO orders (trade_date, fund_code, fund_name, side, amount, status, order_id, raw_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trade_date,
                fund_code,
                fund_name,
                side,
                amount,
                status,
                order_id,
                json.dumps(raw_obj or {}, ensure_ascii=False),
                now,
            ),
        )
        self.conn.commit()

    def list_orders(self, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT trade_date, fund_code, fund_name, side, amount, status, order_id, created_at "
            "FROM orders ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def list_pending_orders(self, limit: int = 100) -> List[Dict[str, Any]]:
        """List non-terminal live orders that still have an external order_id."""
        rows = self.conn.execute(
            """
            SELECT id, trade_date, fund_code, fund_name, side, amount, status, order_id, created_at
            FROM orders
            WHERE COALESCE(order_id, '') != ''
              AND UPPER(COALESCE(status, '')) NOT IN ('FAILED', 'CONFIRMED', 'DRY_RUN_READY')
              AND status NOT LIKE '%确认成功%'
              AND status NOT LIKE '%撤单%'
              AND status NOT LIKE '%失败%'
            ORDER BY id ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def update_order_status(self, order_id: str, status: str) -> None:
        """Update status for an order identified by external order_id."""
        if not order_id:
            return
        self.conn.execute(
            "UPDATE orders SET status = ? WHERE order_id = ?",
            (status, order_id),
        )
        self.conn.commit()

    def last_rebalance_dates(self) -> Dict[str, str]:
        rows = self.conn.execute(
            "SELECT fund_code, MAX(trade_date) AS d FROM orders WHERE side = 'SELL' AND status != 'FAILED' GROUP BY fund_code"
        ).fetchall()
        return {r["fund_code"]: r["d"] for r in rows if r["d"]}

    def get_latest_live_curve_point(self) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM live_curve ORDER BY trade_date DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None

    def upsert_live_curve_point(self, pt: Dict[str, Any]) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        self.conn.execute(
            """
            INSERT OR REPLACE INTO live_curve (
                trade_date, invested_cum, portfolio_value, return_pct,
                bench_hs300_value, bench_hs300_return_pct,
                bench_eq_value, bench_eq_return_pct,
                bench_hs300_shares, bench_eq_shares_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pt["trade_date"],
                pt["invested_cum"],
                pt["portfolio_value"],
                pt["return_pct"],
                pt["bench_hs300_value"],
                pt["bench_hs300_return_pct"],
                pt["bench_eq_value"],
                pt["bench_eq_return_pct"],
                pt["bench_hs300_shares"],
                json.dumps(pt["bench_eq_shares"], ensure_ascii=False),
                now,
            ),
        )
        self.conn.commit()

    def load_live_curve(self) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT trade_date, invested_cum, portfolio_value, return_pct, "
            "bench_hs300_value, bench_hs300_return_pct, bench_eq_value, bench_eq_return_pct "
            "FROM live_curve ORDER BY trade_date ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    def set_meta(self, key: str, value: Any) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        self.conn.execute(
            "INSERT OR REPLACE INTO meta_state (key, value, updated_at) VALUES (?, ?, ?)",
            (key, json.dumps(value, ensure_ascii=False), now),
        )
        self.conn.commit()

    def get_meta(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute("SELECT value FROM meta_state WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        return json.loads(row["value"])
