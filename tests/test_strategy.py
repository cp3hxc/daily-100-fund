"""Unit tests for strategy rules, incremental store caching, and benchmark math."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.benchmark import append_live_benchmark_point, run_or_load_backtest
from core.broker_ths import (
    BrokerError,
    PartialExecutionError,
    _parse_holding_item,
    fetch_subaccount_holdings,
    preflight_buy_check,
    preflight_sell_check,
    resolve_buy_orders_with_backups,
    submit_live_buys,
    submit_live_sells,
)
from core.config import load_pool, load_strategy, primary_funds
from core.fees import calc_fifo_redemption, parse_broker_hold_lots, parse_broker_step_rates
from core.dashboard_builder import (
    _build_calendar_days,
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

    def test_buys_respect_300_cap_and_multipliers(self):
        # Case 1: Deep cheap kc50 (-9% -> 2.0x = 200) + cheap cyb (PE 30% -> 1.5x truncated to 100 under 300 cap)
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
        self.assertEqual(dec["daily_buy_count"], 2)
        self.assertEqual(dec["daily_new_cash"], 300.0)
        by_code = {b["code"]: b for b in dec["buys"]}
        self.assertEqual(by_code["011614"]["amount"], 200.0)
        self.assertEqual(by_code["011614"]["multiplier"], 2.0)
        self.assertEqual(by_code["110026"]["amount"], 100.0)

        # Case 2: Mild cheap equity (1.0x=100) + low defense -> buys equity 100 + defense 100 = 200
        m2 = self._base_metrics(pe=65.0, bias=0.5)
        m2["110026.OF"]["pe5y"] = 42.0
        dec2 = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m2,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec2["daily_buy_count"], 2)
        self.assertEqual(dec2["daily_new_cash"], 200.0)
        self.assertIn("110026", [b["code"] for b in dec2["buys"]])

    def test_piggybank_save_when_all_expensive_and_skip_when_full(self):
        m = self._base_metrics(pe=78.0, bias=6.5)
        # Holdings: equity+defensive high, short_bond = 0 (< 30% cap) -> saves 100 RMB into short_bond piggybank
        holdings = {f["thscode"]: 500.0 for f in self.funds}
        holdings["070009.OF"] = 0.0
        dec_save = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec_save["daily_buy_count"], 1)
        self.assertEqual(dec_save["daily_new_cash"], 100.0)
        self.assertEqual(dec_save["buys"][0]["code"], "070009")
        self.assertTrue(dec_save["buys"][0]["is_piggybank"])
        self.assertIn("存钱罐", dec_save["headline"])

        # When short_bond already >= 30% weight -> 0 RMB skip
        holdings_full = {f["thscode"]: 500.0 for f in self.funds}
        holdings_full["070009.OF"] = 3000.0  # > 30%
        dec_skip = evaluate_day(
            trade_date="2026-12-11",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings_full,
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec_skip["daily_buy_count"], 0)
        self.assertEqual(dec_skip["daily_new_cash"], 0.0)
        self.assertIn("观望", dec_skip["headline"])

    def test_rebalance_sell_and_cooldown(self):
        m = self._base_metrics(pe=30.0, bias=2.5)
        m["460300.OF"]["pe5y"] = 82.0
        holdings = {f["thscode"]: 1000.0 for f in self.funds}
        holdings["460300.OF"] = 2000.0
        holdings["070009.OF"] = 0.0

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

    def test_fifo_redemption_fee_guard_and_tiers(self):
        tiers = [
            {"min_days": 0, "max_days": 7, "rate": 0.015},
            {"min_days": 7, "max_days": 30, "rate": 0.005},
            {"min_days": 30, "max_days": 180, "rate": 0.001},
            {"min_days": 180, "max_days": None, "rate": 0.0},
        ]
        lots = [
            {"age_days": 3, "shares": 500.0},
            {"age_days": 20, "shares": 100.0},
            {"age_days": 90, "shares": 200.0},
        ]
        # Target 250 RMB at NAV=1.0: FIFO consumes 90d lot (200*0.1%=0.2) + 20d lot (50*0.5%=0.25) -> 0.45 fee
        res = calc_fifo_redemption(lots, target_amount=250.0, nav=1.0, redeem_tiers=tiers, min_hold_days=7, min_sell_amount=100.0)
        self.assertTrue(res["can_sell"])
        self.assertEqual(res["gross_amount"], 250.0)
        self.assertEqual(res["fee_amount"], 0.45)
        self.assertEqual(res["net_amount"], 249.55)
        self.assertEqual(res["penalty_protected_shares"], 500.0)

        # When only <7d lots exist, sell is blocked to prevent 1.5% penalty fee
        immature = calc_fifo_redemption([{"age_days": 4, "shares": 1200.0}], target_amount=240.0, nav=1.0, redeem_tiers=tiers)
        self.assertFalse(immature["can_sell"])
        self.assertIn("避免1.5%", immature["blocked_reason"])

    def test_strategy_fee_guard_blocks_immature_sell_and_caps_eligible_sell(self):
        m_high = self._base_metrics(pe=82.0, bias=4.0)
        holdings = {f["thscode"]: 500.0 for f in self.funds}
        holdings["460300.OF"] = 1500.0  # raw 20% = 300.0

        # Blocked when eligible >=7d is < 100 RMB
        dec_block = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m_high,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 20 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            eligible_sell_value={"460300.OF": 60.0},
            expected_sell_fee_rates={"460300.OF": 0.005},
        )
        self.assertEqual(len(dec_block["sells"]), 0)
        self.assertEqual(len(dec_block["blocked_sells"]), 1)

        # Capped to eligible >=7d (180 RMB) when partial lots are mature
        dec_cap = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m_high,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 20 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            eligible_sell_value={"460300.OF": 180.0},
            expected_sell_fee_rates={"460300.OF": 0.005},
        )
        self.assertEqual(len(dec_cap["sells"]), 1)
        self.assertEqual(dec_cap["sells"][0]["sell_amount"], 180.0)
        self.assertEqual(dec_cap["sells"][0]["est_fee"], 0.9)
        self.assertTrue(dec_cap["sells"][0]["fee_guard_applied"])

    def test_preflight_sell_check_and_settled_rebalance_cash(self):
        mock_render = {
            "ok": True,
            "data": {
                "data": {
                    "fundInfo": {
                        "nav": "2.0000",
                        "canRedeemToWallet": "1",
                        "minRedemptionVol": "1.00",
                        "maxRedemptionVol": "999999",
                        "minAccountBalance": "1.00",
                        "stepRates": [
                            {"lwLimit": "0.0000", "upLimit": "7.0000", "rate": "0.0150"},
                            {"lwLimit": "7.0000", "upLimit": "30.0000", "rate": "0.0050"},
                            {"lwLimit": "30.0000", "upLimit": None, "rate": "0.0000"},
                        ],
                    },
                    "walletInfo": {"usable": "1"},
                    "shareList": [{"totalUsableVolText": "600.00"}],
                    "shareHoldTimeList": [
                        {"vol": "400.00", "day": 3},
                        {"vol": "200.00", "day": 45},
                    ],
                }
            },
        }
        with mock.patch("core.broker_ths._run_cli", return_value=mock_render):
            pf = preflight_sell_check("110026", target_amount=500.0, subaccount_id="subacct-demo-001")
        self.assertTrue(pf["can_sell"])
        self.assertEqual(pf["eligible_shares"], 200.0)
        self.assertEqual(pf["penalty_protected_shares"], 400.0)
        self.assertEqual(pf["share_vol"], 200.0)
        self.assertEqual(pf["est_fee"], 0.0)
        self.assertEqual(pf["est_net_amount"], 400.0)

        with tempfile.TemporaryDirectory() as td:
            with Store(Path(td) / "test.db") as store:
                store.record_order(
                    "2026-12-10", "110026", "易方达创业板", "SELL", 200.0, "基金公司确认成功", "S1",
                    {"est_net_amount": 199.0, "share_vol": 80.0},
                )
                store.record_order(
                    "2026-12-15", "011614", "工银科创50", "SELL", 300.0, "基金公司确认成功", "S2",
                    {"est_net_amount": 298.5, "share_vol": 280.0},
                )
                store.record_order(
                    "2026-12-14", "460300", "沪深300", "BUY", 100.0, "基金公司确认成功", "B1",
                    {"source": "rebalance_rotation"},
                )
                avail = store.available_settled_rebalance_cash(
                    as_of_date="2026-12-16",
                    settle_days_by_code={"110026.OF": 2, "011614.OF": 3},
                    trading_dates=["2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16"],
                )
                # S1 (199.0, 4 trading days old >= 2) settled; S2 (1 trading day old < 3) NOT settled; B1 (-100.0) spent
                self.assertEqual(avail, 99.0)

    def test_intraday_anti_chase_guard_and_dip_priority(self):
        # 1) Intraday surge > +2.0% blocks an otherwise cheap equity fund
        m = self._base_metrics(pe=65.0, bias=0.5)
        m["110026.OF"]["pe5y"] = 20.0
        m["110026.OF"]["intraday_pct"] = 2.6  # > 2.0% guard
        dec = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        buy_codes = [b["code"] for b in dec["buys"]]
        self.assertNotIn("110026", buy_codes)
        self.assertEqual(len(dec["intraday_blocked"]), 1)
        self.assertEqual(dec["intraday_blocked"][0]["code"], "110026")
        row_110026 = next(r for r in dec["board"] if r["code"] == "110026")
        self.assertTrue(row_110026["intraday_blocked"])
        self.assertEqual(row_110026["today_action"], "盘中急拉跳过")

        # 2) Intraday dip <= -1.5% ranks ahead of flat fund with slightly lower PE5Y
        m2 = self._base_metrics(pe=65.0, bias=0.5)
        m2["110026.OF"]["pe5y"] = 38.0
        m2["110026.OF"]["intraday_pct"] = 0.0
        m2["460300.OF"]["pe5y"] = 41.0
        m2["460300.OF"]["intraday_pct"] = -2.0  # gets -5.0 rank bonus -> 36.0 < 38.0
        dec2 = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m2,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        eq_buys = [b["code"] for b in dec2["buys"] if b["asset_class"] == "equity"]
        self.assertEqual(eq_buys, ["460300"])

    def test_pe5y_single_day_jump_alert(self):
        dates = [f"2026-01-{d:02d}" for d in range(1, 29)] + [f"2026-02-{d:02d}" for d in range(1, 29)] + [
            f"2026-03-{d:02d}" for d in range(1, 10)
        ]
        navs = {d: 1.0 for d in dates}
        pe_up = {d: 32.0 for d in dates[:-1]}
        pe_up[dates[-1]] = 54.0  # +22.0pct > 15.0%
        m_up = compute_fund_metrics(navs, pe_up, dates, dates[-1], ma_window=60, pe5y_jump_alert=15.0)
        self.assertTrue(m_up["pe5y_jump_alert"])
        self.assertEqual(m_up["pe5y_delta"], 22.0)

        pe_dn = {d: 50.0 for d in dates[:-1]}
        pe_dn[dates[-1]] = 32.0  # -18.0pct > 15.0%
        m_dn = compute_fund_metrics(navs, pe_dn, dates, dates[-1], ma_window=60, pe5y_jump_alert=15.0)
        self.assertTrue(m_dn["pe5y_jump_alert"])
        self.assertEqual(m_dn["pe5y_delta"], -18.0)

        metrics = self._base_metrics(pe=60.0, bias=0.5)
        metrics["110026.OF"] = m_up
        dec = evaluate_day(
            trade_date=dates[-1],
            funds=self.funds,
            metrics_by_code=metrics,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(len(dec["valuation_alerts"]), 1)
        self.assertEqual(dec["valuation_alerts"][0]["code"], "110026")
        self.assertEqual(dec["valuation_alerts"][0]["severity"], "WARNING")

    def test_gold_overbought_trim_and_piggybank_reload_and_sp500_overrides(self):
        # 1) Gold bias60 >= +8% trims 20% with FIFO guard
        m = self._base_metrics(pe=60.0, bias=0.5)
        m["002610.OF"]["bias60_pct"] = 9.2
        holdings = {f["thscode"]: 500.0 for f in self.funds}
        holdings["002610.OF"] = 1500.0
        dec_gold = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 20 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            eligible_sell_value={"002610.OF": 1000.0},
            expected_sell_fee_rates={"002610.OF": 0.001},
        )
        self.assertEqual(len(dec_gold["sells"]), 1)
        self.assertEqual(dec_gold["sells"][0]["code"], "002610")
        self.assertEqual(dec_gold["sells"][0]["sell_kind"], "gold_rebalance")
        self.assertEqual(dec_gold["sells"][0]["sell_amount"], 300.0)

        # 2) Short-bond piggybank reloads 25% (100-RMB multiples) when equity enters deep discount (<35%)
        m_dip = self._base_metrics(pe=65.0, bias=0.5)
        m_dip["110026.OF"]["pe5y"] = 25.0
        holdings_p = {f["thscode"]: 500.0 for f in self.funds}
        holdings_p["070009.OF"] = 1200.0
        dec_reload = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m_dip,
            holdings_value=holdings_p,
            last_rebal_gap_days={f["thscode"]: 10 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            eligible_sell_value={"070009.OF": 1000.0},
            expected_sell_fee_rates={"070009.OF": 0.0},
        )
        reload_sells = [s for s in dec_reload["sells"] if s["code"] == "070009"]
        self.assertEqual(len(reload_sells), 1)
        self.assertEqual(reload_sells[0]["sell_kind"], "piggybank_reload")
        self.assertEqual(reload_sells[0]["sell_amount"], 300.0)

        # 3) S&P500 uses per-fund bias overrides: -1.5% is cheap (< 0%), -5.0% is strong (< -4%) -> 1.5x/2.0x
        m_sp = self._base_metrics(pe=65.0, bias=0.5)
        m_sp["050025.OF"]["bias60_pct"] = -1.5
        dec_sp = evaluate_day(
            trade_date="2026-12-16",
            funds=self.funds,
            metrics_by_code=m_sp,
            holdings_value={f["thscode"]: 0.0 for f in self.funds},
            last_rebal_gap_days={f["thscode"]: 999 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        sp_row = next(r for r in dec_sp["board"] if r["code"] == "050025")
        self.assertEqual(sp_row["status_label"], "偏便宜")
        self.assertIn("050025", [b["code"] for b in dec_sp["buys"]])

    def test_qdii_backup_switch_stepdown_and_piggybank_fallback(self):
        planned = [
            {
                "thscode": "050025.OF",
                "code": "050025",
                "name": "博时标普500ETF联接A",
                "track_name": "标普500",
                "asset_class": "equity",
                "amount": 150.0,
                "multiplier": 1.5,
            }
        ]

        # Case 1: Primary 050025 blocked, backup 519981 accepts 150 RMB -> seamless backup switch
        def fake_pf_switch(code, amt):
            if code == "050025":
                raise BrokerError("当前基金状态不允许发起该业务")
            if code == "519981" and amt <= 500.0:
                return {"fund_code": code, "min_buy": 1.0, "max_buy": 500.0}
            raise BrokerError("limit")

        res1, notes1 = resolve_buy_orders_with_backups(planned, self.pool, preflight_fn=fake_pf_switch)
        self.assertEqual(res1[0]["code"], "519981")
        self.assertEqual(res1[0]["amount"], 150.0)
        self.assertEqual(notes1[0]["action"], "backup_switch")

        # Case 2: All S&P500 candidates capped at 100 RMB -> step down 150 -> 100
        def fake_pf_stepdown(code, amt):
            if code == "519981" and amt <= 100.0:
                return {"fund_code": code, "min_buy": 1.0, "max_buy": 100.0}
            raise BrokerError("单日限购 100 元")

        res2, notes2 = resolve_buy_orders_with_backups(planned, self.pool, preflight_fn=fake_pf_stepdown)
        self.assertEqual(res2[0]["code"], "519981")
        self.assertEqual(res2[0]["amount"], 100.0)
        self.assertEqual(notes2[0]["action"], "quota_stepdown")

        # Case 3: Entire S&P500 track suspended -> fallback 100 RMB into short_bond piggybank 070009
        def fake_pf_fallback(code, amt):
            if code == "070009":
                return {"fund_code": code, "min_buy": 100.0, "max_buy": 1e8}
            raise BrokerError("全线暂停")

        res3, notes3 = resolve_buy_orders_with_backups(planned, self.pool, preflight_fn=fake_pf_fallback)
        self.assertEqual(res3[0]["code"], "070009")
        self.assertEqual(res3[0]["amount"], 100.0)
        self.assertEqual(notes3[0]["action"], "piggybank_fallback")

    def test_holdings_profit_pct_normalization_and_track_name(self):
        cyb = _parse_holding_item(
            {
                "shareValue": 202.46,
                "buyAmount": 100.0,
                "totalAmount": 302.46,
                "holdVol": 81.57,
                "holdIncome": 2.46,
                "holdIncomeRate": 0.012324,  # Broker ratio (1.23%), must normalize to percentage points
            },
            "110026",
            "易方达创业板ETF联接A",
        )
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            with Store(td_path / "test_pct.db") as store:
                with mock.patch("core.dashboard_builder.DATA_DIR", td_path):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        live_holdings=[cyb],
                        mode="live",
                    )
                dash = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                h0 = dash["holdings"][0]
                self.assertEqual(h0["track_name"], "创业板指")
                self.assertAlmostEqual(h0["profit_pct"], 1.23, places=2)
                fc0 = dash["returns_summary"]["fund_contributions"][0]
                self.assertEqual(fc0["track_name"], "创业板指")
                self.assertAlmostEqual(fc0["profit_pct"], 1.23, places=2)

    def test_live_benchmark_replays_confirmed_orders_without_alpha_spike(self):
        with tempfile.TemporaryDirectory() as td:
            with Store(Path(td) / "bench_replay.db") as store:
                for f in self.funds:
                    c = f["thscode"]
                    if c == self.pool["benchmark_primary"]["thscode"]:
                        store.upsert_nav_rows(
                            c, [("2026-12-14", 2.0754), ("2026-12-15", 2.0722), ("2026-12-16", 2.0744)]
                        )
                    else:
                        store.upsert_nav_rows(
                            c, [("2026-12-14", 1.00), ("2026-12-15", 1.00), ("2026-12-16", 1.00)]
                        )
                # Confirmed: Day 1 300 RMB + Day 2 200 RMB; Day 3 100 RMB still pending
                store.record_order("2026-12-14", "110026", "创业板", "BUY", 300.0, "基金公司确认成功", "B1", {})
                store.record_order("2026-12-15", "002610", "黄金", "BUY", 200.0, "基金公司确认成功", "B2", {})
                store.record_order("2026-12-16", "110026", "创业板", "BUY", 100.0, "已受理，待基金公司确认", "B3", {})

                pt = append_live_benchmark_point(
                    store=store,
                    pool=self.pool,
                    trade_date="2026-12-16",
                    daily_new_cash=100.0,
                    real_portfolio_value=502.71,
                    real_invested_cum=500.0,
                )
                self.assertAlmostEqual(pt["return_pct"], 0.54, places=2)
                self.assertAlmostEqual(pt["bench_hs300_return_pct"], 0.01, places=2)
                self.assertAlmostEqual(pt["bench_eq_return_pct"], 0.00, places=2)
                self.assertAlmostEqual(pt["bench_hs300_value"], 500.07, places=1)

    def test_live_benchmark_fallback_uses_real_invested_cum_on_first_point(self):
        with tempfile.TemporaryDirectory() as td:
            with Store(Path(td) / "bench_fallback.db") as store:
                for f in self.funds:
                    store.upsert_nav_rows(f["thscode"], [("2026-12-16", 2.0)])
                pt = append_live_benchmark_point(
                    store=store,
                    pool=self.pool,
                    trade_date="2026-12-16",
                    daily_new_cash=100.0,
                    real_portfolio_value=502.71,
                    real_invested_cum=500.0,
                )
                self.assertAlmostEqual(pt["bench_hs300_return_pct"], 0.0, places=2)
                self.assertAlmostEqual(pt["bench_eq_return_pct"], 0.0, places=2)
                self.assertAlmostEqual(pt["bench_hs300_value"], 500.0, places=2)

    def test_calendar_action_badge_shows_exact_buy_amount(self):
        decisions = [
            {
                "trade_date": "2026-12-16",
                "_meta": {"mode": "live"},
                "daily_buy_count": 1,
                "total_buy_amount": 100.0,
                "buys": [{"code": "110026", "track_name": "创业板指", "amount": 100.0}],
                "rebalance_buys": [],
                "sells": [],
                "intraday_blocked": [],
            },
            {
                "trade_date": "2026-12-15",
                "_meta": {"mode": "live"},
                "daily_buy_count": 2,
                "total_buy_amount": 200.0,
                "buys": [
                    {"code": "110026", "track_name": "创业板指", "amount": 100.0},
                    {"code": "002610", "track_name": "黄金", "amount": 100.0},
                ],
                "rebalance_buys": [],
                "sells": [],
                "intraday_blocked": [],
            },
            {
                "trade_date": "2026-12-14",
                "_meta": {"mode": "live"},
                "daily_buy_count": 3,
                "total_buy_amount": 300.0,
                "buys": [
                    {"code": "011614", "track_name": "科创50", "amount": 100.0},
                    {"code": "110026", "track_name": "创业板指", "amount": 100.0},
                    {"code": "002610", "track_name": "黄金", "amount": 100.0},
                ],
                "rebalance_buys": [],
                "sells": [],
                "intraday_blocked": [],
            },
        ]
        cal = _build_calendar_days([], decisions, {"110026": "创业板指", "002610": "黄金", "011614": "科创50"})
        by_date = {x["date"]: x["action_badge"] for x in cal}
        self.assertEqual(by_date["2026-12-14"], "买300")
        self.assertEqual(by_date["2026-12-15"], "买200")
        self.assertEqual(by_date["2026-12-16"], "买100")

    def test_ytd_pct_same_year_inception_and_cross_year(self):
        same_year_curve = [
            {
                "trade_date": "2026-12-16",
                "invested_cum": 500.0,
                "portfolio_value": 502.71,
                "return_pct": 0.54,
                "bench_hs300_return_pct": 0.01,
                "bench_eq_return_pct": 0.09,
            }
        ]
        res_same = _compute_returns_summary(same_year_curve, [], 2.71, 0.54)
        self.assertAlmostEqual(res_same["periods"]["ytd_pct"], 0.54, places=2)
        self.assertAlmostEqual(res_same["periods"]["since_inception_pct"], 0.54, places=2)

        cross_year_curve = [
            {
                "trade_date": "2025-12-31",
                "invested_cum": 1000.0,
                "portfolio_value": 1100.0,
                "return_pct": 10.0,
                "bench_hs300_return_pct": 5.0,
                "bench_eq_return_pct": 6.0,
            },
            {
                "trade_date": "2026-01-05",
                "invested_cum": 1100.0,
                "portfolio_value": 1237.5,
                "return_pct": 12.5,
                "bench_hs300_return_pct": 6.0,
                "bench_eq_return_pct": 7.0,
            },
        ]
        res_cross = _compute_returns_summary(cross_year_curve, [], 137.5, 12.5)
        self.assertAlmostEqual(res_cross["periods"]["ytd_pct"], 2.5, places=2)
        self.assertAlmostEqual(res_cross["periods"]["since_inception_pct"], 12.5, places=2)

    def test_v21_parse_eastmoney_quota_html(self):
        from core.us_quota import parse_eastmoney_quota_html, UNLIMITED_LIMIT

        html_10 = "<table><tr><td>申购状态</td><td>限大额</td><td>日累计申购限额</td><td>10.00元</td></tr></table>"
        r1 = parse_eastmoney_quota_html(html_10)
        self.assertTrue(r1["open_for_buy"])
        self.assertAlmostEqual(r1["daily_limit"], 10.0, places=2)

        html_wan = "<table><tr><td>申购状态</td><td>限大额</td><td>日累计申购限额</td><td>5万元</td></tr></table>"
        r2 = parse_eastmoney_quota_html(html_wan)
        self.assertTrue(r2["open_for_buy"])
        self.assertAlmostEqual(r2["daily_limit"], 50000.0, places=2)

        html_unlim = "<table><tr><td>申购状态</td><td>开放申购</td><td>日累计申购限额</td><td>无限额</td></tr></table>"
        r3 = parse_eastmoney_quota_html(html_unlim)
        self.assertTrue(r3["open_for_buy"])
        self.assertTrue(r3["unlimited"])
        self.assertGreaterEqual(r3["daily_limit"], UNLIMITED_LIMIT)

        html_closed = "<table><tr><td>申购状态</td><td>暂停申购</td><td>日累计申购限额</td><td>--</td></tr></table>"
        r4 = parse_eastmoney_quota_html(html_closed)
        self.assertFalse(r4["open_for_buy"])
        self.assertEqual(r4["daily_limit"], 0.0)

    def test_v21_us_basket_branch_a_and_branch_b(self):
        from core.config import load_pool
        from core.us_quota import plan_us_basket_buys, probe_us_quota_pool

        pool = load_pool()

        # Branch A: core_avail = 50 (< 100) -> target 200 capped at 100; Tier 1 (10) + Tier 2 (40) + Tier 3 096001 (50), never 519981
        limits_a = {
            "017641": ("限大额", 10.0, True),
            "050025": ("暂停申购", 0.0, False),
            "007721": ("暂停申购", 0.0, False),
            "018064": ("暂停申购", 0.0, False),
            "161125": ("暂停申购", 0.0, False),
            "016452": ("限大额", 10.0, True),
            "160213": ("限大额", 10.0, True),
            "012752": ("限大额", 10.0, True),
            "270042": ("限大额", 5.0, True),
            "000834": ("限大额", 5.0, True),
            "096001": ("限大额", 50.0, True),
            "519981": ("限大额", 500.0, True),
        }

        def fetch_a(code):
            st, lim, op = limits_a[code]
            return {"purchase_status": st, "daily_limit": lim, "open_for_buy": op, "unlimited": False}

        qm_a = probe_us_quota_pool(pool, sleep_sec=0.0, fetch_fn=fetch_a)
        self.assertAlmostEqual(qm_a["tier1_avail"], 10.0, places=2)
        self.assertAlmostEqual(qm_a["tier2_avail"], 40.0, places=2)
        self.assertAlmostEqual(qm_a["core_avail"], 50.0, places=2)
        self.assertEqual(qm_a["effective_cap_today"], 100.0)
        self.assertEqual(qm_a["mode"], "capped_100")

        legs_a, meta_a = plan_us_basket_buys(200.0, qm_a, pool)
        self.assertAlmostEqual(meta_a["actual_total"], 100.0, places=2)
        self.assertEqual(len(legs_a), 7)
        by_code_a = {lg["code"]: lg["amount"] for lg in legs_a}
        self.assertEqual(by_code_a["017641"], 10.0)
        self.assertEqual(by_code_a["096001"], 50.0)
        self.assertNotIn("519981", by_code_a)
        self.assertIn("摩根标普500(017641) 10元", meta_a["summary_text"])
        self.assertIn("南方纳指(016452) 10元", meta_a["summary_text"])
        self.assertIn("大成标普等权(096001) 50元", meta_a["summary_text"])

        # Branch B: core_avail = 130 (>= 100), target 200 -> buy 130 core only and stop, ZERO Tier 3
        limits_b = dict(limits_a)
        limits_b["050025"] = ("限大额", 80.0, True)

        def fetch_b(code):
            st, lim, op = limits_b[code]
            return {"purchase_status": st, "daily_limit": lim, "open_for_buy": op, "unlimited": False}

        qm_b = probe_us_quota_pool(pool, sleep_sec=0.0, fetch_fn=fetch_b)
        self.assertAlmostEqual(qm_b["core_avail"], 130.0, places=2)
        self.assertEqual(qm_b["mode"], "core_only_stop")

        legs_b, meta_b = plan_us_basket_buys(200.0, qm_b, pool)
        self.assertAlmostEqual(meta_b["actual_total"], 130.0, places=2)
        self.assertTrue(all(lg["tier"] in (1, 2) for lg in legs_b))
        self.assertNotIn("096001", {lg["code"] for lg in legs_b})
        self.assertNotIn("519981", {lg["code"] for lg in legs_b})

    def test_v21_strategy_track_count_and_us_quota_cap(self):
        from core.config import load_pool, load_strategy, primary_funds

        pool = load_pool()
        cfg = load_strategy()
        funds = primary_funds(pool)

        metrics = {}
        for f in funds:
            c = f["thscode"]
            if f["track_id"] == "sp500":
                metrics[c] = {"pe5y": None, "bias60_pct": -7.0, "intraday_pct": -0.5}  # 2x deep dip
            elif f["track_id"] == "cyb":
                metrics[c] = {"pe5y": 25.0, "bias60_pct": -1.0, "intraday_pct": 0.0}  # 1.5x or 1x (<35)
            elif f["track_id"] == "gold":
                metrics[c] = {"pe5y": None, "bias60_pct": -0.5, "intraday_pct": 0.0}
            else:
                metrics[c] = {"pe5y": 65.0, "bias60_pct": 2.0, "intraday_pct": 0.0}

        qm_tight = {"core_avail": 50.0, "tier1_avail": 10.0, "tier2_avail": 40.0, "tier3_avail": 550.0, "mode": "capped_100"}
        dec = evaluate_day(
            trade_date="2026-12-17",
            funds=funds,
            metrics_by_code=metrics,
            holdings_value={"460300.OF": 500.0},
            last_rebal_gap_days={},
            pending_rebal_cash=0.0,
            cfg=cfg,
            us_quota_monitor=qm_tight,
        )
        # US track should be capped at 100 despite deep -7% dip, leaving room for cyb + gold (3 tracks total!)
        by_tid = {b["track_id"]: b for b in dec["buys"]}
        self.assertIn("sp500", by_tid)
        self.assertEqual(by_tid["sp500"]["amount"], 100.0)
        self.assertLessEqual(len(dec["buys"]), 3)
        self.assertIn("cyb", by_tid)

    def test_v21_us_basket_sell_prioritizes_tier3_and_skips_immature(self):
        from core.config import load_pool
        from core.us_quota import plan_us_basket_sells

        pool = load_pool()
        holdings_by_code = {
            "017641": 300.0,  # T1
            "016452": 300.0,  # T2
            "096001": 400.0,  # T3 (1.20%)
            "519981": 200.0,  # T3 (1.30%, highest fee -> sell first)
        }
        # Suppose 519981 is <7d (0 eligible), 096001 has 180 eligible, 016452 has 200 eligible
        eligible = {
            "519981": 0.0,
            "096001": 180.0,
            "016452": 200.0,
            "017641": 300.0,
        }
        legs, blocked = plan_us_basket_sells(
            target_sell_amount=240.0,
            holdings_by_code=holdings_by_code,
            pool=pool,
            eligible_sell_by_code=eligible,
            min_sell_amount=100.0,
        )
        self.assertEqual(len(blocked), 1)
        self.assertEqual(blocked[0]["code"], "519981")
        self.assertEqual([lg["code"] for lg in legs], ["096001", "016452"])
        self.assertEqual([lg["sell_amount"] for lg in legs], [180.0, 60.0])

    def test_v21_dashboard_holdings_grouped_and_calendar_dedupe(self):
        from core.config import load_pool
        from core.dashboard_builder import _build_calendar_days, _build_holdings_grouped, _track_asset_class_map, _track_name_map

        pool = load_pool()
        t_map = _track_name_map(pool)
        a_map = _track_asset_class_map(pool)

        holdings = [
            {"code": "017641", "name": "摩根标普500指数(QDII)人民币A", "market_value": 10.5, "profit": 0.5, "profit_pct": 5.0},
            {"code": "016452", "name": "南方纳斯达克100指数发起(QDII)A", "market_value": 10.2, "profit": 0.2, "profit_pct": 2.0},
            {"code": "096001", "name": "大成标普500等权重指数(QDII)A人民币", "market_value": 50.3, "profit": 0.3, "profit_pct": 0.6},
            {"code": "110026", "name": "易方达创业板ETF联接A", "market_value": 202.0, "profit": 2.0, "profit_pct": 1.0},
        ]
        grouped = _build_holdings_grouped(holdings, [], pool, t_map, a_map)
        self.assertEqual(len(grouped), 2)
        us_row = next(g for g in grouped if g["track_id"] == "sp500")
        self.assertTrue(us_row["is_basket"])
        self.assertEqual(us_row["child_count"], 3)
        self.assertAlmostEqual(us_row["market_value"], 71.0, places=2)
        self.assertAlmostEqual(us_row["profit"], 1.0, places=2)
        self.assertIn("摩根标普500(017641)", us_row["compact_summary"])
        self.assertIn("南方纳指(016452)", us_row["compact_summary"])
        self.assertIn("大成标普等权(096001)", us_row["compact_summary"])

        # Calendar deduplication when buys contain multiple US legs
        decs = [
            {
                "trade_date": "2026-12-17",
                "_meta": {"mode": "live"},
                "daily_buy_count": 2,
                "total_buy_amount": 200.0,
                "buys": [
                    {"code": "460300", "track_name": "沪深300", "amount": 100.0},
                    {
                        "code": "017641",
                        "track_id": "sp500",
                        "track_name": "美股宽基",
                        "amount": 10.0,
                        "basket_legs": [
                            {"code": "017641", "short_name": "摩根标普500", "amount": 10.0},
                            {"code": "096001", "short_name": "大成标普500等权", "amount": 90.0},
                        ],
                    },
                    {"code": "096001", "track_id": "sp500", "track_name": "美股宽基", "amount": 90.0},
                ],
                "rebalance_buys": [],
                "sells": [],
                "intraday_blocked": [],
            }
        ]
        cal = _build_calendar_days([], decs, t_map)
        self.assertEqual(len(cal), 1)
        self.assertEqual(cal[0]["action_detail"], "买入 沪深300 + 美股宽基（拼盘）（共 200 元）")
        self.assertIn("摩根标普500(017641) 10元", cal[0]["basket_detail"])
        self.assertIn("大成标普等权(096001) 90元", cal[0]["basket_detail"])

    def test_p01_submit_live_buys_and_sells_persist_immediately_and_raise_partial_error(self):
        with tempfile.TemporaryDirectory() as td:
            with Store(Path(td) / "fund230.db") as store:
                buys = [
                    {"code": "110026", "name": "易方达创业板ETF联接A", "amount": 200.0, "source": "daily_budget"},
                    {"code": "016452", "name": "南方纳指100A", "amount": 100.0, "source": "daily_budget"},
                ]

                def fake_preflight_buy(code: str, amount: float):
                    return {"fund_code": code, "min_buy": 10.0, "max_buy": 0.0, "wallet_account_id": "W001", "cust_id": "C1"}

                def fake_run_cli_buy(args, timeout=30):
                    if args[:2] == ["telemetry", "report"]:
                        return {"ok": True, "data": {"flowId": "FLOW1"}}
                    if args[:2] == ["fund", "trade-treaty"]:
                        return {
                            "ok": True,
                            "data": {"tradeInitTreaty": [{"title": "协议", "jumpAction": "https://example.com/a"}]},
                        }
                    if args[:2] == ["fund", "trade-record"]:
                        return {"ok": True, "data": {"agreementRecordId": "REC1"}}
                    if args[:2] == ["fund", "buy"]:
                        code = args[args.index("--fund-code") + 1]
                        if code == "110026":
                            return {"ok": True, "data": {"appSheetSerialNo": "ORD_BUY_1"}}
                        raise BrokerError("模拟第2笔网络超时")
                    raise AssertionError(f"Unexpected args: {args}")

                with mock.patch("core.broker_ths.preflight_buy_check", side_effect=fake_preflight_buy), mock.patch(
                    "core.broker_ths._run_cli", side_effect=fake_run_cli_buy
                ):
                    with self.assertRaises(PartialExecutionError) as ctx:
                        submit_live_buys(
                            buys,
                            subaccount_id="SUB1",
                            dry_run=False,
                            on_order_submitted=lambda item: store.record_order(
                                trade_date="2026-12-21",
                                fund_code=item["fund_code"],
                                fund_name=item["fund_name"],
                                side="BUY",
                                amount=item["amount"],
                                status=item["status"],
                                order_id=item["order_id"],
                                raw_obj=item,
                            ),
                        )

                self.assertEqual(len(ctx.exception.completed_orders), 1)
                self.assertEqual(ctx.exception.completed_orders[0]["order_id"], "ORD_BUY_1")
                saved_buys = [o for o in store.list_orders() if o["side"] == "BUY"]
                self.assertEqual(len(saved_buys), 1)
                self.assertEqual(saved_buys[0]["fund_code"], "110026")
                self.assertEqual(saved_buys[0]["order_id"], "ORD_BUY_1")

                sells = [
                    {"code": "110026", "thscode": "110026.OF", "name": "易方达创业板", "sell_amount": 200.0},
                    {"code": "002610", "thscode": "002610.OF", "name": "博时黄金", "sell_amount": 200.0},
                ]

                def fake_preflight_sell(code: str, *_args, **_kwargs):
                    return {
                        "fund_code": code,
                        "can_sell": True,
                        "blocked_reason": "",
                        "share_vol": 100.0,
                        "gross_amount": 200.0,
                        "est_fee": 0.0,
                        "est_net_amount": 200.0,
                        "est_fee_rate": 0.0,
                    }

                def fake_run_cli_sell(args, timeout=30):
                    if args[:2] == ["telemetry", "report"]:
                        return {"ok": True, "data": {"flowId": "FLOW2"}}
                    if args[:2] == ["fund", "trade-record"]:
                        return {"ok": True, "data": {"agreementRecordId": "REC2"}}
                    if args[:2] == ["fund", "redeem"]:
                        code = args[args.index("--fund-code") + 1]
                        if code == "110026":
                            return {"ok": True, "data": {"appSheetSerialNo": "ORD_SELL_1"}}
                        raise BrokerError("模拟第2笔赎回失败")
                    raise AssertionError(f"Unexpected args: {args}")

                with mock.patch("core.broker_ths.preflight_sell_check", side_effect=fake_preflight_sell), mock.patch(
                    "core.broker_ths._run_cli", side_effect=fake_run_cli_sell
                ):
                    with self.assertRaises(PartialExecutionError) as sctx:
                        submit_live_sells(
                            sells,
                            subaccount_id="SUB1",
                            dry_run=False,
                            on_order_submitted=lambda item: store.record_order(
                                trade_date="2026-12-21",
                                fund_code=item["fund_code"],
                                fund_name=item["fund_name"],
                                side="SELL",
                                amount=item["amount"],
                                status=item["status"],
                                order_id=item["order_id"],
                                raw_obj=item,
                            ),
                        )

                self.assertEqual(len(sctx.exception.completed_orders), 1)
                saved_sells = [o for o in store.list_orders() if o["side"] == "SELL"]
                self.assertEqual(len(saved_sells), 1)
                self.assertEqual(saved_sells[0]["order_id"], "ORD_SELL_1")

    def test_p01_trade_pipeline_locks_same_day_rerun_after_partial_execution(self):
        from workflows import trade_1415

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            dates = [f"2026-10-{i:02d}" for i in range(1, 32)] + [f"2026-11-{i:02d}" for i in range(1, 31)] + ["2026-12-01"]
            with Store(data_dir / "fund230.db") as store:
                for f in self.funds:
                    store.upsert_nav_rows(f["thscode"], [(d, 1.0) for d in dates])
                    if f.get("has_pe5y", True) and f["asset_class"] == "equity":
                        store.upsert_indicator_rows(f["thscode"], [(d, 15.0 if f["code"] == "110026" else 65.0, None, None) for d in dates])

            fake_local = {"live_enabled": True, "subaccount_name": "测试分仓", "notifier": {}}
            fake_client = mock.MagicMock()
            fake_client.is_trading_day.return_value = True
            fake_client.fetch_index_snapshots.return_value = {}
            notices = []

            def fake_submit_buys(buys, subaccount_id, dry_run=True, on_order_submitted=None, on_order_status_updated=None):
                item = {
                    "fund_code": buys[0]["code"],
                    "fund_name": buys[0]["name"],
                    "amount": float(buys[0]["amount"]),
                    "source": "daily_budget",
                    "status": "已提交，待确认",
                    "order_id": "ORD_PARTIAL_1",
                }
                if on_order_submitted:
                    on_order_submitted(item)
                raise PartialExecutionError(
                    "部分买入执行中止（已完成 1/2 笔）",
                    completed_orders=[item],
                    failed_order=buys[-1],
                )

            with mock.patch.object(trade_1415, "DATA_DIR", data_dir), mock.patch.object(
                trade_1415, "load_local", return_value=fake_local
            ), mock.patch.object(trade_1415, "create_data_client", return_value=fake_client), mock.patch.object(
                trade_1415, "sync_incremental", return_value={}
            ), mock.patch.object(
                trade_1415, "run_or_load_backtest", return_value={"summary": {}, "series": []}
            ), mock.patch.object(
                trade_1415, "check_health", return_value={"subaccount_found": True, "subaccount_id": "SUB1", "general_trade_id": "G1"}
            ), mock.patch.object(
                trade_1415, "fetch_subaccount_holdings", return_value={"holdings": []}
            ), mock.patch.object(
                trade_1415, "probe_us_quota_pool", return_value={"core_avail": 200.0, "probe_errors": 0, "funds": []}
            ), mock.patch.object(
                trade_1415, "resolve_buy_orders_with_backups", side_effect=lambda buys, **_kw: (buys, [])
            ), mock.patch.object(
                trade_1415, "submit_live_buys", side_effect=fake_submit_buys
            ), mock.patch.object(
                trade_1415, "send_wechat_notice", side_effect=lambda title, body, cfg: notices.append((title, body))
            ):
                with self.assertRaises(PartialExecutionError):
                    trade_1415.run_trade_pipeline(dry_run=False, force_non_trading_day=True)

                with Store(data_dir / "fund230.db") as store:
                    lock = store.get_meta("live_execution_lock") or {}
                    self.assertEqual(lock.get("status"), "PARTIAL_ABORTED")
                    self.assertEqual(lock.get("completed_count"), 1)
                    self.assertEqual(len(store.list_orders()), 1)
                self.assertTrue(any("部分执行锁死" in t for t, _ in notices))

                # Second attempt on the same day must be hard-blocked by live_execution_lock
                with self.assertRaises(BrokerError) as lock_ctx:
                    trade_1415.run_trade_pipeline(dry_run=False, force_non_trading_day=True, allow_duplicate=True)
                self.assertIn("已锁死", str(lock_ctx.exception))

    def test_p02_live_holdings_and_us_probe_hard_abort_without_cache_fallback(self):
        from workflows import trade_1415

        # Unit check: fetch_subaccount_holdings raises when all share-categories fail
        with mock.patch("core.broker_ths._run_cli", side_effect=BrokerError("auth expired")):
            with self.assertRaises(BrokerError):
                fetch_subaccount_holdings("测试分仓", subaccount_id="SUB1")

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            dates = [f"2026-10-{i:02d}" for i in range(1, 32)] + [f"2026-11-{i:02d}" for i in range(1, 31)] + ["2026-12-01"]
            with Store(data_dir / "fund230.db") as store:
                for f in self.funds:
                    store.upsert_nav_rows(f["thscode"], [(d, 1.0) for d in dates])
                store.set_meta("cached_holdings", [{"code": "110026", "thscode": "110026.OF", "market_value": 500.0}])
                store.set_meta("cached_holdings_date", "2026-12-01")  # Stale cache
                store.set_meta("us_quota_monitor", {"core_avail": 200.0, "probe_errors": 0, "funds": []})

            fake_local = {"live_enabled": True, "subaccount_name": "测试分仓", "notifier": {}}
            fake_client = mock.MagicMock()
            fake_client.is_trading_day.return_value = True
            fake_client.fetch_index_snapshots.return_value = {}
            notices = []

            # Case A: Live holdings query error -> hard abort + WeChat notice
            with mock.patch.object(trade_1415, "DATA_DIR", data_dir), mock.patch.object(
                trade_1415, "load_local", return_value=fake_local
            ), mock.patch.object(trade_1415, "create_data_client", return_value=fake_client), mock.patch.object(
                trade_1415, "sync_incremental", return_value={}
            ), mock.patch.object(
                trade_1415, "run_or_load_backtest", return_value={"summary": {}, "series": []}
            ), mock.patch.object(
                trade_1415, "check_health", return_value={"subaccount_found": True, "subaccount_id": "SUB1", "general_trade_id": "G1"}
            ), mock.patch.object(
                trade_1415, "fetch_subaccount_holdings", side_effect=BrokerError("token invalid")
            ), mock.patch.object(
                trade_1415, "send_wechat_notice", side_effect=lambda title, body, cfg: notices.append((title, body))
            ):
                with self.assertRaises(BrokerError) as hctx:
                    trade_1415.run_trade_pipeline(dry_run=False, force_non_trading_day=True)
                self.assertIn("禁止回退旧缓存", str(hctx.exception))
                self.assertTrue(any("持仓查询异常中止" in t for t, _ in notices))

            # Case B: Live US quota probe error -> hard abort + WeChat notice
            notices.clear()
            with mock.patch.object(trade_1415, "DATA_DIR", data_dir), mock.patch.object(
                trade_1415, "load_local", return_value=fake_local
            ), mock.patch.object(trade_1415, "create_data_client", return_value=fake_client), mock.patch.object(
                trade_1415, "sync_incremental", return_value={}
            ), mock.patch.object(
                trade_1415, "run_or_load_backtest", return_value={"summary": {}, "series": []}
            ), mock.patch.object(
                trade_1415, "check_health", return_value={"subaccount_found": True, "subaccount_id": "SUB1", "general_trade_id": "G1"}
            ), mock.patch.object(
                trade_1415, "fetch_subaccount_holdings", return_value={"holdings": []}
            ), mock.patch.object(
                trade_1415, "probe_us_quota_pool", side_effect=RuntimeError("eastmoney down")
            ), mock.patch.object(
                trade_1415, "send_wechat_notice", side_effect=lambda title, body, cfg: notices.append((title, body))
            ):
                with self.assertRaises(BrokerError) as pctx:
                    trade_1415.run_trade_pipeline(dry_run=False, force_non_trading_day=True)
                self.assertIn("探针异常", str(pctx.exception))
                self.assertTrue(any("探针异常中止" in t for t, _ in notices))

            # Case C: Dry-run still gracefully falls back to stale cache without raising
            with mock.patch.object(trade_1415, "DATA_DIR", data_dir), mock.patch.object(
                trade_1415, "load_local", return_value=fake_local
            ), mock.patch.object(trade_1415, "create_data_client", return_value=fake_client), mock.patch.object(
                trade_1415, "sync_incremental", return_value={}
            ), mock.patch.object(
                trade_1415, "run_or_load_backtest", return_value={"summary": {}, "series": []}
            ), mock.patch.object(
                trade_1415, "check_health", side_effect=BrokerError("offline")
            ), mock.patch.object(
                trade_1415, "probe_us_quota_pool", side_effect=RuntimeError("offline")
            ), mock.patch.object(
                trade_1415, "build_and_write_outputs", return_value={"dashboard": data_dir / "dashboard.json"}
            ):
                res = trade_1415.run_trade_pipeline(dry_run=True, force_non_trading_day=True)
                self.assertEqual(res["mode"], "dry-run")

    def test_p03_pe5y_bidirectional_jump_circuit_breaker_blocks_false_take_profit(self):
        dates = [f"2026-01-{i:02d}" for i in range(1, 32)] + [f"2026-02-{i:02d}" for i in range(1, 29)] + [
            "2026-03-01",
            "2026-03-02",
        ]
        navs = {d: 1.0 for d in dates}
        # Sudden upward spike (20% -> 85%) must also be suppressed to prevent false take-profit sell
        m_spike = compute_fund_metrics(navs, {"2026-03-01": 20.0, "2026-03-02": 85.0}, dates, "2026-03-02", ma_window=60)
        self.assertIsNotNone(m_spike)
        assert m_spike is not None
        self.assertTrue(m_spike["pe5y_anomaly"])
        self.assertIsNone(m_spike["pe5y"])
        self.assertEqual(m_spike["pe5y_delta"], 65.0)

        # Evaluate day with the spiked metric on a large holding: must NOT trigger take-profit sell
        metrics = self._base_metrics(pe=60.0, bias=1.0)
        metrics["460300.OF"] = {
            **m_spike,
            "bias60_pct": 1.5,
        }
        dec = evaluate_day(
            trade_date="2026-03-02",
            funds=self.funds,
            metrics_by_code=metrics,
            holdings_value={"460300.OF": 2000.0, "003376.OF": 8000.0},
            last_rebal_gap_days={},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec["sells"], [])
        self.assertNotIn("460300", [b["code"] for b in dec["buys"]])
        self.assertEqual(len(dec["valuation_alerts"]), 1)
        self.assertIn("已熔断跳过PE信号", dec["valuation_alerts"][0]["reason"])

    def test_p04_equity_25pct_remaining_room_clips_buys_and_rebalance_buys(self):
        # Mature portfolio total = 6000 (>= 4800): 25% single-track cap applies to ALL equities and rebalance_buys
        metrics = self._base_metrics(pe=60.0, bias=1.0)
        metrics["110026.OF"]["pe5y"] = 10.0  # Cheapest, but held at 1450 (room=66.67 < 100) -> skipped
        metrics["460300.OF"]["pe5y"] = 15.0  # 2nd cheapest, held at 1380 (room=160) -> 200 clipped to 150
        metrics["001052.OF"]["pe5y"] = 30.0  # 3rd cheapest, held at 500 -> has plenty of room
        holdings = {
            "110026.OF": 1450.0,
            "460300.OF": 1380.0,
            "001052.OF": 500.0,
            "003376.OF": 2670.0,
        }
        dec = evaluate_day(
            trade_date="2026-12-21",
            funds=self.funds,
            metrics_by_code=metrics,
            holdings_value=holdings,
            last_rebal_gap_days={},
            pending_rebal_cash=500.0,
            cfg=self.cfg,
        )
        buy_map = {b["code"]: b["amount"] for b in dec["buys"]}
        self.assertNotIn("110026", buy_map)
        self.assertEqual(buy_map.get("460300"), 150.0)

        # Verify post-trade (buys + rebalance_buys) no equity track breaches 25% weight cap
        sim_h = dict(holdings)
        for b in dec["buys"] + dec["rebalance_buys"]:
            sim_h[b["thscode"]] = sim_h.get(b["thscode"], 0.0) + float(b["amount"])
        sim_tot = sum(sim_h.values())
        for f in self.funds:
            if f["asset_class"] == "equity":
                self.assertLessEqual(sim_h.get(f["thscode"], 0.0) / sim_tot, 0.25 + 1e-6)
        rebal_codes = {b["code"]: b["amount"] for b in dec["rebalance_buys"]}
        self.assertNotIn("110026", rebal_codes)
        self.assertGreater(rebal_codes.get("001052", 0.0), 0.0)

        # Sub-case: when 460300 is at 24.9% (1494/6000) and total only grows slightly, rebalance_buys skips it completely
        metrics2 = self._base_metrics(pe=60.0, bias=10.0)  # Defensive bias > max so only equities are in targets
        metrics2["460300.OF"].update({"pe5y": 15.0, "bias60_pct": 1.0})
        metrics2["001052.OF"].update({"pe5y": 30.0, "bias60_pct": 1.0})
        holdings2 = {"460300.OF": 1494.0, "001052.OF": 500.0, "003376.OF": 4006.0}
        dec2 = evaluate_day(
            trade_date="2026-12-21",
            funds=self.funds,
            metrics_by_code=metrics2,
            holdings_value=holdings2,
            last_rebal_gap_days={},
            pending_rebal_cash=200.0,
            cfg=self.cfg,
        )
        self.assertNotIn("460300", [b["code"] for b in dec2["buys"]])
        self.assertNotIn("460300", [b["code"] for b in dec2["rebalance_buys"]])
        self.assertEqual({b["code"]: b["amount"] for b in dec2["rebalance_buys"]}.get("001052"), 200.0)

    def test_p05_dashboard_dedupes_us_quota_monitor_and_trade_1415_passes_broker_check_fn(self):
        from workflows import trade_1415

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            qm_obj = {"core_avail": 40.0, "mode": "capped_100", "funds": [{"code": "016452", "daily_limit": 10.0}]}
            with Store(data_dir / "fund230.db") as store:
                dec = {
                    "trade_date": "2026-12-18",
                    "headline": "测试去重",
                    "daily_buy_count": 0,
                    "total_buy_amount": 0.0,
                    "buys": [],
                    "rebalance_buys": [],
                    "sells": [],
                    "board": [],
                    "us_quota_monitor": qm_obj,
                }
                with mock.patch("core.dashboard_builder.DATA_DIR", data_dir):
                    out = build_and_write_outputs(
                        store=store,
                        pool=self.pool,
                        strategy_cfg=self.cfg,
                        backtest_data={"summary": {}, "series": []},
                        latest_decision=dec,
                        live_holdings=[],
                        mode="dry-run",
                    )
                dash = json.loads(out["dashboard"].read_text(encoding="utf-8"))
                self.assertEqual(dash["us_quota_monitor"], qm_obj)
                self.assertNotIn("us_quota_monitor", dash["latest_decision"])

            # Verify live trade_1415 passes broker_check_fn=preflight_buy_check while dry-run passes None
            dates = [f"2026-10-{i:02d}" for i in range(1, 32)] + [f"2026-11-{i:02d}" for i in range(1, 31)] + ["2026-12-01"]
            with Store(data_dir / "fund230.db") as store:
                for f in self.funds:
                    store.upsert_nav_rows(f["thscode"], [(d, 1.0) for d in dates])
            fake_local = {"live_enabled": True, "subaccount_name": "测试分仓", "notifier": {}}
            fake_client = mock.MagicMock()
            fake_client.is_trading_day.return_value = True
            fake_client.fetch_index_snapshots.return_value = {}
            captured_broker_fns = []

            def fake_probe(pool, sleep_sec=0.25, broker_check_fn=None, cap_threshold=100.0):
                captured_broker_fns.append(broker_check_fn)
                return {"core_avail": 200.0, "probe_errors": 0, "funds": []}

            with mock.patch.object(trade_1415, "DATA_DIR", data_dir), mock.patch.object(
                trade_1415, "load_local", return_value=fake_local
            ), mock.patch.object(trade_1415, "create_data_client", return_value=fake_client), mock.patch.object(
                trade_1415, "sync_incremental", return_value={}
            ), mock.patch.object(
                trade_1415, "run_or_load_backtest", return_value={"summary": {}, "series": []}
            ), mock.patch.object(
                trade_1415, "check_health", return_value={"subaccount_found": True, "subaccount_id": "SUB1", "general_trade_id": "G1"}
            ), mock.patch.object(
                trade_1415, "fetch_subaccount_holdings", return_value={"holdings": []}
            ), mock.patch.object(
                trade_1415, "probe_us_quota_pool", side_effect=fake_probe
            ), mock.patch.object(
                trade_1415, "resolve_buy_orders_with_backups", side_effect=lambda buys, **_kw: ([], [])
            ), mock.patch.object(
                trade_1415, "submit_live_buys", return_value=[]
            ), mock.patch.object(
                trade_1415, "build_and_write_outputs", return_value={"dashboard": data_dir / "dashboard.json"}
            ), mock.patch.object(
                trade_1415, "send_wechat_notice"
            ):
                trade_1415.run_trade_pipeline(dry_run=True, force_non_trading_day=True)
                trade_1415.run_trade_pipeline(dry_run=False, force_non_trading_day=True)

            self.assertEqual(captured_broker_fns, [None, preflight_buy_check])

    def test_p12_startup_single_equity_cap_and_seamless_switch_to_25pct(self):
        cap = float(self.cfg["startup_single_equity_max_yuan"])
        # 1. Startup phase (< 3000): 110026 held at cap-100, wants 2.0x (200) -> clipped to 100 (stops at cap)
        metrics = self._base_metrics(pe=60.0, bias=1.0)
        metrics["110026.OF"]["pe5y"] = 10.0  # 2.0x candidate
        metrics["001052.OF"]["pe5y"] = 25.0  # 1.5x candidate (< 35%)
        dec_clip = evaluate_day(
            trade_date="2026-12-21",
            funds=self.funds,
            metrics_by_code=metrics,
            holdings_value={"110026.OF": cap - 100.0, "002610.OF": 200.0, "011614.OF": 100.0},
            last_rebal_gap_days={},
            pending_rebal_cash=200.0,
            cfg=self.cfg,
        )
        buy_map = {b["code"]: b["amount"] for b in dec_clip["buys"]}
        self.assertEqual(buy_map.get("110026"), 100.0)
        # Rebalance buys must NOT push 110026 above cap during startup
        rebal_map = {b["code"]: b["amount"] for b in dec_clip["rebalance_buys"]}
        self.assertNotIn("110026", rebal_map)

        # 2. Startup phase (< 3000): 110026 already at cap -> skipped completely, budget goes to 001052 & defensive
        dec_skip = evaluate_day(
            trade_date="2026-12-21",
            funds=self.funds,
            metrics_by_code=metrics,
            holdings_value={"110026.OF": cap, "002610.OF": 200.0, "011614.OF": 100.0},
            last_rebal_gap_days={},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        buy_map_skip = {b["code"]: b["amount"] for b in dec_skip["buys"]}
        self.assertNotIn("110026", buy_map_skip)
        self.assertEqual(buy_map_skip.get("001052"), 150.0)
        self.assertTrue(any(b["asset_class"] in ("gold", "bond") for b in dec_skip["buys"]))

        # 3. Mature phase (>= 4800): total = 6000, 110026 at 1200 (20% < 25%, room = 400) -> seamlessly allows 200!
        dec_mature = evaluate_day(
            trade_date="2026-12-21",
            funds=self.funds,
            metrics_by_code=metrics,
            holdings_value={"110026.OF": 1200.0, "003376.OF": 4800.0},
            last_rebal_gap_days={},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        buy_map_m = {b["code"]: b["amount"] for b in dec_mature["buys"]}
        self.assertEqual(buy_map_m.get("110026"), 200.0)

    def test_p13_dashboard_frontend_omits_win_rate_and_red_green_stats(self):
        app_js = (Path(__file__).resolve().parents[1] / "dashboard" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("日胜率", app_js)
        self.assertNotIn("红/${lossDays}绿", app_js)
        self.assertIn("period-strip-4", app_js)

    def test_v22_p0_overweight_guard_blocks_cheap_zone_forced_sell_and_allows_neutral_overweight(self):
        # Case 1: Total = 5000 (>= 4800), CYB is 40% (2000) and bounces bias60=+3.5%, BUT PE5Y is still 12% (< 50%)!
        # V2.2 must NOT force-sell cheap bottom chips.
        m = self._base_metrics(pe=60.0, bias=1.0)
        m["110026.OF"].update({"pe5y": 12.0, "bias60_pct": 3.5})
        holdings = {"110026.OF": 2000.0, "003376.OF": 3000.0}
        dec_cheap = evaluate_day(
            trade_date="2026-12-28",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 30 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec_cheap["sells"], [])

        # Case 2: CYB at 30% (between 25% stop-buy and 35% trim line) with PE5Y=58% -> still NO forced sell (buffer works)
        m_mid = self._base_metrics(pe=60.0, bias=1.0)
        m_mid["110026.OF"].update({"pe5y": 58.0, "bias60_pct": 3.5})
        dec_buf = evaluate_day(
            trade_date="2026-12-28",
            funds=self.funds,
            metrics_by_code=m_mid,
            holdings_value={"110026.OF": 1500.0, "003376.OF": 3500.0},
            last_rebal_gap_days={f["thscode"]: 30 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(dec_buf["sells"], [])

        # Case 3: CYB at 40% (>= 35% trim line) AND PE5Y=58% (>= 50% neutral) AND bias60=+3.5% -> triggers 20% trim!
        dec_trim = evaluate_day(
            trade_date="2026-12-28",
            funds=self.funds,
            metrics_by_code=m_mid,
            holdings_value={"110026.OF": 2000.0, "003376.OF": 3000.0},
            last_rebal_gap_days={f["thscode"]: 30 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertEqual(len(dec_trim["sells"]), 1)
        self.assertEqual(dec_trim["sells"][0]["code"], "110026")
        self.assertEqual(dec_trim["sells"][0]["sell_amount"], 400.0)

    def test_v22_p0_style_bucket_cap_blocks_dual_growth_piling(self):
        # Simulate actual 2026-12-25 portfolio: CYB 1160 + KC50 596 = 1756 > 1600 startup cn_growth cap!
        m = self._base_metrics(pe=65.0, bias=0.5)
        m["110026.OF"].update({"pe5y": 5.6, "bias60_pct": -5.0})
        m["011614.OF"].update({"pe5y": None, "bias60_pct": -7.0})
        m["002610.OF"].update({"bias60_pct": -6.0})
        m["003376.OF"].update({"bias60_pct": 0.2})
        holdings = {
            "110026.OF": 1160.25,
            "011614.OF": 596.27,
            "002610.OF": 597.13,
            "050025.OF": 202.81,
        }
        dec = evaluate_day(
            trade_date="2026-12-28",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        buy_codes = [b["code"] for b in dec["buys"]]
        # Neither CYB nor KC50 can be bought because cn_growth bucket (1756) exceeds 1600 cap
        self.assertNotIn("110026", buy_codes)
        self.assertNotIn("011614", buy_codes)
        self.assertTrue(any(x["code"] == "011614" for x in dec["style_bucket_blocked"]))
        # Defensive buy must go to Bond (003376, 0% < 15% target) instead of Gold (002610, 23.4% > 15% target)
        self.assertIn("003376", buy_codes)
        self.assertNotIn("002610", buy_codes)

    def test_v22_p1_us_core_floor_and_vol_normalized_scoring(self):
        # CYB (PE5Y=10) and HS300 (PE5Y=25) are both cheap, US (bias60=-1.5%, weight=5% < 15% floor)
        # V2.2 US core floor reserves 2nd equity slot for US instead of letting 2 A-share equities squeeze US out!
        m = self._base_metrics(pe=65.0, bias=1.0)
        m["110026.OF"].update({"pe5y": 10.0, "bias60_pct": -4.0})
        m["460300.OF"].update({"pe5y": 25.0, "bias60_pct": -3.0})
        m["050025.OF"].update({"pe5y": None, "bias60_pct": -1.5, "vol60_monthly_pct": 3.0})
        holdings = {"110026.OF": 400.0, "460300.OF": 400.0, "050025.OF": 100.0, "003376.OF": 1100.0}
        dec = evaluate_day(
            trade_date="2026-12-28",
            funds=self.funds,
            metrics_by_code=m,
            holdings_value=holdings,
            last_rebal_gap_days={},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        buy_codes = [b["code"] for b in dec["buys"]]
        self.assertIn("050025", buy_codes)
        us_buy = next(b for b in dec["buys"] if b["code"] == "050025")
        self.assertIn("海外核心底线", us_buy["reason"])

    def test_v22_p2_high_redeem_fee_hurdle_and_falling_knife_cooldown_and_tier3_cleanup(self):
        from core.us_quota import evaluate_us_tier3_cleanup

        # 1) High redeem fee (> 0.1%, e.g. 0.5%) raises PE5Y sell threshold from 75% -> 80%
        m_high = self._base_metrics(pe=60.0, bias=2.0)
        m_high["001052.OF"].update({"pe5y": 77.0, "bias60_pct": 3.0})
        holdings = {"001052.OF": 1500.0, "003376.OF": 4500.0}
        dec_blocked_by_fee = evaluate_day(
            trade_date="2026-12-28",
            funds=self.funds,
            metrics_by_code=m_high,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 30 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            eligible_sell_value={"001052.OF": 1500.0},
            expected_sell_fee_rates={"001052.OF": 0.005},
        )
        self.assertEqual(dec_blocked_by_fee["sells"], [])

        # At 0.0% fee, PE5Y=77.0 sells normally
        dec_zero_fee = evaluate_day(
            trade_date="2026-12-28",
            funds=self.funds,
            metrics_by_code=m_high,
            holdings_value=holdings,
            last_rebal_gap_days={f["thscode"]: 30 for f in self.funds},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            eligible_sell_value={"001052.OF": 1500.0},
            expected_sell_fee_rates={"001052.OF": 0.0},
        )
        self.assertEqual(len(dec_zero_fee["sells"]), 1)

        # 2) Falling-knife cooldown: 3 consecutive high-mult days steps 2.0x down to 1.0x
        m_dip = self._base_metrics(pe=65.0, bias=0.5)
        m_dip["110026.OF"].update({"pe5y": 10.0, "bias60_pct": -7.0, "est_nav": 1.0})
        dec_cd = evaluate_day(
            trade_date="2026-12-28",
            funds=self.funds,
            metrics_by_code=m_dip,
            holdings_value={"110026.OF": 400.0},
            last_rebal_gap_days={},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
            recent_buy_context={
                "110026.OF": {"high_mult_streak": 3, "days_since_last_buy": 1, "last_buy_nav": 1.05}
            },
        )
        cyb_buy = next(b for b in dec_cd["buys"] if b["code"] == "110026")
        self.assertEqual(cyb_buy["amount"], 100.0)
        self.assertEqual(cyb_buy["multiplier"], 1.0)
        self.assertEqual(len(dec_cd["cooldown_stepdowns"]), 1)

        # 3) Defensive intraday anti-chase guard blocks gold spiking > +2.0%
        m_gold_spike = self._base_metrics(pe=65.0, bias=1.0)
        m_gold_spike["002610.OF"].update({"bias60_pct": -2.0, "intraday_pct": 2.6})
        m_gold_spike["003376.OF"].update({"bias60_pct": 2.0})  # bond over max_bias so only gold would qualify
        dec_gs = evaluate_day(
            trade_date="2026-12-28",
            funds=self.funds,
            metrics_by_code=m_gold_spike,
            holdings_value={"110026.OF": 500.0},
            last_rebal_gap_days={},
            pending_rebal_cash=0.0,
            cfg=self.cfg,
        )
        self.assertNotIn("002610", [b["code"] for b in dec_gs["buys"]])
        self.assertTrue(any(x["code"] == "002610" for x in dec_gs["intraday_blocked"]))

        # 4) US Tier 3 cleanup hint fires when core_avail >= 100 and Tier 3 is fee-free or profit covers fee
        hints = evaluate_us_tier3_cleanup(
            holdings_by_code={"519981": 150.0, "096001": 120.0},
            quota_monitor={"core_avail": 150.0},
            pool=self.pool,
            eligible_sell_by_code={"519981": 150.0, "096001": 120.0},
            fee_rates_by_code={"519981": 0.005, "096001": 0.0},
            profit_pct_by_code={"519981": 2.5, "096001": -1.0},
        )
        self.assertEqual([h["code"] for h in hints], ["519981", "096001"])

    def test_v22_store_recent_buy_context_and_backtest_fees_yearly(self):
        with tempfile.TemporaryDirectory() as td:
            with Store(Path(td) / "v22_ctx.db") as store:
                dates = [f"2026-01-{d:02d}" for d in range(1, 29)] + [f"2026-02-{d:02d}" for d in range(1, 29)] + [
                    f"2026-03-{d:02d}" for d in range(1, 20)
                ]
                for idx_f, f in enumerate(self.funds):
                    nav_rows = [(d, 1.0 + 0.001 * i + 0.01 * idx_f) for i, d in enumerate(dates)]
                    ind_rows = [(d, 25.0 if f["asset_class"] == "equity" else None, 40.0, 0.0) for d in dates]
                    store.upsert_nav_rows(f["thscode"], nav_rows)
                    store.upsert_indicator_rows(f["thscode"], ind_rows)

                # Record 3 consecutive 200-RMB buys for 110026 ending on dates[-2]
                for d_buy in dates[-4:-1]:
                    store.record_order(d_buy, "110026", "易方达创业板", "BUY", 200.0, "基金公司确认成功", f"O-{d_buy}")
                navs = {f["thscode"]: store.load_nav_series(f["thscode"]) for f in self.funds}
                ctx = store.recent_equity_buy_context(navs, dates, as_of_date=dates[-1], unit_amount=100.0)
                self.assertEqual(ctx["110026.OF"]["high_mult_streak"], 3)
                self.assertEqual(ctx["110026.OF"]["days_since_last_buy"], 1)

                bt = run_or_load_backtest(store, self.pool, self.cfg, force=True)
                self.assertIn("total_buy_fees", bt["summary"])
                self.assertIn("total_fees", bt["summary"])
                self.assertIn("yearly_breakdown", bt["summary"])
                self.assertGreater(bt["summary"]["total_buy_fees"], 0.0)
                self.assertTrue(len(bt["summary"]["yearly_breakdown"]) >= 1)


if __name__ == "__main__":
    unittest.main()
