---
name: daily-100-fund
description: "Zero-dependency Python 3.9+ mutual fund DCA backtesting, valuation radar, and static dashboard Agent Skill. Defaults to read-only dry-run mode with a built-in zero-key public NAV provider, and supports explicit opt-in live execution via thsfund (aijijin CLI)."
---

# daily-100-fund（两点半百元定投 Agent）

开源、零第三方依赖（Python 3.9+ 标准库）的场外基金定投管理与可视化看板套件。兼容 **Claude Code / Cursor / Codex / Antigravity / WorkBuddy** 等任意支持 `SKILL.md` 的 Agent Harness。

## 核心规则（3 条大白话）

每只固定买 **100 元**，每个交易日买 **0~3 只**（当日投入 0~300 元）：

1. **便宜才买宽基（最多 2 只）**：盯 6 只 A 股核心宽基的近 5 年 PE 分位（科创 50 用 60 日均线偏离避免调样跳变）。挑处于低估区且没短期追高里最便宜的 1 只；若第 2 名也进入深度低估区，再加买第 2 只（单只占总仓位 `>= 25%` 暂停加仓）。
2. **留 3 成黄金和国债打底（最多 1 只）**：黄金+国债合计不到总仓位 30%（或今日没有合格宽基）且近期没追高时，补 1 只更便宜的黄金或国债。若股、债、金全都在高位，今天 **0 元管住手**。
3. **涨贵了换便宜的（止盈 = 调仓）**：某只持仓宽基 `PE分位 >= 75%`（或均线偏离 `>= +10%`）或单只占比超 `25%`，且距离上次调仓已满 15 个交易日时，卖出 20% 落袋，到账后换进当下更便宜的标的。

## 常用命令（在项目根目录执行）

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
