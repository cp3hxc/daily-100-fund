"""Unit tests for strategy rules, incremental store caching, and benchmark math."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.benchmark import append_live_benchmark_point, run_or_load_backtest
from core.broker_ths import _parse_holding_item
from core.config import load_pool, load_strategy, primary_funds
from core.dashboard_builder import (
    _compute_market_pulse,
    _compute_returns_summary,
    _short_fund_name,
    build_and_write_outputs,
)
from core.store import Store
from core.strategy import compute_fund_metrics, evaluate_day


class StrategyAndCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pool = load_pool()
        self.cfg = load_strategy()
        self.funds = primary_funds(self.pool)

    def _base_metrics(self, pe=60.0, bias=1.0):
        out = {}
        for f in self.funds:
            out[f["thscode"]] = {
                "last_nav": 1.0,
                "est_nav": 1.0,
                "ma60": 1.0,
                "bias60_pct": bias,
                "pe5y": pe if f["asset_class"] == "equity" else None,
                "intraday_pct": 0.0,
            }
        return out

    def test_buys_up_to_3_funds_when_deep_cheap_and_low_defense(self):
        m = self._base_metrics(pe=65.0, bias=0.5)
        m["011614.OF"]["bias60_pct"] = -9.0
        m["110026.OF"]["pe5y"] = 30.0
        dec = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec["daily_buy_count"], 3)
        self.assertEqual(dec["daily_new_cash"], 300.0)
        codes = [b["code"] for b in dec["buys"]]
        self.assertIn("011614", codes)
        self.assertIn("110026", codes)

    def test_skips_when_all_assets_expensive_or_chasing(self):
        m = self._base_metrics(pe=78.0, bias=6.5)
        dec = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value={f["thscode"]: 500.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec["daily_buy_count"], 0)
        self.assertEqual(dec["daily_new_cash"], 0.0)
        self.assertIn("观望", dec["headline"])

    def test_rebalance_sell_and_cooldown(self):
        m = self._base_metrics(pe=30.0, bias=2.5)
        m["460300.OF"]["pe5y"] = 82.0
        holdings = {f["thscode"]: 1000.0 for f in self.funds}
        holdings["460300.OF"] = 2000.0

        dec_trigger = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 20 for f in self.funds},
            pending_rebal_cash=250.0,
            cfg=self.cfg,
        )
        self.assertEqual(len(dec_trigger["sells"]), 1)
        self.assertEqual(dec_trigger["sells"][0]["code"], "460300")
        self.assertEqual(dec_trigger["sells"][0]["sell_amount"], 400.0)
        self.assertEqual(dec_trigger["rebalance_cash_used"], 200.0)

        # Cooldown < 15 days blocks sell
        dec_cool = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={"460300.OF": 5},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(len(dec_cool["sells"]), 0)

    def test_incremental_store_and_backtest_cache(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.db"
            with Store(db_path) as store:
                dates = [f"2026-01-{d:02d}" for d in range(1, 29)] + [f"2026-02-{d:02d}" for d in range(1, 29)] + [
                    f"2026-03-{d:02d}" for d in range(1, 20)
                ]
                for idx_f, f in enumerate(self.funds):
                    nav_rows = [(d, 1.0 + 0.001 * i + 0.01 * idx_f) for i, d in enumerate(dates)]
                    ind_rows = [(d, 25.0 if f["asset_class"] == "equity" else None, 40.0, 0.0) for d in dates]
                    store.upsert_nav_rows(f["thscode"], nav_rows)
                    store.upsert_indicator_rows(f["thscode"], ind_rows)

                bt1 = run_or_load_backtest(store, self.pool, self.cfg)
                self.assertTrue(bt1["series"])
                # Cache hit on same as_of_date
                bt2 = run_or_load_backtest(store, self.pool, self.cfg)
                self.assertEqual(bt1["cfg_hash"], bt2["cfg_hash"])
                self.assertEqual(bt1["summary"], bt2["summary"])

                pt = append_live_benchmark_point(
                    store=store,
                    pool=self.pool,
                    trade_date=dates[-1],
                    daily_new_cash=200.0,
                    real_portfolio_value=210.0,
                    real_invested_cum=200.0,
                )
                self.assertEqual(pt["return_pct"], 5.0)
                self.assertEqual(len(store.load_live_curve()), 1)

    def test_dashboard_metrics_helpers_and_cli_import(self):
        import workflows.cli as cli_mod

        self.assertTrue(callable(cli_mod.cmd_daily))
        self.assertEqual(_short_fund_name("011614", "工银瑞信上证科创板50成份ETF联接A"), "工银瑞信科创50")
        pulse = _compute_market_pulse(
            [{"asset_class": "equity", "pe5y": 20.0, "status_label": "很便宜"}],
            "2026-12-14",
        )
        self.assertEqual(pulse["equity_avg_pe5y"], 20.0)
        self.assertEqual(pulse["weekday_cn"], "周一")
        rs = _compute_returns_summary(
            [
                {
                    "trade_date": "2026-12-14",
                    "invested_cum": 300.0,
                    "portfolio_value": 309.0,
                    "return_pct": 3.0,
                    "bench_hs300_return_pct": 1.0,
                    "bench_eq_return_pct": 1.5,
                }
            ],
            [{"code": "011614", "short_name": "工银瑞信科创50", "profit": 9.0, "profit_pct": 3.0, "market_value": 309.0}],
            9.0,
            3.0,
        )
        self.assertTrue(rs["has_data"])
        self.assertEqual(rs["daily_profit"], 9.0)
        self.assertEqual(rs["alpha_vs_hs300_pct"], 2.0)

    def test_pending_orders_and_cross_day_in_transit_dashboard(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            db_path = td_path / "test_orders.db"
            with Store(db_path) as store:
                store.record_order("2026-12-14", "011614", "工银科创50", "BUY", 100.0, "已受理，待基金公司确认", "oid-1")
                store.record_order("2026-12-14", "110026", "易方达创业板", "BUY", 100.0, "已受理，待基金公司确认", "oid-2")
                store.record_order("2026-12-14", "002610", "博时黄金", "BUY", 100.0, "基金公司确认成功", "oid-3")
                store.record_order("2026-12-14", "460300", "沪深300", "BUY", 100.0, "已撤单", "oid-4")
                store.record_order("2026-12-14", "001052", "中证500", "BUY", 100.0, "订单失败：余额不足", "oid-5")
                store.record_order("2026-12-15", "110026", "易方达创业板", "BUY", 100.0, "订单处理中", "oid-6")
                store.record_order("2026-12-15", "002610", "博时黄金", "BUY", 100.0, "DRY_RUN_READY", "oid-7")

                pending = store.list_pending_orders()
                self.assertEqual([o["order_id"] for o in pending], ["oid-1", "oid-2", "oid-6"])

                store.update_order_status("oid-2", "基金公司确认成功")
                pending_after = store.list_pending_orders()
                self.assertEqual([o["order_id"] for o in pending_after], ["oid-1", "oid-6"])

                with mock.patch("core.dashboard_builder.DATA_DIR", td_path):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        live_holdings=[],
                        mode="live",
                    )
                dash = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                self.assertEqual(dash["kpis"]["confirmed_invested"], 200.0)
                self.assertEqual(dash["kpis"]["in_transit_amount"], 200.0)
                self.assertEqual(dash["kpis"]["total_invested"], 400.0)
                self.assertEqual(dash["kpis"]["live_order_count"], 4)
                self.assertEqual(len(dash["allocation"]["in_transit_orders"]), 2)
                self.assertEqual(
                    {o["trade_date"] for o in dash["allocation"]["in_transit_orders"]},
                    {"2026-12-14", "2026-12-15"},
                )

    def test_holding_split_and_no_double_counting(self):
        gold = _parse_holding_item(
            {
                "shareValue": 100.01,
                "buyAmount": 100.0,
                "totalAmount": 200.01,
                "holdVol": 38.56,
                "holdIncome": 0.0,
                "holdIncomeRate": 0.0,
            },
            "002610",
            "博时黄金ETF联接A",
        )
        self.assertEqual(gold["market_value"], 100.01)
        self.assertEqual(gold["in_transit_buy"], 100.0)
        self.assertEqual(gold["total_amount"], 200.01)

        cyb = _parse_holding_item(
            {"shareValue": 0.0, "buyAmount": 200.0, "totalAmount": 200.0, "holdVol": 0.0},
            "110026",
            "易方达创业板ETF联接A",
        )
        self.assertEqual(cyb["market_value"], 0.0)
        self.assertEqual(cyb["in_transit_buy"], 200.0)
        self.assertEqual(cyb["total_amount"], 200.0)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            with Store(td_path / "test_dedup.db") as store:
                store.record_order("2026-12-14", "011614", "工银科创50", "BUY", 100.0, "已受理，待基金公司确认", "o-1")
                store.record_order("2026-12-14", "110026", "易方达创业板", "BUY", 100.0, "已受理，待基金公司确认", "o-2")
                store.record_order("2026-12-14", "002610", "博时黄金", "BUY", 100.0, "基金公司确认成功", "o-3")
                store.record_order("2026-12-15", "110026", "易方达创业板", "BUY", 100.0, "已受理，待基金公司确认", "o-4")
                store.record_order("2026-12-15", "002610", "博时黄金", "BUY", 100.0, "已受理，待基金公司确认", "o-5")

                with mock.patch("core.dashboard_builder.DATA_DIR", td_path):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        live_holdings=[gold, cyb],
                        mode="live",
                    )
                dash = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                self.assertEqual(len(dash["holdings"]), 1)
                self.assertEqual(dash["holdings"][0]["code"], "002610")
                self.assertEqual(dash["kpis"]["confirmed_invested"], 100.0)
                self.assertEqual(dash["kpis"]["in_transit_amount"], 400.0)
                self.assertEqual(dash["kpis"]["total_invested"], 500.0)
                self.assertEqual(dash["kpis"]["total_assets"], 500.01)

    def test_invested_sell_deduction_and_no_order_fallback(self):
        gold = _parse_holding_item(
            {"shareValue": 105.0, "buyAmount": 0.0, "totalAmount": 105.0, "holdVol": 40.0, "holdIncome": 5.0},
            "002610",
            "博时黄金ETF联接A",
        )
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Case 1: No valid live orders -> falls back to (total_mv - total_profit)
            with Store(td_path / "fallback.db") as store:
                store.record_order("2026-12-14", "002610", "博时黄金", "BUY", 100.0, "DRY_RUN_READY", "d-1")
                store.record_order("2026-12-14", "002610", "博时黄金", "BUY", 100.0, "订单失败：余额不足", "d-2")
                with mock.patch("core.dashboard_builder.DATA_DIR", td_path):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        live_holdings=[gold],
                        mode="live",
                    )
                dash_fb = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                self.assertEqual(dash_fb["kpis"]["confirmed_invested"], 100.0)
                self.assertEqual(dash_fb["kpis"]["total_invested"], 100.0)
                self.assertEqual(dash_fb["kpis"]["live_order_count"], 0)

            # Case 2: Confirmed BUY minus confirmed SELL gives net invested
            with Store(td_path / "net_sell.db") as store:
                store.record_order("2026-12-14", "011614", "工银科创50", "BUY", 500.0, "基金公司确认成功", "s-1")
                store.record_order("2026-12-15", "011614", "工银科创50", "SELL", 100.0, "基金公司确认成功", "s-2")
                store.record_order("2026-12-15", "002610", "博时黄金", "BUY", 100.0, "已受理，待基金公司确认", "s-3")
                with mock.patch("core.dashboard_builder.DATA_DIR", td_path):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        live_holdings=[gold],
                        mode="live",
                    )
                dash_net = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                self.assertEqual(dash_net["kpis"]["confirmed_invested"], 400.0)
                self.assertEqual(dash_net["kpis"]["in_transit_amount"], 100.0)
                self.assertEqual(dash_net["kpis"]["total_invested"], 500.0)

    def test_kc50_uses_bias60_instead_of_pe5y(self):
        dates = [f"2026-01-{d:02d}" for d in range(1, 31)] + [f"2026-02-{d:02d}" for d in range(1, 29)] + [
            f"2026-03-{d:02d}" for d in range(1, 15)
        ]
        nav_s = {d: 1.0 for d in dates}
        pe_s = {d: 0.2 for d in dates}
        m_kc = compute_fund_metrics(nav_s, pe_s, dates, dates[-1], ma_window=60, use_pe5y=False)
        self.assertIsNotNone(m_kc)
        self.assertIsNone(m_kc["pe5y"])

        # Case 1: bias60 = -2.0% -> 中等, NOT bought even if pe5y is 0.2
        m_mid = self._base_metrics(pe=65.0, bias=0.5)
        m_mid["011614.OF"]["pe5y"] = 0.2
        m_mid["011614.OF"]["bias60_pct"] = -2.0
        dec_mid = evaluate_day(
            trade_date="2026-12-15",
            funds=self.funds,
            metrics_by_code=m_mid,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        kc_board_mid = next(r for r in dec_mid["board"] if r["code"] == "011614")
        self.assertIsNone(kc_board_mid["pe5y"])
        self.assertEqual(kc_board_mid["valuation_mode"], "bias60")
        self.assertEqual(kc_board_mid["status_label"], "中等")
        self.assertNotIn("011614", [b["code"] for b in dec_mid["buys"]])

        # Case 2: bias60 = -7.0% -> 很便宜, bought with 60-day bias reason
        m_cheap = self._base_metrics(pe=65.0, bias=0.5)
        m_cheap["011614.OF"]["pe5y"] = None
        m_cheap["011614.OF"]["bias60_pct"] = -7.0
        dec_cheap = evaluate_day(
            trade_date="2026-12-15",
            funds=self.funds,
            metrics_by_code=m_cheap,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        kc_board_cheap = next(r for r in dec_cheap["board"] if r["code"] == "011614")
        self.assertEqual(kc_board_cheap["status_label"], "很便宜")
        kc_buy = next(b for b in dec_cheap["buys"] if b["code"] == "011614")
        self.assertIn("60日均线偏离-7.00%", kc_buy["reason"])

        # Case 3: bias60 = +11.0% and holding >= 1000 -> triggers 20% trim sell
        m_high = self._base_metrics(pe=60.0, bias=0.5)
        m_high["011614.OF"]["pe5y"] = None
        m_high["011614.OF"]["bias60_pct"] = 11.0
        holdings = {f["thscode"]: 500.0 for f in self.funds}
        holdings["011614.OF"] = 1500.0
        dec_high = evaluate_day(
            trade_date="2026-12-15",
            funds=self.funds,
            metrics_by_code=m_high,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 20 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(len(dec_high["sells"]), 1)
        self.assertEqual(dec_high["sells"][0]["code"], "011614")
        self.assertEqual(dec_high["sells"][0]["sell_amount"], 300.0)
        self.assertIn("60日均线偏离升至+11.0%", dec_high["sells"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
