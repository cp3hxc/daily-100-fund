# 从「点确认再买」到「每天全自动定时实盘」保姆级指南

> **先说清楚两件事**：
> 1. 如果你只是想体验这套规则怎么运作，完全不需要看这篇文档——直接用默认模拟模式，0 账号 0 费用就能跑。
> 2. 这篇文档只给**已经跑通免费模拟、自己决定用真钱小额实盘**的朋友。实盘涉及真金白银，请一定先用 100 元小额跑熟，确认完全理解后再开定时。

---

## 第一步：先把 4 样东西准备齐

| 序号 | 要准备什么 | 怎么准备（大白话） | 避坑提醒 |
| :--- | :--- | :--- | :--- |
| 1 | **同花顺爱基金账户** | 手机上开好爱基金账户，完成平台要求的风险测评与绑卡 | 强烈建议在爱基金里**单独新建一个独立分仓**（比如起名叫 `AI每天攒100`），不要和你原本的基金持仓混在一起，方便单独记账也防止误卖老持仓 |
| 2 | **同花顺官方基金交易 Skill** | 前往官方仓库 [`Hithink-Tech-Org/ThsFund-Skill`](https://github.com/Hithink-Tech-Org/ThsFund-Skill)，按官方说明安装 `aijijin` 工具并完成登录授权 | 要求版本 `aijijin >= 0.3.0`。安装完成后在终端跑 `aijijin --version` 核对版本号；切勿使用来路不明的第三方修改版 |
| 3 | **估值数据源（可选但建议配）** | 默认免费公开净值也能跑实盘（用 60 日均线判断便宜/贵）；如果你想跟博主一样看近 5 年 PE 分位 + 盘中涨跌防追高，去 [同花顺 Fuyao API](https://fuyao.aicubes.cn/docs/quickstart/) 申请一个 `FUYAO_API_KEY` | 配到系统环境变量 `FUYAO_API_KEY` 或写进本机 `config/local.json`（该文件已加入 `.gitignore`，绝不会上传到 GitHub） |
| 4 | **手机消息推送（开全自动必配）** | 准备一个免费的推送通道：Server酱（`serverchan`）、PushPlus（`pushplus`）、企业微信机器人（`wecom`）或飞书机器人（`feishu`） | 无人值守最怕默默报错你不知道，配上推送后，每天买完什么或者哪里卡住了，手机立刻收到提醒 |

---

## 第二步：配置本机 `config/local.json`（先别急着开实盘开关）

在项目根目录复制一份示例配置：

```bash
cp config/local.example.json config/local.json
```

打开 `config/local.json`，把里面的分仓名字和推送信息填好，**注意 `live_enabled` 先保持 `false`**：

```json
{
  "live_enabled": false,
  "subaccount_name": "填你在爱基金里新建的独立分仓名",
  "dashboard_port": 8230,
  "fuyao_api_key": "可选，留空则自动用免费公开净值",
  "notifier": {
    "provider": "feishu",
    "token": "填你的推送 webhook 或 token"
  }
}
```

然后跑一遍盘前自检：

```bash
python3 workflows/cli.py precheck
```

看到 `issues` 为空、分仓已找到、登录态正常，就说明底座已经全通了。

---

## 第三步：两种真钱下单方式，按你的习惯选

### 方式 1：聊天确认模式（新手强烈建议先用 1~2 周）

每天交易日下午收盘前（比如 14:15 左右），在你的桌面 AI（WorkBuddy / 千问办公 / 豆包桌面端 / Antigravity / Claude Code / Cursor）里说一句：

> 「帮我跑一下 daily-100-fund 今天的模拟方案，先别下单，发我看完确认。」

桌面 AI 会按 `SKILL.md` 的约定：
1. 先运行 `python3 workflows/cli.py run --dry-run`；
2. 用大白话把今天要买哪几只、各多少钱、为什么、有没有因为盘中涨超 2% 跳过列给你；
3. **等你看完没问题、亲口回复「确认下单」后**，再把 `config/local.json` 里的 `live_enabled` 设为 `true`（首次确认一次即可）并执行 `python3 workflows/cli.py run` 提交订单。

### 方式 2：全自动定时交易（彻底省心，电脑开机自动跑）

确认用方式 1 跑过几次小额真单、心里完全有底之后，再开启每天收盘前自动执行：

1. 将 `config/local.json` 中的 `"live_enabled"` 改为 `true`；
2. 按你的电脑系统，执行对应的定时任务模板（先运行 `python3 workflows/cli.py doctor` 会自动告诉你该用哪一个）：

#### macOS（使用系统 `launchd`）
```bash
bash ops/install_macos_launchd.sh
```
脚本会自动安装 3 个交易日定时任务：盘前自检、收盘前下单与更新看板、次日早上 T+1 份额对账。  
*小提醒：Mac 需要在下午收盘前处于开机且未深度休眠状态（或者连着电源）。*

#### Windows（使用系统任务计划程序）
以管理员或当前用户打开 PowerShell，检查并执行：
```powershell
powershell -ExecutionPolicy Bypass -File ops\windows_task_scheduler.ps1
```
*小提醒：请在任务计划程序里勾选“仅当联网时运行”，并确保命令行 `py -3` 和 `aijijin` 都在当前用户的 `PATH` 环境变量中。*

#### Linux / 轻量云服务器（使用 `crontab`）
参考 [`ops/crontab.example`](../ops/crontab.example)，将里面的项目路径和 Python 路径改成你自己的，执行 `crontab -e` 贴进去保存即可。

---

## 第四步：必看的 4 个真实避坑点

1. **爱基金登录态（Token）过期怎么办？**
   - 长期无人值守时，交易授权每隔一段时间可能需要重新扫码/登录。配置好 `precheck` + 手机推送后，如果盘前自检发现登录失效，手机会立刻收到告警，重新执行 `aijijin` 官方登录即可。
2. **下单中途断网或超时，千万不要马上再跑一遍！**
   - 代码内置了 **同日防重单** 和 **部分执行锁死（`live_execution_lock`）**。万一今天计划买 2 只，第 1 只刚买完网络断了，程序会立刻锁死当天流程并发手机告警，**绝不会盲目自动重试导致重复扣款**。你先在爱基金 App 或运行 `aijijin trade detail --order-id <单号>` 核对清楚，确认无误再处理。
3. **为什么美股宽基有时买不到 100 元，甚至拆成几笔小单？**
   - 因为很多美股 QDII 基金单日限购 10 元或 50 元。V3.0 只买低费率纯核心宽基、绝不动用高费率等权基金；程序在下单前会自动探测纯核心可用额度，够 100 元优先单只或核心拼单买 100 元，不够 100 元就按纯核心实际额度买满即止（不足 10 元则当天暂缓）。
4. **隐私安全提醒**
   - `config/local.json` 里放了你的分仓名和推送密钥，**绝对不要截图发群、不要发给公网聊天机器人、不要强行 `git add -f` 推上 GitHub**。
