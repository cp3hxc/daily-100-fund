"""Unit tests for the zero-dependency doctor onboarding check."""

import unittest
from unittest import mock

from core.broker_ths import BrokerError, submit_live_buys, submit_live_sells
from workflows.cli import _scheduler_template_for_os, build_doctor_report


class TestCliDoctor(unittest.TestCase):
    def test_scheduler_template_mapping(self) -> None:
        self.assertEqual(_scheduler_template_for_os("Darwin"), "ops/install_macos_launchd.sh")
        self.assertEqual(_scheduler_template_for_os("Windows"), "ops/windows_task_scheduler.ps1")
        self.assertEqual(_scheduler_template_for_os("Linux"), "ops/crontab.example")

    def test_build_doctor_report_structure(self) -> None:
        report = build_doctor_report()
        self.assertTrue(report["ok"])
        self.assertIn("stage", report)
        self.assertIn("stage_label", report)
        self.assertIsInstance(report["stage_label"], str)
        self.assertTrue(report["stage_label"])
        self.assertIn("python", report)
        self.assertIn("platform", report)
        self.assertIn("config", report)
        self.assertIn("providers", report)
        self.assertIn("broker_cli_version", report["providers"])
        self.assertIn("broker_cli_version_ok", report["providers"])
        self.assertIn("state", report)
        self.assertIsInstance(report["next_steps"], list)
        self.assertTrue(any("--dry-run" in step for step in report["next_steps"]))
        self.assertIsInstance(report["upgrade_menu"], list)
        self.assertGreaterEqual(len(report["upgrade_menu"]), 4)
        ids = {item["id"] for item in report["upgrade_menu"]}
        self.assertTrue({"valuation_source", "live_broker", "auto_schedule", "custom_pool"}.issubset(ids))

    def test_dry_run_submit_buys_and_sells_never_require_broker_cli(self) -> None:
        with mock.patch("core.broker_ths._run_cli", side_effect=BrokerError("aijijin not installed")):
            buy_res = submit_live_buys(
                [{"code": "110026", "name": "易方达创业板ETF联接A", "amount": 100.0}],
                subaccount_id="",
                dry_run=True,
            )
            sell_res = submit_live_sells(
                [{"code": "002610", "thscode": "002610.OF", "name": "博时黄金ETF联接A", "sell_amount": 200.0}],
                subaccount_id="",
                dry_run=True,
            )
        self.assertEqual(len(buy_res), 1)
        self.assertEqual(buy_res[0]["status"], "DRY_RUN_READY")
        self.assertEqual(len(sell_res), 1)
        self.assertEqual(sell_res[0]["status"], "DRY_RUN_READY")


if __name__ == "__main__":
    unittest.main()
