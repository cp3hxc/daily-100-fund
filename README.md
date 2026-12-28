<div align="center">

# daily-100-fund

### 每天花 100 块，让 AI 按极简死规矩帮你买基金

**「看到提醒我今天攒100」实盘同款开源 · 零第三方依赖 · 真金白银账本公开**

**简体中文** · [English](README_EN.md)

[![Live Dashboard](https://img.shields.io/badge/🔴_LIVE_实盘看板-点击围观实时持仓与决策-DB2142?style=for-the-badge)](https://cp3hxc.github.io/daily-100-fund/)
[![Unit Tests](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/ci.yml)
[![HOL Plugin Scanner](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml/badge.svg)](https://github.com/cp3hxc/daily-100-fund/actions/workflows/hol-plugin-scanner.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B_零依赖-1F3A5F?style=flat-square)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

[📋 开始前先看要准备啥](#开始前先看清你需要准备什么) · [🚀 3 分钟一键跑通](#3-分钟一键跑通电脑小白版) · [📱 只有手机怎么玩](#只有手机不想装任何软件) · [📏 极简 V3.0 规则](#规则极简化单只固定-100-元单日封顶-300-元策略-v30) · [⚙️ 开启全自动定时实盘](docs/AUTO_TRADING_GUIDE.md)

</div>

---

> [!IMPORTANT]
> ### 🔴 实时公开实盘看板（真金白银，全网围观）
>
> **👉 [点这里直接看每天的公开账本与估值水温：cp3hxc.github.io/daily-100-fund](https://cp3hxc.github.io/daily-100-fund/)**
>
> | 实盘预算 | 策略版本 | 看板同步方式 | 实盘与回测严格分开 |
> | :--- | :--- | :--- | :--- |
> | 单只固定 **100 元/天**<br/>最多 3 只，单日封顶 **300 元** | **极简 V3.0**<br/>（7 大资产专属低估线 + 到上限只停买不强卖 + 仅 2 条卖出规则 + 美股只买纯核心） | 本机实盘跑完后**自动脱敏同步**到 GitHub Pages<br/>*(周末休市不更新)* | 看板严格区分**真实实盘**和**近 3 年含费回测**，<br/>绝不拿回测曲线充当实盘 |

<p align="center">
  <a href="https://cp3hxc.github.io/daily-100-fund/" target="_blank">
    <img src="docs/assets/dashboard-overview.png" alt="daily-100-fund 实时公开实盘看板" width="100%" />
  </a>
</p>

---

## 开始前先看清：你需要准备什么？

别一上来就被代码吓跑。这套工具是我自己每天实盘在用的，顺手开源出来，**不管你只有手机、有电脑想先试试模拟、还是想跟我一样连真钱实盘，都可以对号入座**：

| 你属于哪种情况 | 需要准备什么 | 花费 / 门槛 | 能做到什么 |
| :--- | :--- | :--- | :--- |
| **1. 只有手机，不想装任何软件** | 手机浏览器 + 豆包 / DeepSeek / 元宝任意一个 App | **0 元 · 0 安装** | 直接打开[公开估值看板](https://cp3hxc.github.io/daily-100-fund/)看今天贵不贵，再复制一段[手机体检提示词](docs/MOBILE_PROMPT.md)帮你买前防手痒 |
| **2. 有电脑，先免费跑模拟演练（推荐先走这步）** | Mac / Windows 电脑 + Python 3.9+ + 任意桌面 AI（**WorkBuddy / 千问办公 / 豆包桌面端 / Antigravity / Claude Code / Cursor**，或直接敲 4 行命令） | **0 账号 · 0 费用 · 约 3 分钟** | 自动拉近 3~5 年免费公开净值与红利股债利差，每天算模拟买哪只、买多少，并在浏览器打开和我同款的本地看板 |
| **3. 想跟我一样连真钱实盘（完全体）** | 在上面第 2 步基础上，自己再备齐 3 样：<br>① **同花顺爱基金账户**（强烈建议单独开一个分仓，不和原有持仓混在一起）<br>② **同花顺官方基金交易 Skill**：[`Hithink-Tech-Org/ThsFund-Skill`](https://github.com/Hithink-Tech-Org/ThsFund-Skill)（`aijijin >= 0.3.0`）<br>③ **估值数据源**（默认免费公开净值就能跑；想看近 5 年 PE 分位和盘中涨跌，再按需配一个同花顺 `FUYAO_API_KEY`） | 需自有基金账户 + 官方工具授权 | 每天收盘前自动拉数算方案：默认**先发方案等你点确认再买**，熟手也可按[全自动定时指南](docs/AUTO_TRADING_GUIDE.md)配置无人值守定时下单 |

> **丑话说在前头**：这不是预测明天涨停的算命软件。它只干一件事——**靠极简死规矩替你管住手**，极度便宜才买 100 块，涨疯了不追高，到上限只停买绝不在低位强卖，满 7 天才考虑落袋，绝不乱花钱。

---

## 3 分钟一键跑通（电脑小白版）

### 方式 A：复制一句话，让桌面 AI 帮你全自动装好（推荐）

支持 **WorkBuddy、千问办公（QwenWork）、豆包桌面端、Antigravity、Claude Code、Cursor** 等任意能操作本地终端的 AI 助手。

直接把下面这段话完整复制发给你的桌面 AI：

```text
请帮我把开源项目 https://github.com/cp3hxc/daily-100-fund 装到我电脑上，按项目里的 SKILL.md 分两步走：

第一步（先 3 分钟免费跑通模拟，绝不动真钱）：
1. 如果我电脑没装 git，直接下载 GitHub 仓库的 main.zip 解压到一个干净文件夹；
2. 检查我电脑的 Python（>=3.9，Windows 自动兼容 py -3 / python），并运行 workflows/cli.py doctor；
3. 严禁开启实盘下单（保持默认 live_enabled: false），依次运行 init 和 daily --dry-run；
4. 启动本地看板（serve --port 8230，端口被占会自动顺延），把实际浏览器地址和今天的模拟决策用大白话发给我看。

第二步（等我看到模拟看板跑通后）：
把进阶可选菜单列给我，问我想不想继续配下面任意一项：
① 升级 PE 估值数据源（FUYAO_API_KEY）
② 接入同花顺爱基金账户与官方 ThsFund-Skill（聊天确认下单）
③ 开启每天收盘前全自动定时运行 + 微信/飞书推送
④ 改成我自己的基金池和每天预算。
```

> 仓库内置了完整的 [`SKILL.md`](SKILL.md)，桌面 AI 读完会自动按步骤处理，全程不需要你背命令。

### 方式 B：自己敲 4 行命令（纯 Python 标准库，不用 `pip install`）

```bash
git clone https://github.com/cp3hxc/daily-100-fund.git && cd daily-100-fund
python3 workflows/cli.py init          # 免费拉取近 3~5 年真实净值 + 跑历史回测
python3 workflows/cli.py run --dry-run # 生成今天的模拟买/不买方案（纯演练，不下单）
python3 workflows/cli.py serve         # 打开 http://127.0.0.1:8230 看本地看板
```

Windows 用户把 `python3` 换成 `py -3` 即可。如果只想先离线看一眼界面效果，直接跑 `python3 workflows/cli.py serve --demo`（3 秒启动内置演示看板）。

---

## 只有手机，不想装任何软件？

完全不用折腾电脑，三个零安装小工具直接用：

1. **直接看公开估值水温**：手机浏览器打开 [cp3hxc.github.io/daily-100-fund](https://cp3hxc.github.io/daily-100-fund/)，一眼看今天 7 类资产哪些极度低估、哪些偏贵。
2. **用手机 AI 帮你防冲动**：打开 [`docs/MOBILE_PROMPT.md`](docs/MOBILE_PROMPT.md)，把里面的大白话提示词复制到**豆包 / DeepSeek / 元宝**，把今天想买的基金或者看板截图发给它，它会照着同款极简 V3.0 规则帮你算今天该不该买、该买多少。
3. **不想开电脑也想每天收手机提醒（可选）**：点本仓库右上角 **`Use this template`**（或 **Fork**），在仓库 `Settings → Secrets and variables → Actions` 里添加 Variable `ENABLE_DAILY_BRIEF=true`，再配上推送 Secret（`NOTIFIER_PROVIDER` 支持 `serverchan` / `pushplus` / `wecom` / `feishu`，加 `NOTIFIER_TOKEN`），每个交易日收盘前就会自动把只读模拟日报发到你手机上。

---

## 规则极简化：单只固定 100 元，单日封顶 300 元（策略 V3.0）

V3.0 把以前复杂的倍投档位、步长冷却、风格桶和超重强卖全部砍掉，只盯 **7 类低费率场外基金**（6 只核心资产 + 1 只超短债零钱罐，所有标的都可以在 [`config/pool.json`](config/pool.json) 里换成你自己的）：

| 资产赛道 | 极度低估买入条件（满足才买 100 元） | 过热止盈红线（卖 20%） | 仓位上限（仅停买，绝不强卖） |
| :--- | :--- | :--- | :--- |
| **沪深 300** | 近 5 年 PE 分位 `< 35%` 且 60 日偏离 `≤ +2%` *(免 Key 回退偏离 `≤ -3%`)* | `PE 分位 ≥ 80%` 且偏离 `≥ +2%`，或偏离 `≥ +10%` | 起步 `700 元` / 成熟 `28%` |
| **中证红利** | 股息率 − 10 年国债 `≥ 2.0%` 且 60 日偏离 `≤ -1.5%` | 60 日偏离 `≥ +6%` | 起步 `700 元` / 成熟 `28%` |
| **美股宽基** | 60 日偏离 `≤ -1.0%`（**只买纯核心宽基，绝不动用高费等权**） | 60 日偏离 `≥ +8%` | 起步 `700 元` / 成熟 `28%` |
| **创业板指** | 近 5 年 PE 分位 `< 30%` 且 60 日偏离 `≤ -3%` *(免 Key 回退偏离 `≤ -5%`)* | `PE 分位 ≥ 75%` 且偏离 `≥ +2%`，或偏离 `≥ +10%` | 起步 `500 元` / 成熟 `20%` |
| **黄金** | 回踩 60 日均线（偏离 `≤ 0%`） | 60 日偏离 `≥ +8%` | 起步 `400 元` / 成熟 `15%` |
| **利率债** | 低估日预算有余且债仓 `< 18%`、偏离 `≤ +1.5%` 时顺带配 100 元 | 仅作压舱石与止盈避风港 | 起步 `800 元` / 成熟 `40%` |
| **超短债零钱罐** | 当天全池无极度低估标的时，自动存 100 元（0 申购费，满 7 天 0 赎回费） | 低估日余额 `≥ 400 元` 时免手续费抽 30% 弹药抄底 | 成熟 `30%` |

### 4 条一眼看懂的极简死规矩

1. **单只固定 100 元、单日最多 3 只封顶 300 元**：彻底取消 1.5x/2x 倍投，也没有交易日步长冷却，今天够便宜且没到上限就稳稳买 100 元，把节奏留给仓位上限去控。
2. **盘中急涨超过 `+2%` 直接跳过不追高**：防止收盘前追在日内尖顶上。
3. **到仓位上限只停买、绝不强卖**：总仓位 `< 3,000 元` 用起步金额上限，满 `3,000 元` 自动切换成熟期占比上限；哪怕某只因为历史持仓超过上限，也只暂停新买，绝不在低位强卖割肉。
4. **全场只有 2 条卖出规则，且严格满 7 个自然日才卖**：
   - ① **真涨过热止盈**：单只持仓 `≥ 1,000 元` 且冲上上表过热红线，按「先买的先卖」避开 1.5% 短线惩罚费，分批止盈 `20%`（冷却 20 个交易日），到账现金自动转买便宜核心或利率债避风港；
   - ② **超短债自动抽弹药**：大跌低估日且超短债满 7 天可用 `≥ 400 元`（冷却 10 个交易日），0 手续费赎回 `30%`（`200~500 元`）次日抄底。

<details>
<summary>展开查看近 3 年含费历史回测表现（2023-12-25 ~ 2026-12-24）</summary>

- **完整参数**：全部集中在 [`config/strategy.json`](config/strategy.json)，近 5 年 PE 分位单日跳变 `> 15%` 自动标黄、`> 30%` 双向熔断；历史移出新买池的存量老仓自动归入 `legacy_tracks`（不再新买、不在低位强卖，仅在真正过热时分批止盈）。
- **近 3 年含申购+赎回费历史回测（730 个交易日，已扣除真实申购费与分档赎回费）**：累计投入 `100,000 元`，期末市值 **`114,586.63 元`**，总收益 **`+14.59%`**（同期沪深 300 定投 `+3.28%`，7 只等权定投 `+6.56%`），年化 XIRR **`+9.48%`**，最大回撤仅 **`-11.10%`**（沪深 300 为 `-22.41%`，等权为 `-19.95%`），Calmar `0.85`，3 年总申赎费仅 **`156.73 元`**。（历史回测仅用于验证规则，绝不代表未来收益。）

</details>

---

## 想跟我一样连真钱？两种下单方式你来选

1. **聊天确认模式（默认推荐）**：在桌面 AI 里让它先跑今天方案，AI 会把今天买哪只、买多少、为什么全列出来，**等你亲口回复「确认下单」才会调用官方工具提交**，绝不背着你扣钱。
2. **全自动定时模式（老手省心）**：如果你希望每天收盘前电脑自动跑完、自动下单并推送结果到微信/飞书，看这份保姆级实操文档：**👉 [`docs/AUTO_TRADING_GUIDE.md`](docs/AUTO_TRADING_GUIDE.md)**（里面从爱基金分仓、官方 `ThsFund-Skill` 安装授权、到 macOS / Windows / Linux 定时脚本和常见报错排查全都一步步写清了）。

### 硬性安全底线

- **默认锁死只读**：没手动改 `config/local.json` 的 `live_enabled: true`，绝不会碰任何交易接口。
- **防重单 + 严禁报错后自动重试**：同一天已有实盘单拒绝重复提交；如果下单超时或网络断了，立刻锁死当日流程并推送告警，必须先人工查单核对，绝不盲目重试导致重复扣款。
- **隐私不进仓库**：`config/local.json`、`data/`、`logs/` 默认在 `.gitignore` 里；同步公开看板的 [`scripts/sync_live_dashboard.py`](scripts/sync_live_dashboard.py) 和代码同步脚本 [`scripts/sync_from_live.py`](scripts/sync_from_live.py) 都带白名单和敏感信息扫描。

---

## 给懂代码想 Fork 魔改的朋友

<details>
<summary>展开查看目录结构、数据源/券商扩展口、同步校验命令</summary>

```text
daily-100-fund/
├── SKILL.md                         # 跨平台桌面 AI 引导规范（WorkBuddy/千问办公/豆包/Claude Code/Cursor/Antigravity）
├── config/                          # pool.json（7类极简资产+美股纯核心池+存量老仓）/ strategy.json（V3.0参数）/ local.example.json
├── core/                            # SQLite存储、数据拉取(Fuyao+东财+蛋卷免费源)、V3.0策略、美股限额探测、回测、交易封装、看板构建
├── workflows/                       # doctor / init / precheck / run / daily / reconcile / render / serve / cloud_brief
├── dashboard/                       # 零构建本地静态看板（HTML + CSS + JS）
├── docs/                            # GitHub Pages 在线看板 + 手机提示词(MOBILE_PROMPT.md) + 全自动指南(AUTO_TRADING_GUIDE.md)
├── scripts/                         # sync_live_dashboard.py（脱敏同步看板）/ sync_from_live.py（核心代码同步与隐私扫描）
├── ops/                             # macOS launchd / Windows 任务计划 / Linux cron 定时模板
└── tests/                           # 全套单元测试（Python 3.9 ~ 3.13 零第三方依赖）
```

- **换你自己的基金池/预算**：直接改 `config/pool.json` 和 `config/strategy.json`，跑 `python3 workflows/cli.py init --force-backtest` 立刻出新回测。
- **接别的数据源或券商**：扩展 `core/data_provider.py` 和 `core/broker_ths.py`，策略、回测、看板全部直接复用。
- **部署你自己的公开实盘看板**：Fork 后启用 GitHub Pages（源选 `main` 分支 `/docs`），实盘跑完运行 `scripts/sync_live_dashboard.py` 即可自动脱敏发布；公开脱敏 JSON 地址为 `https://<你的用户名>.github.io/daily-100-fund/data/dashboard.json`。
- **本地全量自检**：
  ```bash
  python3 -m unittest discover -s tests -v
  python3 scripts/sync_from_live.py --check
  ```

</details>

---

## 常见问题

- **不买 API Key、不绑实盘账号也能用吗？**
  完全可以。自带免费公开净值源与蛋卷/东财免费股债利差接口，零配置就能拉历史净值、看估值水位表和每天的模拟买/不买方案。
- **为什么刚开实盘时，实盘收益曲线显示 `--`？**
  场外基金是 T+1 确认份额（今天买、明天确认）。等第一笔份额确认并跑完次日 `reconcile` 对账后，实盘曲线就会自动画出来，绝不用回测数据冒充。
- **为什么美股宽基有时买不到 100 元，甚至跳过？**
  QDII 美股基金经常单日限购 10 元或 50 元。V3.0 只买低费率的纯核心宽基，绝不为了凑够 100 元去买高费率等权基金；如果当天纯核心可用额度只有 40 元，就实事求是买 40 元即止；不足 10 元则当天暂缓。
- **这项目适合谁？不适合谁？**
  适合想用极简死规矩管住手、每天小额攒基金、把每笔账记清楚的人；**不适合**想靠 AI 预测明天暴涨暴跌或追求稳赚不赔的人。

---

## 免责声明

本项目为个人开源技术工具与小额定投实验记录，**不构成任何投资建议、收益承诺或基金推荐**；历史回测不代表未来表现；与同花顺及任何基金公司无官方隶属关系。基金有风险，投资需谨慎。
