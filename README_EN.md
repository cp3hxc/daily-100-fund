<div align="center">

# daily-100-fund

### Spend 100 CNY a Day on Mutual Funds — Guided by Simple, Transparent Rules

**Zero third-party Python dependencies · 3 plain rules · Public live-money ledger**

[简体中文](README.md) · **English**

[![Live Dashboard](https://img.shields.io/badge/🔴_LIVE_DASHBOARD-Real_Holdings_%26_Decisions-DB2142?style=for-the-badge)](https://cp3hxc.github.io/daily-100-fund/)
[![Unit Tests](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml)
[![HOL Plugin Scanner](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B_Zero_Deps-1F3A5F?style=flat-square)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

</div>

---

> [!IMPORTANT]
> ### 🔴 Public Live Portfolio Dashboard
>
> **👉 [cp3hxc.github.io/daily-100-fund](https://cp3hxc.github.io/daily-100-fund/)**
>
> Base unit **100 CNY** (`1x / 1.5x / 2x`), daily cap **300 CNY**, Strategy **V2.1.1** (includes tiered US broad-index QDII quota splitting and an 800 CNY single-equity cap during startup below 3,000 CNY). Real live holdings and 3-year historical backtests are strictly separated.

---

## What You Need Before Starting

| Setup Mode | Requirements | Cost / Effort | What You Get |
| :--- | :--- | :--- | :--- |
| **1. Mobile Only (No Install)** | Mobile browser + any AI chat app | **Free · 0 setup** | Check daily valuations on the [public dashboard](https://cp3hxc.github.io/daily-100-fund/) + copy the pre-trade discipline prompt in [`docs/MOBILE_PROMPT.md`](docs/MOBILE_PROMPT.md) |
| **2. Desktop Dry-Run Simulation (Recommended First Step)** | macOS / Windows + Python 3.9+ + any local AI agent (**WorkBuddy / QwenWork / Doubao Desktop / Antigravity / Claude Code / Cursor**) or 4 shell commands | **No account · No API key · ~3 mins** | Fetches 3–5 years of free public NAV data, runs backtests, produces daily dry-run decisions, and opens the local web dashboard |
| **3. Live Execution Parity (Optional)** | Same as above plus:<br>① A Tonghuashun iFund account (use an isolated subaccount)<br>② Official [`Hithink-Tech-Org/ThsFund-Skill`](https://github.com/Hithink-Tech-Org/ThsFund-Skill) (`aijijin >= 0.3.0`)<br>③ Optional `FUYAO_API_KEY` for 5-year PE percentiles and intraday snapshots | User's own fund account + official tool auth | Defaults to **preview first → human confirmation → submit**, with full unattended scheduling steps documented in [`docs/AUTO_TRADING_GUIDE.md`](docs/AUTO_TRADING_GUIDE.md) |

---

## Quick Start (3 Minutes, Zero Keys)

### Option A: Paste One Prompt Into Your Desktop AI Agent

Works with **WorkBuddy, QwenWork, Doubao Desktop, Antigravity, Claude Code, and Cursor** (powered by [`SKILL.md`](SKILL.md)):

```text
Please install https://github.com/cp3hxc/daily-100-fund locally following its SKILL.md in two steps:
Step 1 (dry-run first, never place real orders): download the repo (use ZIP if git is missing), check Python >=3.9 and run `workflows/cli.py doctor`, keep `live_enabled: false`, run `init` and `run --dry-run`, start `serve --port 8230`, and share the local URL and today's simulated decision.
Step 2 (after dry-run succeeds): show me the optional upgrade menu (PE valuation source, official ThsFund-Skill live trading with confirmation or scheduled automation, or custom fund pool).
```

### Option B: 4 Commands (Pure Python Standard Library)

```bash
git clone https://github.com/cp3hxc/daily-100-fund.git && cd daily-100-fund
python3 workflows/cli.py init
python3 workflows/cli.py run --dry-run
python3 workflows/cli.py serve
```

Offline 3-second UI preview: `python3 workflows/cli.py serve --demo`.

---

## Strategy V2.1 Rules & Safety Guards

Tracks **9 low-fee OTC asset classes** (5 A-share broad indices + **1 tiered US broad-index QDII basket** + gold + policy bank bond + ultra-short bond piggybank, all customizable in [`config/pool.json`](config/pool.json)):

1. **Buy more when cheaper (100 / 150 / 200 CNY, capped at 300 CNY/day)** across up to 2 equity tracks.
2. **Three hard discipline rules**:
   - Skip any equity fund up `> +2%` intraday (no chasing rallies); prioritize intraday dips `<= -1.5%`.
   - Below 3,000 CNY total holdings, cap any single equity track at **800 CNY** (switching to a **25%** weight cap once total holdings reach 3,000 CNY).
   - Strict **FIFO `>= 7` calendar days** holding check on all redemptions to avoid 1.5% short-term penalty fees, plus automatic **QDII quota probing & basket splitting** (`core/us_quota.py`) when US funds enforce daily purchase caps.
3. **Defensive cushion + piggybank**: Maintain gold + bonds toward 30%–40%; when all equities look expensive, automatically park 100 CNY in the ultra-short bond piggybank (up to 30%), reload 25% into deep-value dips when eligible (`>= 200 CNY`, 7+ calendar days), and trim 20% after 15 trading days when overbought.

---

## Safety & Disclaimer

- **Read-only by default**: No broker API is called unless you manually set `"live_enabled": true` in `config/local.json`.
- **Duplicate lock & no blind retries**: Same-day live duplicates and partial-execution aborts immediately lock execution until manual order verification.
- **Privacy isolation**: `config/local.json`, `data/`, and `logs/` are gitignored; `scripts/sync_live_dashboard.py` and `scripts/sync_from_live.py` run whitelist and regex privacy checks.

This repository is an open-source technical tool and personal record. It is **not investment advice** and makes no return guarantees.
