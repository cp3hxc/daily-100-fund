---
name: daily-100-fund
description: Zero-dependency Python mutual fund DCA backtesting, valuation radar, and static dashboard skill with read-only dry-run default.
license: MIT
---

# daily-100-fund（两点半百元定投 Agent）

开源、零第三方依赖（Python 3.9+ 标准库）的场外基金定投管理与可视化看板套件。兼容 **Claude Code / Cursor / Codex / Antigravity / WorkBuddy** 等任意支持 `SKILL.md` 的 Agent Harness。

## 核心规则（3 条大白话）

每只固定买 **100 元**，每个交易日买 **0~3 只**（当日投入 0~300 元）：

1. **便宜才买宽基（最多 2 只）**：盯 6 只 A 股核心宽基的近 5 年 PE 分位（科创 50 用 60 日均线偏离避免调样跳变）。挑处于低估区且没短期追高里最便宜的 1 只；若第 2 名也进入深度低估区，再加买第 2 只（单只占总仓位 `>= 25%` 暂停加仓）。
2. **留 3 成黄金和国债打底（最多 1 只）**：黄金+国债合计不到总仓位 30%（或今日没有合格宽基）且近期没追高时，补 1 只更便宜的黄金或国债。若股、债、金全都在高位，今天 **0 元管住手**。
3. **涨贵了换便宜的（止盈 = 调仓）**：某只持仓宽基 `PE分位 >= 75%`（或均线偏离 `>= +10%`）或单只占比超 `25%`，且距离上次调仓已满 15 个交易日时，卖出 20% 落袋，到账后换进当下更便宜的标的。

## 首次部署与交互式引导流程（Agent Onboarding SOP）

当用户通过 **WorkBuddy、豆包桌面端/工作台、Claude Code、Cursor、Antigravity、Codex、OpenClaw** 等 Agent 要求“帮我部署/上手 daily-100-fund”时，按以下 4 步自动完成，全程无需用户手敲命令：

1. **获取代码（兼容无 `git` 的 Windows/macOS 环境）**：
   - 有 `git` 时执行 `git clone https://github.com/cp3hxc/daily-100-fund.git`；
   - 若用户本机未安装 `git`，直接下载 `https://github.com/cp3hxc/daily-100-fund/archive/refs/heads/main.zip` 并解压到用户工作目录。
2. **环境自检（自动兼容 `python3` / `python` / `py -3`）**：
   - 在项目根目录运行 `python3 workflows/cli.py doctor`（Windows 可用 `py -3` 或 `python`），确认 Python 版本 `>= 3.9` 且零第三方依赖；
   - 默认保持 `live_enabled: false`（纯只读/演练），**未获用户明确确认前绝不开启实盘下单**。
3. **零 Key 首跑与看板预览（约 5 秒）**：
   - 依次执行 `workflows/cli.py init` → `workflows/cli.py run --dry-run` → 启动 `workflows/cli.py serve --port 8230`；
   - 将本地看板地址 `http://127.0.0.1:8230` 与今日模拟决策摘要反馈给用户。
4. **按需渐进引导（用户确认后再配置）**：
   - **自定义基金池**：引导修改 `config/pool.json` 与 `config/strategy.json`；
   - **每天 14:15 自动定时运行**：根据 `doctor` 返回的 `platform.scheduler_template` 引导配置 `ops/install_macos_launchd.sh`（macOS）、`ops/windows_task_scheduler.ps1`（Windows）或 `ops/crontab.example`（Linux）；
   - **升级 PE 估值或接入实盘**：可选配置 `FUYAO_API_KEY` 或安装 `aijijin` CLI，并在用户确认分仓与规则后才将 `config/local.json` 中 `live_enabled` 设为 `true`。

## 纯云端 / 无本地终端 Agent 用法（豆包网页版 / 豆包工作流 / 扣子）

若当前 Agent 无法执行本地 Python 命令，可直接读取每日自动更新的公开脱敏数据接口，实现零部署估值播报与复盘问答：

- 公开 JSON：`https://cp3hxc.github.io/daily-100-fund/data/dashboard.json`
- 公开看板：`https://cp3hxc.github.io/daily-100-fund/`

## 常用命令（在项目根目录执行）

- **环境与上手自检（离线毫秒级）**：`python3 workflows/cli.py doctor`
- **零配置预览看板（无需 Key / 账号）**：`python3 workflows/cli.py serve --demo`
- 初始化增量缓存与 3 年历史基准回测：`python3 workflows/cli.py init`
- 13:55 盘前健康检查（交易日、数据源、登录态、分仓校验）：`python3 workflows/cli.py precheck`
- **14:15 模拟演练（默认安全，不下单）**：`python3 workflows/cli.py run --dry-run`
- **14:15 一键日更直通执行（需显式开启 `live_enabled: true`）**：`python3 workflows/cli.py daily`
- 次日 09:00 T+1 对账与增量更新对比基准：`python3 workflows/cli.py reconcile`
- 离线仅重刷看板 JSON（不连网、不下单）：`python3 workflows/cli.py render`
- 启动本地 Web 看板：`python3 workflows/cli.py serve --port 8230`

## 安全边界与红线

- **默认纯只读/演练**：`config/local.example.json` 默认 `live_enabled: false`，未由用户显式修改 `config/local.json` 并确认交易规则前，不得提交任何真实申购或赎回订单。
- **不绕过官方 CLI**：实盘交易必须通过 `aijijin` CLI 完成，禁止拼接未公开 HTTP 请求或读取/打印私有 Token。
- **严禁异常自动重试**：下单报错、超时或结果不明时严禁自动重试，必须先调用 `aijijin trade detail --order-id <id>` 核对真实订单状态；对外输出严禁暴露底层状态码。
- **密钥隔离**：`config/local.json` 与 `data/` 已加入 `.gitignore`，严禁将个人账号信息或密钥提交到代码仓库。
