<div align="center">

# daily-100-fund

### Spend 100 CNY a Day on Mutual Funds — Guided by Ultra-Simple, Transparent Rules

**Zero third-party Python dependencies · Flat 100 CNY V3.0 · Public live-money ledger**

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
> **Flat 100 CNY per fund**, up to **3 funds / 300 CNY per day**, Strategy **V3.0** (asset-native deep-value thresholds across 7 assets, pure-core US QDII only, position caps that pause new buys without ever forcing low-price sells, and only 2 sell triggers). Real live holdings and 3-year fee-adjusted historical backtests are strictly separated.

---

## What You Need Before Starting

| Setup Mode | Requirements | Cost / Effort | What You Get |
| :--- | :--- | :--- | :--- |
| **1. Mobile Only (No Install)** | Mobile browser + any AI chat app | **Free · 0 setup** | Check daily valuations on the [public dashboard](https://cp3hxc.github.io/daily-100-fund/) + copy the pre-trade discipline prompt in [`docs/MOBILE_PROMPT.md`](docs/MOBILE_PROMPT.md) |
| **2. Desktop Dry-Run Simulation (Recommended First Step)** | macOS / Windows + Python 3.9+ + any local AI agent (**WorkBuddy / QwenWork / Doubao Desktop / Antigravity / Claude Code / Cursor**) or 4 shell commands | **No account · No API key · ~3 mins** | Fetches 3–5 years of free public NAV data & dividend yield spreads, runs backtests, produces daily dry-run decisions, and opens the local web dashboard |
| **3. Live Execution Parity (Optional)** | Same as above plus:<br>① A Tonghuashun iFund account (use an isolated subaccount)<br>② Official [`Hithink-Tech-Org/ThsFund-Skill`](https://github.com/Hithink-Tech-Org/ThsFund-Skill) (`aijijin >= 0.3.0`)<br>③ Optional `FUYAO_API_KEY` for 5-year PE percentiles and intraday snapshots | User's own fund account + official tool auth | Defaults to **preview first → human confirmation → submit**, with full unattended scheduling steps documented in [`docs/AUTO_TRADING_GUIDE.md`](docs/AUTO_TRADING_GUIDE.md) |

---

## Quick Start (3 Minutes, Zero Keys)

### Option A: Paste One Prompt Into Your Desktop AI Agent

Works with **WorkBuddy, QwenWork, Doubao Desktop, Antigravity, Claude Code, and Cursor** (powered by [`SKILL.md`](SKILL.md)):

```text
Please install https://github.com/cp3hxc/daily-100-fund locally following its SKILL.md in two steps:
Step 1 (dry-run first, never place real orders): download the repo (use ZIP if git is missing), check Python >=3.9 and run `workflows/cli.py doctor`, keep `live_enabled: false`, run `init` and `daily --dry-run`, start `serve --port 8230`, and share the local URL and today's simulated decision.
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

## Strategy V3.0 Rules (Ultra-Simple, Flat 100 CNY)

Tracks **7 low-fee OTC asset classes** (6 core tracks + 1 zero-fee ultra-short bond piggybank, all customizable in [`config/pool.json`](config/pool.json); retired legacy holdings live in `legacy_tracks` as hold-only until genuine overheat):

1. **Flat 100 CNY per fund, max 3 funds / 300 CNY per day** (zero 1.5x/2.0x multipliers, zero spacing cooldown):
   - **CSI 300**: `PE5Y < 35%` & `Bias60 <= +2%` (zero-key fallback `Bias60 <= -3%`) — Cap `700 CNY` startup / `28%` mature.
   - **CSI Dividend**: `Dividend Yield - 10Y CGB >= 2.0%` & `Bias60 <= -1.5%` — Cap `700 CNY` / `28%`.
   - **US Broad Index**: `Bias60 <= -1.0%`, **strictly pure Tier 1+2 core QDII only** (never touches high-fee equal-weight Tier 3) — Cap `700 CNY` / `28%`.
   - **ChiNext**: `PE5Y < 30%` & `Bias60 <= -3.0%` (zero-key fallback `Bias60 <= -5%`) — Cap `500 CNY` / `20%`.
   - **Gold**: `Bias60 <= 0.0%` — Cap `400 CNY` / `15%`.
   - **Policy Bank Bond**: Companion `100 CNY` on deep-value days if budget remains and bond weight `< 18%` (`Bias60 <= +1.5%`) — Cap `800 CNY` / `40%`.
   - **Ultra-Short Bond Piggybank**: Automatically saves `100 CNY` on zero-deep-value days (up to `30%`, 0% buy/redeem fee after 7 days); reloads `30%` (`200–500 CNY`) fee-free on deep-value dips when balance `>= 400 CNY`.
2. **Caps pause buys — NEVER force-sell**: Below **3,000 CNY** total value, startup CNY caps apply; at **3,000 CNY+**, mature weight caps apply seamlessly. Reaching a cap only pauses new buys and never triggers a forced sale.
3. **Only 2 sell triggers (strict FIFO `>= 7` calendar-day fee guard)**:
   - **Genuine overheat take-profit (`20%`)** when holding `>= 1,000 CNY` hits its asset-native overheat line (20-trading-day cooldown).
   - **Ultra-short bond zero-fee reload (`30%`)** on deep-value days (10-trading-day cooldown).
4. **Intraday anti-chase guard**: Skips any asset up `>= +2.0%` intraday, and suppresses single-day PE5Y data jumps `> 30%`.

---

## Safety & Disclaimer

- **Read-only by default**: No broker API is called unless you manually set `"live_enabled": true` in `config/local.json`.
- **Duplicate lock & no blind retries**: Same-day live duplicates and partial-execution aborts immediately lock execution until manual order verification.
- **Privacy isolation**: `config/local.json`, `data/`, and `logs/` are gitignored; `scripts/sync_live_dashboard.py` and `scripts/sync_from_live.py` run whitelist and regex privacy checks.

This repository is an open-source technical tool and personal record. It is **not investment advice** and makes no return guarantees.
