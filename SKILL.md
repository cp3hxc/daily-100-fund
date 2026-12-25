---
name: daily-100-fund
description: Zero-dependency Python mutual fund DCA simulation, valuation radar, US QDII basket quota splitting, and local dashboard skill (default read-only dry-run; supports staged upgrade to Fuyao PE valuation and official ThsFund-Skill live trading).
license: MIT
---

# daily-100-fund（看到提醒我今天攒100 同款开源助手）

纯 Python 3.9+ 标准库、零第三方依赖的场外基金小额定投与本地可视化看板工具。兼容 **WorkBuddy、千问办公（QwenWork）、豆包桌面端、Antigravity、Claude Code、Cursor、Codex、OpenClaw** 等任意支持 `SKILL.md` 的桌面 AI 助手。

## 开始前先看清：两档能力与前置条件

在帮用户操作前，先用大白话确认用户处于哪一步，绝不把小白吓跑：

- **默认档：零账号免费模拟演练（不需要任何账号、API Key 或收费接口）**
  - 只需要电脑里有 Python 3.9+（无需 `pip install` 任何第三方包）。
  - 用免费公开净值源拉近 3~5 年真实数据、跑回测、生成今天的模拟买卖方案，并打开本地浏览器看板。
- **进阶档：跟博主一样的真钱实盘完全体（需要用户自备条件并明确同意）**
  1. **同花顺爱基金账户**（强烈建议单独新建一个分仓，不和原有持仓混账）；
  2. **同花顺官方基金交易 Skill**：`Hithink-Tech-Org/ThsFund-Skill`（`aijijin >= 0.3.0`，需用户自行授权登录）；
  3. **可选估值数据源**：同花顺 `FUYAO_API_KEY`（不配也能用免费公开净值 + 60 日均线；配了则自动升级为近 5 年 PE 分位 + 盘中急涨防追高）。

## 策略核心（V2.2 大白话版）

盯 **9 类低费率场外基金**（5 只 A 股宽基 + 1 组**美股宽基限购自动拼盘** + 黄金 + 利率债 + 超短债存钱罐），基础 `100 元/份`，单日总花费封顶 `300 元`：

1. **便宜就买重一点（100 / 150 / 200 元）**：按估值深度动态加码（免费模式自动按 60 日均线、即比近 3 个月平均价便宜/贵多少来算，并对无 PE 标的按 60 日波动率公平排序；美股占比 `< 15%` 且处于低估买区时优先留 1 份位子），单日最多挑 2 只权益基金，总花费绝不超过 300 元。
2. **防手痒 4 条死规矩**：
   - 盘中急拉 `> +2%` 直接跳过不追高（含中证红利与黄金盘中代理），急跌 `<= -1.5%` 优先考虑；
   - 起步期总仓位 `< 4800 元` 时，单只股票基金买到 `1200 元` 暂停、创业板+科创50 成长组合计买到 `1600 元` 暂停（满 `4800 元` 后无缝切换为单只 `25%`、双成长合计 `35%` 上限）；
   - 同一只权益基金连买加倍满 3 天或近 3 日跌幅不足 2% 时，自动降回 `100 元` 减速；
   - 所有卖出强制按「先买的先卖」满 **7 个自然日** 才卖，避开 1.5% 短线惩罚费；预估赎回费率 `> 0.1%` 时自动抬高止盈线；**绝不在低估地板价因超重强卖**。
3. **金债各 15% 均衡打底 + 全贵存钱罐 + 低估抽弹药**：防守总仓位不到 30% 时，按距「黄金 15% / 利率债 15%」子目标缺口更大者补 100 元（黄金 20% 停买）；股票全贵买不下手时，自动存 100 元进超短债存钱罐（上限 30%，C 类满 7 天 0 赎回费）；大跌时且存钱罐有 `>= 200 元` 满 7 个自然日份额，自动抽 25% 加码抄底；涨贵或脱离低估区后超仓（权益 `>= 35%` / 黄金 `>= 28%`）满 15 个交易日冷却期卖 20% 高切低。

---

## 第一阶段：3 分钟一键跑通模拟（Agent 必须优先执行）

当用户要求“帮我装 daily-100-fund / 跑通 AI 买基工具”时，**必须先按下面 4 步跑通免费模拟版，全程不问复杂配置、不碰真钱**：

1. **获取代码（兼容没装 `git` 的 Windows/macOS）**：
   - 先确认一个干净的目标目录（不要覆盖用户现有项目）；
   - 有 `git` 时运行 `git clone https://github.com/cp3hxc/daily-100-fund.git`；
   - 没装 `git` 时，直接下载 `https://github.com/cp3hxc/daily-100-fund/archive/refs/heads/main.zip` 并解压。
2. **检查 Python 环境并运行 `doctor`**：
   - macOS / Linux 用 `python3`（若用户电脑有自带的高版本 Python 也可使用），Windows 优先试 `py -3` 再试 `python`，确认版本 `>= 3.9`；
   - 进入项目根目录运行 `<py> workflows/cli.py doctor`；
   - **安全铁律**：保持默认 `live_enabled: false`（纯只读模拟），**没有用户明确同意前，绝对不修改 `live_enabled`、绝对不触发任何交易命令**。
3. **跑通免费数据与模拟决策（约 10~30 秒）**：
   - 运行 `<py> workflows/cli.py init`（拉免费公开净值并算 3 年历史回测）；
   - 运行 `<py> workflows/cli.py daily --dry-run`（输出精简清爽的摘要 JSON，周末或休市也会自动按最近一个交易日净值演练，不需要额外加 `--force`；如需完整明细可再运行 `run --dry-run`）。
4. **启动本地看板并说人话汇报**：
   - 后台启动 `<py> workflows/cli.py serve --port 8230`（如果 8230 被占用，程序会自动顺延到下一个空闲端口并打印实际地址）；
   - 用通俗大白话告诉用户：① 浏览器打开实际地址（如 `http://127.0.0.1:8230`）就能看本地看板；② 今天模拟建议买哪只/买多少/为什么（周末休市时顺手说明是按最近交易日净值演练的）；③ 当前是纯模拟演练，没动一分钱。

---

## 第二阶段：跑通后自动展示「进阶升级菜单」

等第一阶段跑通并汇报完模拟结果后，**主动读取 `doctor` 返回的 `upgrade_menu`，用轻松的大白话把下面 4 个可选项列给用户，让用户按需选择**（不想升级就到此为止，随时也能直接继续玩模拟）：

1. **升级 PE 估值数据源（可选）**：设置环境变量 `FUYAO_API_KEY`，自动从 60 日均线升级为近 5 年 PE 分位 + 盘中涨跌防追高。
2. **接入同花顺爱基金实盘（可选）**：确认用户有爱基金账户和独立分仓 → 引导安装官方 `Hithink-Tech-Org/ThsFund-Skill`（`aijijin >= 0.3.0`）并完成登录授权 → 复制 `config/local.example.json` 为 `config/local.json` 并填好分仓名 → 先运行 `precheck` 检查全绿。
3. **开启每天自动定时运行（可选）**：按用户电脑系统引导阅读 [`docs/AUTO_TRADING_GUIDE.md`](docs/AUTO_TRADING_GUIDE.md) 并配置 `ops/install_macos_launchd.sh`（macOS）、`ops/windows_task_scheduler.ps1`（Windows）或 `ops/crontab.example`（Linux），顺便配上微信/飞书推送提醒。
4. **改成自己的基金池和每天预算（可选）**：引导修改 `config/pool.json`（换基金）和 `config/strategy.json`（改单份金额、封顶预算等）。

---

## 第三阶段：实盘下单双模式铁律（严禁违规）

一旦用户完成了爱基金实盘配置，Agent 必须严格遵守以下两条实盘规则：

### 模式 1：聊天窗对话下单（默认强制模式——先看方案，点头再买）
当用户在对话里让你“帮我跑一下今天的买基实盘”时：
1. **第一步必须先跑只读演练**：执行 `<py> workflows/cli.py run --dry-run`，绝不直接提交真单；
2. **把今天方案用大白话清楚摆在用户面前**：今天要买/卖哪几只基金、各多少钱、理由是什么、有没有触发盘中涨超 2% 跳过或美股拼单；
3. **必须等用户亲口回复「确认下单」**：收到明确确认后，才执行 `<py> workflows/cli.py run`（或 `daily`）提交真实订单，并把回执结果汇报给用户；
4. 如果用户没确认、或提出要微调金额，绝不擅自下单。

### 模式 2：无人值守全自动定时交易（用户主动选择后引导配置）
当用户明确问“怎么像博主一样每天收盘前全自动跑、不用每天点确认？”时：
- 完整引导用户按照 [`docs/AUTO_TRADING_GUIDE.md`](docs/AUTO_TRADING_GUIDE.md) 走完 4 步：① `precheck` 全绿检查 ② 独立分仓隔离 ③ 显式开启 `live_enabled: true` ④ 安装对应操作系统的定时任务模板 + 配置微信/飞书异常告警；
- 同时务必向用户说明两点边界：电脑在触发时间点需处于开机/联网状态；如果某天实盘执行中途报错或超时，程序会自动锁死当日流程防止重复扣款，必须人工先查单再处理，绝不自动重试。

---

## 只有手机 / 网页版 AI（无本地终端）怎么用？

如果当前环境不能执行本地 Python 命令（如豆包网页版、DeepSeek 手机 App、元宝）：
- 直接引导用户打开公开脱敏看板 `https://cp3hxc.github.io/daily-100-fund/` 或读取公开 JSON `https://cp3hxc.github.io/daily-100-fund/data/dashboard.json`；
- 提示用户可直接复制 [`docs/MOBILE_PROMPT.md`](docs/MOBILE_PROMPT.md) 中的体检提示词，在手机聊天窗里完成买前防冲动检查。

---

## 常用命令速查（在项目根目录执行）

- 环境与阶段自检（离线毫秒级）：`python3 workflows/cli.py doctor`
- 离线演示看板（3 秒看效果）：`python3 workflows/cli.py serve --demo`
- 拉取历史净值 + 跑 3 年回测：`python3 workflows/cli.py init`
- 盘前健康自检（交易日、数据源、分仓、美股限额）：`python3 workflows/cli.py precheck`
- 精简模拟决策摘要（推荐 AI 使用，周末自动按最近交易日演练）：`python3 workflows/cli.py daily --dry-run`
- 完整模拟决策明细（默认安全，不下单）：`python3 workflows/cli.py run --dry-run`
- 次日早上 T+1 份额对账：`python3 workflows/cli.py reconcile`
- 离线刷新本地看板 JSON：`python3 workflows/cli.py render`
- 启动本地 Web 看板：`python3 workflows/cli.py serve --port 8230`

## 安全红线（永不妥协）

1. **绝不绕过官方交易工具**：实盘必须通过官方 `aijijin` CLI 完成，禁止私自拼装未公开 HTTP 接口或读取/打印任何私有 Token、Cookie、密码。
2. **报错立刻停手，严禁自动重试**：下单超时、返回异常或状态不明时严禁自动重试，必须先用 `aijijin trade detail --order-id <id>` 核对真实订单状态。
3. **隐私严禁上传**：绝不把 `config/local.json`、`data/`、`logs/`、个人分仓 ID 或本机路径提交到 Git 仓库或粘贴到公开网页。
