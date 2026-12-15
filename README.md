<div align="center">

# daily-100-fund · 每天两点半，让 AI 帮我花 100 块买基金

**一个零第三方依赖、规则全透明、带公开实盘看板的场外基金定投 Agent**

**简体中文** · [English](README_EN.md)

[![Live Dashboard](https://img.shields.io/badge/Live_Dashboard-实时公开实盘看板-DB2142?style=for-the-badge)](https://cp3hxc.github.io/daily-100-fund/)
[![Unit Tests](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml)
[![HOL Plugin Scanner](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B_零第三方依赖-1F3A5F?style=flat-square)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

[在线看实时实盘看板](https://cp3hxc.github.io/daily-100-fund/) · [10 秒本地预览](#10-秒上手从零配置预览到实盘) · [3 条人话规则](#规则就-3-条大白话) · [Agent Skill 用法](#作为-ai-agent-skill-使用)

</div>

---

## 为什么要写这个项目？

GitHub 上不缺 AI 炒股项目，但逛了一圈发现大多长这样：装几十个依赖包、塞 5 个 LLM 角色在终端里互相吵架烧 Token、跑的还是美股模拟盘——真到下午两点半 A 股快收盘了，还是得自己打开 App 纠结买哪只，结果往往是涨了追高、跌了不敢买。

我想要的东西其实特别朴素：
- **别搞玄学黑盒**：规则要简单到小白 30 秒就能看懂，不靠模型“猜明天涨跌”；
- **别折腾重型环境**：纯 Python 3.9+ 标准库 + SQLite + 原生静态看板，零 `pip install`，1~4 秒跑完；
- **敢用真金白银验证**：每天下午 `14:15` 在独立分仓里真盘跑 100~300 元，**代码全开源、实盘全公开**，赚了亏了都在 [在线实盘看板](https://cp3hxc.github.io/daily-100-fund/) 上接受全网围观（本地每次实盘下单/次日对账后自动脱敏同步到 GitHub Pages）。

> **先说边界**：这是一个**默认纯只读/演练**的个人定投工具与开源实验记录，**不承诺收益、不构成投资建议**，未手动开启开关绝不会动你一分钱。

---

## 看板长什么样？（真实渲染截图）

看板自带 **8 张独立卡片**，严格把**“实盘真实收益”**和**“近 3 年历史回测”**物理隔离，绝不拿回测曲线冒充实盘。还支持一键切换桌面宽屏（1160px）、公众号单卡（680px）、小红书竖卡（460px）以及纯净无工具栏单卡截图模式（`?shot=card-radar&w=680`）。

<p align="center">
  <a href="https://cp3hxc.github.io/daily-100-fund/" target="_blank">
    <img src="docs/assets/dashboard-overview.png" alt="daily-100-fund 宽屏实盘看板总览" width="100%" />
  </a>
  <br />
  <em>▲ 桌面宽屏总览（点击图片直达实时在线实盘看板）</em>
</p>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/card-radar.png" alt="8 只基金估值水位表" width="100%" />
      <br />
      <sub><b>8 只基金估值水温表</b>：宽基看近 5 年 PE 分位，科创 50 与金债看 60 日均线偏离，一眼扫出今天谁便宜</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/card-perf.png" alt="近 3 年历史回测 vs 双基准" width="100%" />
      <br />
      <sub><b>近 3 年历史回测 vs 双基准</b>：同口径对比 8 只等权定投与同期沪深 300，独立标注「历史回测 · 非实盘」</sub>
    </td>
  </tr>
</table>

<details>
<summary>点击展开：每日操作战报单卡（适合发复盘 / 记账留档）</summary>
<p align="center">
  <img src="docs/assets/card-poster.png" alt="每日操作战报单卡" width="520" />
</p>
</details>

---

## 规则就 3 条大白话

底层资产是 **8 条赛道 × 8 家不同公募 A 类基金**（全部 100 元起购、无 QDII、统一 T+1 确认，所有参数都在 [`config/pool.json`](config/pool.json) 和 [`config/strategy.json`](config/strategy.json) 里，改 JSON 就能换成你自己的基金池）：

- **宽基进攻池（6 只）**：沪深 300、中证 500、中证 1000、创业板指、科创 50、中证红利
- **防守底仓池（2 只）**：黄金、7-10 年国开债

每个交易日 `14:15`，每只固定买 **100 元**，当天最多买 **0~3 只（0~300 元）**：

1. **便宜才买宽基（最多 2 只）**：挑近 5 年 PE 分位 `< 50%`（科创 50 因调样 PE 跳变改用 60 日均线偏离 `<= -3%`）且没有短期追高的里最便宜的 1 只；如果第 2 名也跌进深度低估区（`PE 分位 < 35%`），顺手再加买第 2 只（单只占总仓位 `>= 25%` 暂停加仓）。
2. **留 3 成黄金和国债打底（最多 1 只）**：黄金 + 国债合计不到总仓位 `30%`（或今天宽基全都不够便宜）且近期没追高时，补 1 只更便宜的黄金或国债。**如果股、债、金全都在高位，今天 0 元管住手。**
3. **涨贵了换便宜的（止盈 = 高切低）**：某只宽基涨到 `PE 分位 >= 75%`（或单只占比超 `25%`）且距上次调仓满 15 个交易日时，卖出 `20%` 落袋，到账后换进当下最便宜的标的。

---

## 每天怎么跑？（完整自动化闭环）

```mermaid
flowchart LR
    A["13:55 盘前自检<br/>precheck"] --> B["14:15 增量拉数<br/>SQLite 按 last_date+1 补齐"]
    B --> C["规则引擎算水位<br/>生成 0~3 只决策"]
    C --> D{"live_enabled?"}
    D -- "false (默认)" --> E["演练模式 dry-run<br/>写模拟日志与看板"]
    D -- "true (显式解锁)" --> F["实盘独立分仓下单<br/>同日防重 + 异常严禁重试"]
    F --> G["本地刷新 dashboard.json<br/>推送微信通知"]
    G --> H["脱敏同步 GitHub Pages<br/>公开看板自动更新"]
    H --> I["次日 09:00 T+1 对账<br/>更新真实份额与收益曲线"]
```

---

## 10 秒上手：一句话让 Agent 部署，或手动零依赖运行

不需要 `pip install`，也不需要一上来就注册 API Key 或绑定券商账号。

### 🤖 最推荐：一句话让 AI Agent 自动帮你部署（WorkBuddy / 豆包工作 / Claude Code / Cursor 通用）

如果你在用 **WorkBuddy、豆包桌面端、Claude Code、Cursor、Antigravity、OpenClaw** 等带本地执行能力的 Agent，不用自己敲命令，直接复制下面这段话发给它即可：

```text
请帮我把 https://github.com/cp3hxc/daily-100-fund 部署到本地并跑通演练模式：
1. 如果本机没装 git，可以直接下载 GitHub 仓库 ZIP 解压；
2. 先运行 workflows/cli.py doctor 检查 Python(>=3.9，Windows 兼容 py -3 / python) 环境；
3. 严禁开启实盘下单（保持默认 live_enabled: false），依次运行 init 和 run --dry-run；
4. 启动本地 8 卡看板（serve --port 8230），把浏览器访问地址和今日模拟决策摘要发给我。
```

> 仓库内置了保姆级 [`SKILL.md`](SKILL.md) 安装引导协议，支持 `SKILL.md` 的 Agent 会自动完成环境探测、首跑验证，并按需引导你配置 Windows/macOS 定时任务。

---

### 手动运行：3 档渐进体验

### L0：离线预览看板（3 秒）

```bash
git clone https://github.com/cp3hxc/daily-100-fund.git
cd daily-100-fund
python3 workflows/cli.py doctor       # 一键自检 Python / 系统 / 定时任务模板
python3 workflows/cli.py serve --demo
```

### L1：零 API Key 跑真实最新净值 + 3 年回测 + 今日模拟决策（5 秒）

内置**免 Key 公开净值源**（自动拉取 8 只基金近 3~5 年真实净值并按 60 日均线偏离评估），不装任何依赖、不注册任何账号，直接跑完整链路：

```bash
python3 workflows/cli.py init          # 拉取 8 只基金真实历史净值 + 跑近 3 年回测
python3 workflows/cli.py run --dry-run # 生成今天的真实买/不买决策（纯演练不下单）
python3 workflows/cli.py serve         # 打开 http://127.0.0.1:8230 看 8 卡看板
```

> **进阶数据源（可选）**：配置 [同花顺金融数据 Fuyao API](https://fuyao.aicubes.cn/docs/quickstart/)（设置环境变量 `FUYAO_API_KEY` 或 `HITHINK_FINANCE_API_KEY`）后，系统会自动无缝升级为 **近 5 年 PE 估值分位 + 14:15 盘中指数快照 + 官方 A 股交易日历**。

### L2：显式解锁真实实盘（0 折申购费 + 独立分仓，可选）

如果你希望像我一样每天 14:15 在独立分仓里真金白银自动跑起来：
1. 复制私有配置模板：`cp config/local.example.json config/local.json`；
2. 安装并授权 [Hithink-Tech-Org/ThsFund-Skill](https://github.com/Hithink-Tech-Org/ThsFund-Skill)（`aijijin --version >= 0.3.0`，支持同花顺场外大部分基金 0 折申购费与 `<7 天 1.5%` 赎回费预警）；
3. 在同花顺 App 建好独立分仓（例如「两点半百元实盘」），确认快捷交易规则后，将 `config/local.json` 的 `"live_enabled"` 改为 `true`，日常一键执行：
   ```bash
   python3 workflows/cli.py daily
   ```

> **内置交易安全护栏**：
> - **同日双重幂等防重**：当日已有有效实盘委托时拒绝重复下单；演练模式绝不覆盖当日已有的实盘记录；
> - **异常严禁自动重试**：提交失败、超时或结果不明时立即中止，必须先通过 `aijijin trade detail` 核对真实订单状态；
> - **严格脱敏**：`config/local.json` 与 `data/` 默认 `.gitignore` 隔离，公开看板同步脚本 [`scripts/sync_live_dashboard.py`](scripts/sync_live_dashboard.py) 内置字段白名单与正则扫描，防止泄露分仓 ID、订单号或本机路径。

---

## 作为 AI Agent Skill 使用（兼容本地与云端 Agent）

仓库根目录内置标准 [`SKILL.md`](SKILL.md)（含首次部署交互式引导 SOP），按你使用的 Agent 形态对号入座：

1. **本地 / 桌面型 Agent（WorkBuddy / Claude Code / Cursor / Antigravity / Codex / OpenClaw）**：
   - 直接把本仓库链接或本地目录导入为 Skill（或在对话中贴入上方「一句话部署」指令）；
   - 安装后直接用自然语言驱动：
     - “帮我检查一下当前环境并跑通演练” → `workflows/cli.py doctor` + `init` + `run --dry-run`
     - “今天 8 只基金哪个最便宜？跑一下演练看看” → `workflows/cli.py run --dry-run`
     - “帮我按当前系统配好每天 14:15 的定时任务” → 自动匹配 `ops/windows_task_scheduler.ps1` / `ops/install_macos_launchd.sh` / `ops/crontab.example`
     - “执行今天 14:15 的实盘并刷新看板” → `workflows/cli.py daily`
2. **纯云端 / 网页型 Agent（豆包网页版 / 豆包工作流 / 扣子 Coze 等无本地终端场景）**：
   - 无需本地部署 Python，直接把每日自动同步的公开脱敏数据接口喂给云端 Agent 即可搭建“每日估值水温播报与复盘助手”：
   - 公开 JSON：`https://cp3hxc.github.io/daily-100-fund/data/dashboard.json`

---

## 工程目录与扩展性

核心模块完全解耦，零外部 Python 依赖：

```text
daily-100-fund/
├── SKILL.md                        # 跨 Harness AI Agent 入口规范
├── config/
│   ├── pool.json                   # 8 赛道 × 3 基金池（1 主选 + 2 备选，全配置化）
│   ├── strategy.json               # 估值阈值、仓位上限、高切低参数
│   └── local.example.json          # 私有配置模板（默认 live_enabled: false）
├── core/
│   ├── store.py                    # SQLite 增量存储（净值 / 指标 / 订单 / 回测缓存）
│   ├── data_provider.py            # 行情数据客户端（默认 Fuyao，按 last_date+1 增量拉数）
│   ├── strategy.py                 # 纯函数策略引擎（可离线单元测试）
│   ├── benchmark.py                # 3 年基线回测缓存 + 增量双基准维护
│   ├── broker_ths.py               # 交易适配器（默认同花顺 aijijin CLI，带安全护栏）
│   ├── notifier.py                 # 微信推送（测试号 / Server酱 / PushPlus / 企微）
│   └── dashboard_builder.py        # 脱敏构建 dashboard.json 与每日简报
├── workflows/                      # init / precheck / daily / run / reconcile / render / serve
├── dashboard/                      # 零构建编辑风 8 卡 Web 看板（HTML + CSS + JS）
├── docs/                           # GitHub Pages 实时公开看板 + README 截图资源
├── demo/                           # 内置脱敏 Demo 数据（供 --demo 零配置预览）
├── scripts/sync_live_dashboard.py  # 零侵入脱敏同步脚本（本地实盘 -> GitHub Pages）
├── ops/                            # macOS launchd / Linux cron / Windows 定时任务模板
└── tests/                          # 单元测试（GitHub Actions 持续验证）
```

> **想换自己的数据源或券商？** 只需替换或扩展 `core/data_provider.py`（提供基金净值与估值指标）与 `core/broker_ths.py`（实现持仓查询与申赎接口），策略引擎、增量回测和 8 卡看板均可无缝复用，欢迎提 PR 贡献 AkShare / 天天基金 / 模拟盘适配器！

---

## 免责声明

- 本项目为开源技术工具与个人小额定投实验记录，**不构成任何投资建议、收益承诺或基金推荐**。
- 历史回测数据仅用于验证规则在过去周期中的表现，不代表未来收益；市场有风险，投资需谨慎。
- 本项目与同花顺及任何基金公司无官方隶属关系。

如果这个“每天 100 块、代码和实盘全公开”的小实验对你有启发，欢迎点个 **Star** 围观后续实盘走势！
