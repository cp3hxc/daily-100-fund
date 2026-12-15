<div align="center">

# daily-100-fund · Autonomous 100-CNY/Day Mutual Fund DCA Agent

**A zero-dependency, transparent, rules-based mutual fund DCA agent with a live public dashboard**

[简体中文](README.md) · **English**

[![Live Dashboard](https://img.shields.io/badge/Live_Dashboard-Public_Real_Money_Tracker-DB2142?style=for-the-badge)](https://cp3hxc.github.io/daily-100-fund/)
[![Unit Tests](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml)
[![HOL Plugin Scanner](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B_Zero_Dependencies-1F3A5F?style=flat-square)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

[Live Public Dashboard](https://cp3hxc.github.io/daily-100-fund/) · [10-Second Quickstart](#10-second-quickstart-zero-dependencies-zero-keys) · [3 Transparent Rules](#3-transparent-rules) · [Agent Skill Usage](#use-as-an-ai-agent-skill)

</div>

---

## Why This Project?

Most open-source AI trading repos look the same: dozens of heavy dependencies, five LLM personas debating in the terminal burning tokens, and backtests or paper trades on synthetic data. When the market is 45 minutes from close, you still hesitate over what to buy and end up chasing rallies or freezing on dips.

`daily-100-fund` takes the opposite approach:
- **No black-box predictions**: deterministic, valuation-driven rules you can audit in 30 seconds — no LLM guessing tomorrow's price.
- **Zero third-party dependencies**: pure Python 3.9+ standard library + SQLite + static vanilla HTML/CSS/JS dashboard. Zero `pip install`, runs end-to-end in 1–4 seconds.
- **Real skin in the game**: runs every trading day at `14:15` (China A-share mutual fund cutoff) in an isolated sub-account with 100–300 CNY/day. Both the **code and live performance** are public on the [Live Dashboard](https://cp3hxc.github.io/daily-100-fund/) (sanitized and synced automatically to GitHub Pages).

> **Safety First**: Defaults to **read-only / dry-run mode** (`live_enabled: false`). It never places a real order unless you explicitly opt in and configure your own broker CLI. Not financial advice; no return guarantees.

---

## Dashboard Preview

The static web dashboard ships with **8 modular cards** that strictly separate **live real-money performance** from **3-year historical backtests**. It also supports responsive presets (1160px desktop, 680px newsletter card, 460px mobile card) and clean single-card capture mode (`?shot=card-radar&w=680`).

<p align="center">
  <a href="https://cp3hxc.github.io/daily-100-fund/" target="_blank">
    <img src="docs/assets/dashboard-overview.png" alt="daily-100-fund Live Dashboard Overview" width="100%" />
  </a>
  <br />
  <em>▲ Desktop overview (click to open the live public dashboard)</em>
</p>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/card-radar.png" alt="8-Fund Valuation Radar" width="100%" />
      <br />
      <sub><b>8-Fund Valuation Radar</b>: 5-year PE percentile for broad-market indices, 60-day MA deviation for STAR 50, Gold & Bonds</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/card-perf.png" alt="3-Year Backtest vs Benchmarks" width="100%" />
      <br />
      <sub><b>3-Year Backtest vs Benchmarks</b>: equal-weight DCA & CSI 300 comparison, isolated from live holdings</sub>
    </td>
  </tr>
</table>

<details>
<summary>Expand: Daily Decision Poster Card</summary>
<p align="center">
  <img src="docs/assets/card-poster.png" alt="Daily Decision Poster Card" width="520" />
</p>
</details>

---

## 3 Transparent Rules

The default universe covers **8 asset tracks × 8 China A-share Class-A mutual funds** (all 100 CNY minimum, non-QDII, uniform T+1 settlement — fully customizable in [`config/pool.json`](config/pool.json) and [`config/strategy.json`](config/strategy.json)):

- **Core Equity Pool (6 funds)**: CSI 300, CSI 500, CSI 1000, ChiNext, STAR 50, CSI Dividend
- **Defensive Ballast Pool (2 funds)**: Gold, 7–10Y Policy Bank Bonds

Every trading day at `14:15`, each selected fund gets a fixed **100 CNY** ticket, buying **0–3 funds (0–300 CNY)** per day:

1. **Buy cheap broad-market equities (up to 2 funds)**: pick the cheapest equity fund with 5Y PE percentile `< 50%` (STAR 50 uses 60-day MA deviation `<= -3%` to avoid index constituent jumps) and no short-term chase. If the #2 candidate is deeply undervalued (`PE percentile < 35%`), buy it as well (pause adding once any single fund reaches `>= 25%` weight).
2. **Keep 30% in Gold & Bonds (up to 1 fund)**: when Gold + Bonds are below `30%` of total holdings (or no equity fund qualifies) and not overextended short-term, add the cheaper defensive fund. **If equities, gold, and bonds are all expensive, invest 0 CNY and sit on your hands.**
3. **Trim expensive winners & rotate (take profit = rebalance)**: if an equity holding reaches `PE percentile >= 75%` (or weight `> 25%`) and at least 15 trading days have passed since its last rebalance, redeem `20%` and rotate proceeds into cheaper tracks.

---

## Daily Automated Pipeline

```mermaid
flowchart LR
    A["13:55 Precheck<br/>precheck"] --> B["14:15 Incremental Fetch<br/>SQLite last_date+1"]
    B --> C["Deterministic Engine<br/>0–3 Fund Decisions"]
    C --> D{"live_enabled?"}
    D -- "false (default)" --> E["Dry-Run Simulation<br/>Logs & Local Dashboard"]
    D -- "true (opt-in)" --> F["Isolated Sub-Account Order<br/>Idempotent & No Auto-Retry"]
    F --> G["Rebuild dashboard.json<br/>Send Notification"]
    G --> H["Sanitized Sync to GitHub Pages<br/>Public Dashboard Update"]
    H --> I["Next Day 09:00 T+1 Reconcile<br/>Confirm Shares & Real P&L"]
```

---

## 10-Second Quickstart: One-Prompt Agent Setup or Manual Run

No `pip install`, no API key registration, and no brokerage login required to try it out.

### 🤖 Recommended: One-Prompt Autonomous Setup (Claude Code / Cursor / WorkBuddy / Doubao / OpenClaw)

If you use an AI agent with local tool execution, paste this prompt directly — no manual CLI commands needed:

```text
Deploy https://github.com/cp3hxc/daily-100-fund locally in safe dry-run mode:
1. If git is unavailable, download and extract the GitHub main branch ZIP;
2. Run workflows/cli.py doctor (use python3, python, or py -3 on Windows) to verify Python >= 3.9;
3. Keep live_enabled: false (read-only dry-run), then run init and run --dry-run;
4. Start the local 8-card dashboard (serve --port 8230) and share the URL plus today's simulated decision.
```

> The bundled [`SKILL.md`](SKILL.md) includes a step-by-step onboarding SOP so compatible agents automatically handle OS detection, zero-key dry-run verification, and optional Windows/macOS scheduler setup.

---

### Manual Run: 3 Progressive Tiers

### L0: Offline Demo Dashboard (3 seconds)

```bash
git clone https://github.com/cp3hxc/daily-100-fund.git
cd daily-100-fund
python3 workflows/cli.py doctor       # Instant offline environment & scheduler check
python3 workflows/cli.py serve --demo
```

### L1: Real NAV + 3-Year Backtest + Today's Dry-Run Decision (5 seconds, Zero Keys)

Includes a built-in **zero-key public NAV provider** that fetches 3–5 years of real historical NAV for all 8 funds and evaluates them with 60-day MA deviation:

```bash
python3 workflows/cli.py init          # Fetch real historical NAV + run 3-year benchmark backtest
python3 workflows/cli.py run --dry-run # Generate today's real buy/hold decision (read-only)
python3 workflows/cli.py serve         # Open http://127.0.0.1:8230 to inspect the 8-card dashboard
```

> **Optional Pro Data Provider**: set `FUYAO_API_KEY` (or `HITHINK_FINANCE_API_KEY`) for [Fuyao Financial Data API](https://fuyao.aicubes.cn/docs/quickstart/) to automatically upgrade to **5-year PE percentiles + 14:15 intraday index snapshots + official A-share trading calendar**.

### L2: Explicit Opt-In Live Execution (Optional)

To run real daily orders in an isolated sub-account:
1. Copy the private config template: `cp config/local.example.json config/local.json`
2. Install and authorize [Hithink-Tech-Org/ThsFund-Skill](https://github.com/Hithink-Tech-Org/ThsFund-Skill) (`aijijin --version >= 0.3.0`)
3. Create a dedicated sub-account, review broker rules, set `"live_enabled": true` in `config/local.json`, and run:
   ```bash
   python3 workflows/cli.py daily
   ```

> **Built-In Execution Guardrails**:
> - **Same-day idempotency**: blocks duplicate orders if a live order already exists for the day; dry-run never overwrites a live record.
> - **Zero auto-retry on errors**: halts immediately on timeout or ambiguous broker responses; requires verifying order state via `aijijin trade detail` before any manual action.
> - **Strict sanitization**: `config/local.json` and `data/` are gitignored by default; [`scripts/sync_live_dashboard.py`](scripts/sync_live_dashboard.py) enforces a field allowlist and regex checks to prevent leaking account IDs, order IDs, or local paths.

---

## Use as an AI Agent Skill (Local & Cloud Agents)

The repository includes a standard [`SKILL.md`](SKILL.md) with a built-in onboarding SOP:

1. **Local / Desktop Agents (Claude Code, Cursor, Codex, Antigravity, WorkBuddy, OpenClaw)**:
   - Import the repo as a Skill (or paste the one-prompt setup above) and drive workflows in natural language:
     - *"Check my environment and run a dry-run"* → `workflows/cli.py doctor` + `init` + `run --dry-run`
     - *"Which of the 8 funds is cheapest today? Run a dry-run"* → `workflows/cli.py run --dry-run`
     - *"Set up the daily 14:15 schedule for my OS"* → matches `ops/install_macos_launchd.sh`, `ops/windows_task_scheduler.ps1`, or `ops/crontab.example`
     - *"Execute today's 14:15 run and refresh the dashboard"* → `workflows/cli.py daily`
2. **Cloud-Only Chat Agents (Doubao Web, Coze, Dify — no local terminal)**:
   - Point your cloud workflow directly at the live sanitized JSON feed for zero-deployment daily valuation briefings:
   - Public JSON: `https://cp3hxc.github.io/daily-100-fund/data/dashboard.json`

---

## Project Structure & Extensibility

All core modules are decoupled and use only the Python standard library:

```text
daily-100-fund/
├── SKILL.md                        # Cross-harness AI Agent Skill definition
├── config/
│   ├── pool.json                   # Configurable 8-track fund universe (primary + fallbacks)
│   ├── strategy.json               # Valuation thresholds, weight caps, rebalance rules
│   └── local.example.json          # Private config template (default live_enabled: false)
├── core/
│   ├── store.py                    # Incremental SQLite storage (NAV / metrics / orders / backtest)
│   ├── data_provider.py            # Market data providers (zero-key public NAV + Fuyao API)
│   ├── strategy.py                 # Pure-function deterministic strategy engine
│   ├── benchmark.py                # 3-year baseline backtest & incremental benchmark tracker
│   ├── broker_ths.py               # Broker adapter (aijijin CLI with safety guardrails)
│   ├── notifier.py                 # WeChat / ServerChan / PushPlus / WeCom notifications
│   └── dashboard_builder.py        # Sanitized dashboard.json & daily brief generator
├── workflows/                      # init / precheck / daily / run / reconcile / render / serve
├── dashboard/                      # Zero-build 8-card static web dashboard (HTML/CSS/JS)
├── docs/                           # GitHub Pages live dashboard & README screenshots
├── demo/                           # Bundled sanitized demo dataset (--demo mode)
├── scripts/sync_live_dashboard.py  # Zero-intrusion sanitized sync script -> GitHub Pages
├── ops/                            # macOS launchd / Linux cron / Windows scheduler templates
└── tests/                          # Unit tests (CI verified on Python 3.11 / 3.12 / 3.13)
```

> **Bring Your Own Market or Broker**: implement `core/data_provider.py` (NAV & valuation metrics) and `core/broker_ths.py` (holdings & order interface) to reuse the entire strategy engine, backtester, and 8-card dashboard for other markets or paper brokers. PRs are welcome!

---

## Disclaimer

- This repository is an open-source technical tool and personal small-ticket DCA experiment log. **Nothing here constitutes investment advice, return guarantees, or fund recommendations.**
- Historical backtest results validate past rule behavior only and do not predict future returns. Investing involves risk.
- This project is not officially affiliated with Hithink / Tonghuashun or any asset management company.

If you find this open-code, live-money daily experiment useful, consider giving it a **Star** to follow along!
