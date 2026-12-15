(function () {
  const FALLBACK_SHORT = {
    "460300": "华泰柏瑞沪深300",
    "001052": "华夏中证500",
    "011860": "南方中证1000",
    "110026": "易方达创业板",
    "011614": "工银瑞信科创50",
    "012643": "招商中证红利",
    "002610": "博时黄金",
    "003376": "广发国开债",
  };

  const CARD_LABELS = {
    "card-daily-poster": "发车战报",
    "card-returns": "实盘投资收益",
    "card-radar": "估值水温表",
    "card-account": "实盘总账本",
    "card-today": "今日操作拆解",
    "card-perf": "近 3 年历史回测",
    "card-holdings": "当前分仓持仓",
    "card-ledger": "实盘交易记录",
  };

  const PRESET_WIDTHS = {
    wide: 1160,
    wechat: 680,
    xhs: 460,
  };

  const state = {
    preset: "wide",
    focusCard: "all",
    shotMode: false,
    shotWidth: 680,
    data: null,
  };

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function shortName(code, fullName, explicitShort) {
    if (explicitShort) return explicitShort;
    const clean = String(code || "").split(".")[0].trim();
    if (FALLBACK_SHORT[clean]) return FALLBACK_SHORT[clean];
    return String(fullName || clean).replace(/(ETF联接A|联接指数A|指数A|ETF联接|联接A)$/, "");
  }

  function fmtPct(v, digits = 2) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "--";
    const n = Number(v);
    return (n >= 0 ? "+" : "") + n.toFixed(digits) + "%";
  }

  function fmtMoney(v) {
    return Number(v || 0).toLocaleString("zh-CN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }) + " 元";
  }

  function fmtSignedMoney(v) {
    const n = Number(v || 0);
    return (n >= 0 ? "+" : "") + n.toLocaleString("zh-CN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }) + " 元";
  }

  function statusClass(label) {
    if (label === "很便宜" || label === "偏便宜") return "cheap";
    if (label === "偏贵" || label === "偏高") return "high";
    return "fair";
  }

  function buildBoardMap(data) {
    const map = {};
    for (const row of (data.latest_decision || {}).board || []) {
      map[row.code] = row;
    }
    return map;
  }

  function posterPlainTag(item, bInfo) {
    if (item.sell_amount) {
      return { text: "止盈", cls: "is-sell" };
    }
    if (item.asset_class === "gold" || item.asset_class === "bond") {
      return { text: "底仓", cls: "is-def" };
    }
    if (bInfo && bInfo.pe5y !== null && bInfo.pe5y !== undefined) {
      const pe = Number(bInfo.pe5y);
      if (pe < 35) return { text: "低位", cls: "is-cheap" };
      if (pe < 50) return { text: "偏低", cls: "is-cheap" };
    }
    return { text: "低吸", cls: "is-cheap" };
  }

  function radarShortStatus(label) {
    if (label === "很便宜") return { text: "很便宜", cls: "cheap" };
    if (label === "偏便宜") return { text: "偏便宜", cls: "cheap" };
    if (label === "偏贵" || label === "偏高") return { text: "偏贵", cls: "high" };
    return { text: "适中", cls: "fair" };
  }

  function applyLayoutState() {
    const body = document.body;
    body.classList.remove("preset-wide", "preset-wechat", "preset-xhs", "focus-mode", "shot-mode", "compact-card", "narrow-returns");
    body.classList.add("preset-" + state.preset);

    document.querySelectorAll(".preset-group .studio-btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.preset === state.preset);
    });

    const isFocused = state.focusCard && state.focusCard !== "all";
    document.querySelectorAll(".canvas .card").forEach((c) => {
      c.classList.toggle("is-focused", isFocused && c.id === state.focusCard);
    });

    const exitBar = document.getElementById("shotExitBar");
    const selectEl = document.getElementById("focusSelect");
    if (selectEl && selectEl.value !== state.focusCard) {
      selectEl.value = state.focusCard;
    }

    if (state.shotMode && isFocused) {
      body.classList.add("shot-mode");
      body.style.setProperty("--shot-width", state.shotWidth + "px");
      if (state.shotWidth <= 520) body.classList.add("compact-card");
      if (state.shotWidth <= 760) body.classList.add("narrow-returns");
      exitBar.hidden = true;
    } else if (isFocused) {
      body.classList.add("focus-mode");
      const width = PRESET_WIDTHS[state.preset] || 680;
      body.style.setProperty("--shot-width", width + "px");
      if (state.preset === "xhs" || width <= 520) body.classList.add("compact-card");
      if (width <= 760) body.classList.add("narrow-returns");
      exitBar.hidden = false;
      document.getElementById("shotExitLabel").textContent =
        `单卡聚焦：${CARD_LABELS[state.focusCard] || state.focusCard}（${width}px）`;
    } else {
      body.style.removeProperty("--shot-width");
      if (state.preset === "xhs") body.classList.add("compact-card");
      if (state.preset === "wechat" || state.preset === "xhs") body.classList.add("narrow-returns");
      exitBar.hidden = true;
    }
  }

  function openPureShot(cardId) {
    const target = cardId && cardId !== "all" ? cardId : "card-daily-poster";
    const w = state.preset === "xhs" ? 460 : state.preset === "wide" ? 820 : 680;
    const url = `${window.location.pathname}?shot=${encodeURIComponent(target)}&w=${w}`;
    window.location.href = url;
  }

  function renderDailyPoster(data) {
    const box = document.getElementById("dailyPosterContent");
    const dec = data.latest_decision;
    const k = data.kpis || {};
    const pulse = data.market_pulse || {};
    const boardMap = buildBoardMap(data);
    const isLive = data.mode === "live" || Number(k.live_days || 0) > 0;
    const liveDays = Number(k.live_days || 0);

    if (!dec) {
      box.innerHTML = `
        <div class="poster-masthead">
          <div class="poster-col-tag"><span class="poster-dot"></span>每日操作</div>
          <div class="poster-date">--</div>
        </div>
        <h1 class="poster-headline">等待今日 14:15 发车信号</h1>
        <div class="card-watermark">
          <span class="wm-brand">两点半不看盘</span>
          <span>个人小额实盘记录 · 不构成投资建议</span>
        </div>
      `;
      return;
    }

    const totalAmt = Number(dec.total_buy_amount || 0);
    const buyCount = Number(dec.daily_buy_count || 0);
    const sells = dec.sells || [];
    const items = [...(dec.buys || []), ...(dec.rebalance_buys || []), ...sells];

    let headlineHtml = "";
    if (totalAmt <= 0 && sells.length === 0) {
      headlineHtml = `今日 <span class="hl-red">0 元</span> · 管住手观望`;
    } else if (sells.length > 0 && buyCount > 0) {
      headlineHtml = `今日买 <span class="hl-red">${buyCount} 只</span>共 ${totalAmt.toFixed(0)} 元 · 含调仓`;
    } else {
      headlineHtml = `今日买 <span class="hl-red">${buyCount} 只</span> · 共 <span class="hl-red">${totalAmt.toFixed(0)} 元</span>`;
    }

    const statusPill = isLive ? `实盘第 ${Math.max(1, liveDays)} 天` : "演练预览";

    let listHtml = "";
    if (items.length === 0) {
      listHtml = `
        <div class="poster-skip-box">
          今日全池不在便宜区，0 元观望，留住子弹。
        </div>
      `;
    } else {
      listHtml = items
        .map((it) => {
          const isSell = Boolean(it.sell_amount);
          const bInfo = boardMap[it.code] || {};
          const sName = shortName(it.code, it.name, it.short_name);
          const tag = posterPlainTag(it, bInfo);
          const amtTxt = isSell ? `卖 ${Number(it.sell_amount).toFixed(0)} 元` : "+100 元";
          let metricSub = "";
          if (bInfo.asset_class === "equity" && bInfo.pe5y !== null && bInfo.pe5y !== undefined) {
            metricSub = `近 5 年 PE 分位 ${Number(bInfo.pe5y).toFixed(1)}%`;
          } else if (bInfo.bias60_pct !== null && bInfo.bias60_pct !== undefined) {
            const bVal = Number(bInfo.bias60_pct);
            metricSub = `60 日均线偏离 ${bVal >= 0 ? "+" : ""}${bVal.toFixed(1)}%`;
          }
          return `
            <div class="poster-row ${isSell ? "is-sell" : ""}">
              <div class="poster-row-left">
                <div class="poster-row-main">
                  <span class="poster-row-name">${esc(sName)}</span>
                  <span class="poster-plain-tag ${tag.cls}">${esc(tag.text)}</span>
                </div>
                ${metricSub ? `<div class="poster-row-metric num">${esc(metricSub)}</div>` : ""}
              </div>
              <span class="poster-amt num ${isSell ? "is-sell" : ""}">${amtTxt}</span>
            </div>
          `;
        })
        .join("");
    }

    const totalInvested = Number(k.total_invested || 0);
    const profit = Number(k.total_profit || 0);
    const profitCls = profit > 0 ? "up" : profit < 0 ? "down" : "";
    const profitTxt = profit === 0 ? "0.00 元" : fmtSignedMoney(profit);
    const dayStr = `${dec.trade_date || "--"} ${pulse.weekday_cn || ""}`.trim();

    box.innerHTML = `
      <div class="poster-masthead">
        <div class="poster-col-tag"><span class="poster-dot"></span>每日操作</div>
        <div style="display:flex;align-items:center;gap:8px;">
          <span class="poster-date num">${esc(dayStr)}</span>
          <span class="pill ${isLive ? "is-live" : "is-warn"}">${statusPill}</span>
        </div>
      </div>

      <h1 class="poster-headline">${headlineHtml}</h1>

      <div class="poster-list">${listHtml}</div>

      <div class="poster-ledger-strip">
        <div>
          <div class="strip-cell-label">总资产</div>
          <div class="strip-cell-val num">${fmtMoney(k.total_assets || 0)}</div>
        </div>
        <div>
          <div class="strip-cell-label">累计投入</div>
          <div class="strip-cell-val num">${fmtMoney(totalInvested)}</div>
        </div>
        <div>
          <div class="strip-cell-label">累计收益</div>
          <div class="strip-cell-val num ${profitCls}">${profitTxt}</div>
        </div>
      </div>

      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘</span>
        <span>个人实盘记录 · 非投资建议</span>
      </div>
    `;
  }

  function renderAccountCard(data) {
    const box = document.getElementById("accountContent");
    const k = data.kpis || {};
    const alloc = data.allocation || {};
    const liveDays = Number(k.live_days || 0);
    const isLive = data.mode === "live" || liveDays > 0;
    const totalAssets = Number(k.total_assets !== undefined ? k.total_assets : k.total_market_value || 0);
    const inTransit = Number(k.in_transit_amount || 0);
    const totalInvested = Number(k.total_invested || 0);
    const confirmedInv = Number(k.confirmed_invested || 0);
    const profit = Number(k.total_profit || 0);
    const retPct = Number(k.total_return_pct || 0);
    const orderCnt = Number(k.live_order_count || 0);
    const skipCnt = Number(k.skip_days_count || 0);

    const hasAlloc = Number(alloc.equity_amount || 0) + Number(alloc.defensive_amount || 0) > 0;
    const targetDef = Number(alloc.defensive_target_pct || 30);
    const eqPct = hasAlloc ? Number(alloc.equity_pct || 0) : 70;
    const defPct = hasAlloc ? Number(alloc.defensive_pct || 0) : targetDef;

    const profitTxt = profit === 0 && totalInvested === 0 ? "0.00 元" : fmtSignedMoney(profit);
    const retTxt = retPct === 0 && totalInvested === 0 ? "0.00%" : fmtPct(retPct);

    box.innerHTML = `
      <div class="acct-banner">
        <div class="acct-banner-top">
          <span class="acct-banner-title">实盘总账本 · 独立分仓「两点半百元实盘」</span>
          <span class="acct-banner-pill ${isLive ? "is-live" : ""}">${isLive ? `实盘第 ${Math.max(1, liveDays)} 天` : "待开启实盘"}</span>
        </div>
        <div class="acct-hero-row">
          <div>
            <div class="acct-hero-label">当前总资产（含已确认市值 + 在途申购）</div>
            <div class="acct-hero-val num">${fmtMoney(totalAssets)}</div>
            ${inTransit > 0 ? `<div class="acct-hero-transit num">含今日在途申购 ${fmtMoney(inTransit)}（待 T+1 确认）</div>` : ""}
          </div>
          <div class="acct-ret-box">
            <div class="acct-hero-label">累计收益 / 收益率</div>
            <div class="acct-ret-val num">${profitTxt}</div>
            <div class="num" style="font-size:13px;opacity:0.88;">${retTxt}</div>
          </div>
        </div>
      </div>

      <div class="acct-body">
        <div class="acct-mini-grid">
          <div class="acct-mini-cell">
            <div class="acct-mini-label">累计投入</div>
            <div class="acct-mini-val num">${fmtMoney(totalInvested)}</div>
          </div>
          <div class="acct-mini-cell">
            <div class="acct-mini-label">已确认本金</div>
            <div class="acct-mini-val num">${fmtMoney(confirmedInv)}</div>
          </div>
          <div class="acct-mini-cell">
            <div class="acct-mini-label">发车 / 观望</div>
            <div class="acct-mini-val num">${orderCnt} 笔 · 观望 ${skipCnt} 天</div>
          </div>
        </div>

        <div class="alloc-box">
          <div class="alloc-head">
            <span>${hasAlloc ? "当前攻防仓位配比" : "预设攻防目标配比（待首日成交生效）"}</span>
            <span class="num muted">防守底仓目标 ≥ ${targetDef.toFixed(0)}%</span>
          </div>
          <div class="alloc-bar">
            <div class="alloc-seg-eq" style="width:${eqPct}%"></div>
            <div class="alloc-seg-def" style="width:${defPct}%"></div>
            <div class="alloc-target-line" style="left:${100 - targetDef}%" title="防守底仓 30% 目标线"></div>
          </div>
          <div class="alloc-legend num">
            <span><i class="legend-dot" style="background:var(--navy)"></i>宽基进攻 ${eqPct.toFixed(1)}%${hasAlloc ? ` (${fmtMoney(alloc.equity_amount)})` : ""}</span>
            <span><i class="legend-dot" style="background:#D97706"></i>黄金+国债防守 ${defPct.toFixed(1)}%${hasAlloc ? ` (${fmtMoney(alloc.defensive_amount)})` : ""}</span>
          </div>
        </div>

        <div class="card-watermark" style="margin-top:auto;">
          <span class="wm-brand">两点半不看盘</span>
          <span>T+1 确认后 09:00 自动对账更新</span>
        </div>
      </div>
    `;
  }

  function renderRadarRow(row, isDefensive) {
    const action = String(row.today_action || "观望");
    const isBuy = action.includes("买入");
    const isSell = action.includes("减仓");

    const bias = Number(row.bias60_pct || 0);
    let dotPct = 50;
    let ticksHtml = "";

    if (!isDefensive && row.pe5y !== null && row.pe5y !== undefined) {
      const pe = Number(row.pe5y);
      dotPct = Math.max(3, Math.min(97, pe));
      ticksHtml = `
        <span class="thermo-tick" style="left:35%" title="35% 很便宜"></span>
        <span class="thermo-tick" style="left:50%" title="50% 低估线"></span>
        <span class="thermo-tick" style="left:75%" title="75% 偏贵线"></span>
      `;
    } else {
      // Map bias60 [-12%, +6%] -> [0%, 100%], 0% sits at 66.7%
      dotPct = Math.max(4, Math.min(96, ((bias + 12) / 18) * 100));
      ticksHtml = `<span class="thermo-tick" style="left:66.7%" title="0% 60日均线"></span>`;
    }

    const st = radarShortStatus(row.status_label);
    const pillCls = isBuy ? "action-pill is-buy" : isSell ? "action-pill is-sell" : "action-pill";
    const pillTxt = isBuy ? "+100元" : isSell ? "减2成" : "观望";
    const metricTxt =
      !isDefensive && row.pe5y !== null && row.pe5y !== undefined
        ? `PE分位 ${Number(row.pe5y).toFixed(1)}%`
        : `60日偏离 ${bias >= 0 ? "+" : ""}${bias.toFixed(1)}%`;

    return `
      <div class="radar-row ${isBuy ? "is-buy" : isSell ? "is-sell" : ""}">
        <div class="radar-left">
          <div class="radar-left-top">
            <span class="radar-name">${esc(row.track_name)}</span>
            <span class="radar-tag ${st.cls}">${esc(st.text)}</span>
          </div>
          <div class="radar-metric num">${esc(metricTxt)}</div>
        </div>

        <div class="radar-bar">
          <div class="thermo-track ${isDefensive ? "is-defensive" : ""}">
            ${ticksHtml}
            <div class="thermo-dot" style="left:${dotPct.toFixed(1)}%"></div>
          </div>
        </div>

        <div class="radar-act">
          <span class="${pillCls} num">${pillTxt}</span>
        </div>
      </div>
    `;
  }

  function renderRadar(data) {
    const box = document.getElementById("radarContent");
    const dec = data.latest_decision || {};
    const pulse = data.market_pulse || {};
    const board = dec.board || [];

    const equities = board.filter((r) => r.asset_class === "equity");
    const defensives = board.filter((r) => r.asset_class !== "equity");
    const avgTemp =
      pulse.equity_avg_pe5y !== null && pulse.equity_avg_pe5y !== undefined
        ? Number(pulse.equity_avg_pe5y)
        : null;

    box.innerHTML = `
      <div class="radar-head">
        <div class="radar-head-top">
          <h2 class="card-title">8 只基金估值水位</h2>
          <span class="radar-date num">${esc(dec.trade_date || "--")}</span>
        </div>
        <div class="radar-head-sub">
          <div class="card-sub">宽基看近 5 年 PE 分位 · 科创50/金债看 60 日偏离</div>
          ${avgTemp !== null ? `<span class="radar-temp-pill num">宽基均温 <strong>${avgTemp.toFixed(1)}°</strong></span>` : ""}
        </div>
      </div>

      <div class="radar-group">
        <div class="radar-group-head">
          <span>宽基（${equities.length} 只 · PE 分位 / 60 日偏离）</span>
          <span class="radar-scale-hint">便宜 ← 水位 → 偏贵</span>
        </div>
        <div class="radar-table">
          ${equities.map((r) => renderRadarRow(r, false)).join("")}
        </div>
      </div>

      <div class="radar-group">
        <div class="radar-group-head">
          <span>防守（${defensives.length} 只 · 60 日均线偏离）</span>
        </div>
        <div class="radar-table">
          ${defensives.map((r) => renderRadarRow(r, true)).join("")}
        </div>
      </div>

      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘</span>
        <span>个人实盘记录 · 非投资建议</span>
      </div>
    `;
  }

  function layoutEndLabels(items, minY, maxY, minGap) {
    const sorted = items.map((it) => ({ ...it })).sort((a, b) => a.y - b.y);
    for (let i = 0; i < sorted.length; i++) {
      sorted[i].adjY = Math.max(minY, Math.min(maxY, sorted[i].y));
    }
    for (let i = 1; i < sorted.length; i++) {
      if (sorted[i].adjY - sorted[i - 1].adjY < minGap) {
        sorted[i].adjY = sorted[i - 1].adjY + minGap;
      }
    }
    if (sorted.length > 0 && sorted[sorted.length - 1].adjY > maxY) {
      sorted[sorted.length - 1].adjY = maxY;
      for (let i = sorted.length - 2; i >= 0; i--) {
        if (sorted[i + 1].adjY - sorted[i].adjY < minGap) {
          sorted[i].adjY = sorted[i + 1].adjY - minGap;
        }
      }
    }
    const result = {};
    for (const item of sorted) result[item.key] = item.adjY;
    return result;
  }

  function renderReturns(data) {
    const box = document.getElementById("returnsContent");
    const rs = data.returns_summary || {};
    const liveCurve = data.live_curve || [];
    const k = data.kpis || {};
    const hasData = Boolean(rs.has_data || liveCurve.length > 0);
    const liveDays = Number(rs.live_days || liveCurve.length || k.live_days || 0);
    const isLiveMode = data.mode === "live" || liveDays > 0;

    const totalProfit = Number(rs.total_profit !== undefined ? rs.total_profit : k.total_profit || 0);
    const totalRet = Number(rs.total_return_pct !== undefined ? rs.total_return_pct : k.total_return_pct || 0);
    const hasProfit = hasData || Number(k.confirmed_invested || 0) > 0;
    const profitCls = !hasProfit ? "muted" : totalProfit > 0 ? "up" : totalProfit < 0 ? "down" : "";
    const profitTxt = !hasProfit ? "--" : fmtSignedMoney(totalProfit);
    const retTxt = !hasProfit ? "--" : fmtPct(totalRet);

    const dailyProfit = rs.daily_profit;
    const dailyDelta = rs.daily_return_delta;
    const dailyCls = dailyProfit == null ? "muted" : Number(dailyProfit) > 0 ? "up" : Number(dailyProfit) < 0 ? "down" : "";
    const dailyTxt = dailyProfit == null ? "--" : fmtSignedMoney(dailyProfit);
    const dailySub = dailyProfit == null ? "待 T+1 净值结算" : `${rs.latest_date || ""} (${fmtPct(dailyDelta)})`;

    const alphaHs = rs.alpha_vs_hs300_pct;
    const alphaCls = alphaHs == null ? "muted" : Number(alphaHs) >= 0 ? "up" : "down";
    const alphaTxt = alphaHs == null ? "--" : fmtPct(alphaHs);
    const alphaSub = rs.alpha_vs_eq_pct != null ? `相对8只等权 ${fmtPct(rs.alpha_vs_eq_pct)}` : "按同日同额扣款对标";

    const periods = rs.periods || {};
    const periodCells = [
      { label: "近 5 日", val: periods.last_5d_pct },
      { label: "近 20 日", val: periods.last_20d_pct },
      { label: "今年以来", val: periods.ytd_pct },
      { label: "成立以来", val: periods.since_inception_pct },
      { label: "实盘最大回撤", val: hasData && liveCurve.length >= 2 ? rs.max_drawdown_pct : null, neutral: true },
      { label: "日胜率", val: rs.win_rate_pct, suffix: "%", unsigned: true },
    ];

    const calItems = rs.daily_calendar || [];
    let calHtml = "";
    if (calItems.length > 0) {
      calHtml = `
        <div class="pnl-cal-grid">
          ${calItems
            .map((c) => {
              const p = Number(c.daily_profit || 0);
              const cls = p > 0 ? "is-win" : p < 0 ? "is-loss" : "";
              const valStr = p === 0 ? "0" : (p > 0 ? "+" : "") + p.toFixed(1);
              return `
                <div class="pnl-cal-cell ${cls}" title="${esc(c.date)} 累计收益 ${fmtSignedMoney(c.cum_profit)}">
                  <div class="pnl-cal-date num">${esc(String(c.date || "").slice(5))}</div>
                  <div class="pnl-cal-val num">${valStr}</div>
                </div>
              `;
            })
            .join("")}
        </div>
        <div class="cal-empty-note num">盈利 ${rs.win_days || 0} 天 · 亏损 ${rs.loss_days || 0} 天 · 持平 ${rs.flat_days || 0} 天（单位：元）</div>
      `;
    } else {
      calHtml = `
        <div class="pnl-cal-grid">
          ${["一", "二", "三", "四", "五", "一", "二"]
            .map(
              (d) => `
              <div class="pnl-cal-cell is-placeholder">
                <div class="pnl-cal-date">周${d}</div>
                <div class="pnl-cal-val num">--</div>
              </div>
            `
            )
            .join("")}
        </div>
        <div class="cal-empty-note">确认实盘后每日 09:00 记账当日真实盈亏</div>
      `;
    }

    const contribs = rs.fund_contributions || [];
    let contribHtml = "";
    if (contribs.length > 0) {
      const maxAbs = Math.max(1, ...contribs.map((c) => Math.abs(Number(c.profit || 0))));
      contribHtml = `
        <div class="contrib-list">
          ${contribs
            .map((c) => {
              const p = Number(c.profit || 0);
              const cls = p > 0 ? "up" : p < 0 ? "down" : "flat";
              const wPct = Math.max(4, Math.min(100, (Math.abs(p) / maxAbs) * 100));
              return `
                <div class="contrib-row">
                  <div class="contrib-head">
                    <span class="contrib-name">${esc(c.short_name)} <span class="muted num" style="font-weight:500;">${esc(c.code)}</span></span>
                    <span class="${cls} num" style="font-weight:800;">${fmtSignedMoney(p)} (${fmtPct(c.profit_pct)})</span>
                  </div>
                  <div class="contrib-bar-track">
                    <div class="contrib-bar-fill ${cls}" style="width:${wPct.toFixed(1)}%"></div>
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
      `;
    } else {
      contribHtml = `<div class="ret-sub-empty">T+1 确认持仓份额后显示每只基金盈亏贡献</div>`;
    }

    const badgePill = hasData
      ? `<span class="pill is-live num">实盘第 ${liveCurve.length} 天 · 实时更新</span>`
      : isLiveMode
      ? `<span class="pill is-warn">实盘待结算（T+1 确认后出曲线）</span>`
      : `<span class="pill">未开启实盘 · 真实收益模块</span>`;

    box.innerHTML = `
      <div class="card-header">
        <div class="card-title-wrap">
          <div class="card-kicker">真实盈亏统计 · 与历史回测严格分离</div>
          <h2 class="card-title">实盘投资收益</h2>
        </div>
        ${badgePill}
      </div>

      <div class="ret-kpis">
        <div class="ret-kpi-box is-highlight">
          <div class="ret-kpi-label">实盘累计收益</div>
          <div class="ret-kpi-val num ${profitCls}">${profitTxt}</div>
          <div class="ret-kpi-sub num">累计投入 ${fmtMoney(k.total_invested || 0)}</div>
        </div>
        <div class="ret-kpi-box">
          <div class="ret-kpi-label">累计收益率</div>
          <div class="ret-kpi-val num ${profitCls}">${retTxt}</div>
          <div class="ret-kpi-sub num">已确认本金 ${fmtMoney(k.confirmed_invested || 0)}</div>
        </div>
        <div class="ret-kpi-box">
          <div class="ret-kpi-label">最新一日盈亏</div>
          <div class="ret-kpi-val num ${dailyCls}">${dailyTxt}</div>
          <div class="ret-kpi-sub num">${esc(dailySub)}</div>
        </div>
        <div class="ret-kpi-box">
          <div class="ret-kpi-label">实盘跑赢沪深 300</div>
          <div class="ret-kpi-val num ${alphaCls}">${alphaTxt}</div>
          <div class="ret-kpi-sub num">${esc(alphaSub)}</div>
        </div>
      </div>

      <div class="ret-main-grid">
        <div class="ret-panel">
          <div class="ret-panel-head">
            <span class="ret-panel-title">实盘累计收益率走势</span>
            <div class="ret-panel-legend">
              <span><i class="line-swatch red"></i> 实盘</span>
              <span><i class="line-swatch navy"></i> 8只等权</span>
              <span><i class="line-swatch slate"></i> 沪深300</span>
            </div>
          </div>
          <div class="ret-chart-wrap">
            <svg id="liveCurveSvg" viewBox="0 0 560 205" preserveAspectRatio="xMidYMid meet"></svg>
          </div>
          <div class="period-strip">
            ${periodCells
              .map((cell) => {
                const hasV = cell.val !== null && cell.val !== undefined;
                let cls = "muted";
                let txt = "--";
                if (hasV) {
                  const n = Number(cell.val);
                  if (cell.unsigned) {
                    cls = "navy";
                    txt = n.toFixed(1) + (cell.suffix || "%");
                  } else if (cell.neutral) {
                    cls = n < 0 ? "down" : "";
                    txt = n.toFixed(2) + "%";
                  } else {
                    cls = n > 0 ? "up" : n < 0 ? "down" : "";
                    txt = fmtPct(n);
                  }
                }
                return `
                  <div class="period-cell">
                    <div class="period-cell-label">${esc(cell.label)}</div>
                    <div class="period-cell-val num ${cls}">${txt}</div>
                  </div>
                `;
              })
              .join("")}
          </div>
        </div>

        <div class="ret-side-col">
          <div class="ret-panel">
            <div class="ret-panel-head">
              <span class="ret-panel-title">实盘盈亏日历（近 14 个交易日）</span>
              <span class="muted num" style="font-size:11px;">${calItems.length > 0 ? `${calItems.length} 天记录` : "待开启"}</span>
            </div>
            ${calHtml}
          </div>

          <div class="ret-panel" style="flex:1;">
            <div class="ret-panel-head">
              <span class="ret-panel-title">单只基金收益贡献榜</span>
              <span class="muted num" style="font-size:11px;">${contribs.length > 0 ? `${contribs.length} 只持仓` : "暂无持仓"}</span>
            </div>
            ${contribHtml}
          </div>
        </div>
      </div>

      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘 · 实盘投资收益总览</span>
        <span>仅统计同花顺独立分仓真实持仓与净值，严禁混入演练与回测数据</span>
      </div>
    `;

    renderLiveCurveSvg(liveCurve);
  }

  function renderLiveCurveSvg(liveCurve) {
    const svg = document.getElementById("liveCurveSvg");
    if (!svg) return;
    const W = 560, H = 205, padL = 42, padR = 72, padT = 18, padB = 26;

    if (!liveCurve || liveCurve.length === 0) {
      const zeroY = padT + (H - padT - padB) / 2;
      svg.innerHTML = `
        <line x1="${padL}" y1="${padT}" x2="${W - padR}" y2="${padT}" stroke="#EFEDE8" stroke-width="1" />
        <line x1="${padL}" y1="${zeroY}" x2="${W - padR}" y2="${zeroY}" stroke="#CBD5E1" stroke-dasharray="4 3" />
        <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="#EFEDE8" stroke-width="1" />
        <text x="${padL - 6}" y="${zeroY + 4}" text-anchor="end" font-size="11" fill="#7B8494">0%</text>
        <rect x="78" y="${zeroY - 18}" width="404" height="36" rx="18" fill="#FFFFFF" stroke="#E8E5DE" />
        <text x="280" y="${zeroY + 4}" text-anchor="middle" font-size="12" font-weight="600" fill="#475467">开启实盘并在 T+1 份额确认后，每日 09:00 自动绘制真实收益曲线</text>
      `;
      return;
    }

    if (liveCurve.length === 1) {
      const pt = liveCurve[0];
      const r = Number(pt.return_pct || 0);
      const zeroY = padT + (H - padT - padB) / 2;
      const midX = (padL + W - padR) / 2;
      svg.innerHTML = `
        <line x1="${padL}" y1="${zeroY}" x2="${W - padR}" y2="${zeroY}" stroke="#CBD5E1" stroke-dasharray="4 3" />
        <text x="${padL - 6}" y="${zeroY + 4}" text-anchor="end" font-size="11" fill="#7B8494">0%</text>
        <circle cx="${midX}" cy="${zeroY}" r="5" fill="#DB2142" />
        <text x="${midX}" y="${zeroY - 14}" text-anchor="middle" font-size="12" font-weight="700" fill="#1F3A5F">${esc(pt.trade_date)} 实盘第 1 天基准已记录 (${fmtPct(r)})，次日起自动连线</text>
      `;
      return;
    }

    const points = liveCurve.map((p) => ({
      date: p.trade_date,
      strat: Number(p.return_pct || 0),
      eq: Number(p.bench_eq_return_pct || 0),
      hs: Number(p.bench_hs300_return_pct || 0),
    }));
    const allVals = points.flatMap((p) => [p.strat, p.eq, p.hs]);
    let minV = Math.min(0, ...allVals);
    let maxV = Math.max(1, ...allVals);
    const span = Math.max(1, maxV - minV);
    minV -= span * 0.12;
    maxV += span * 0.12;

    const xOf = (i) => padL + (i / (points.length - 1)) * (W - padL - padR);
    const yOf = (v) => padT + (1 - (v - minV) / (maxV - minV)) * (H - padT - padB);
    const pathOf = (key) =>
      points.map((p, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(p[key]).toFixed(1)}`).join(" ");
    const areaPath = `${pathOf("strat")} L${xOf(points.length - 1).toFixed(1)},${yOf(minV).toFixed(1)} L${xOf(0).toFixed(1)},${yOf(minV).toFixed(1)} Z`;

    let grid = "";
    for (let i = 0; i <= 2; i++) {
      const val = minV + ((maxV - minV) * i) / 2;
      const y = yOf(val);
      grid += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#EFEDE8" stroke-width="1" />`;
      grid += `<text x="${padL - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="#7B8494">${val.toFixed(1)}%</text>`;
    }
    const zeroY = yOf(0);
    grid += `<line x1="${padL}" y1="${zeroY.toFixed(1)}" x2="${W - padR}" y2="${zeroY.toFixed(1)}" stroke="#CBD5E1" stroke-dasharray="3 3" />`;

    const lastPt = points[points.length - 1];
    const lastX = xOf(points.length - 1);
    const yStrat = yOf(lastPt.strat);
    const yEq = yOf(lastPt.eq);
    const yHs = yOf(lastPt.hs);
    const adjY = layoutEndLabels(
      [
        { key: "strat", y: yStrat },
        { key: "eq", y: yEq },
        { key: "hs", y: yHs },
      ],
      padT + 8,
      H - padB - 4,
      18
    );

    svg.innerHTML = `
      <defs>
        <linearGradient id="liveRedFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#DB2142" stop-opacity="0.16" />
          <stop offset="100%" stop-color="#DB2142" stop-opacity="0.0" />
        </linearGradient>
      </defs>
      ${grid}
      <text x="${padL}" y="${H - 6}" text-anchor="start" font-size="11" fill="#7B8494">${esc(points[0].date.slice(5))}</text>
      <text x="${lastX.toFixed(1)}" y="${H - 6}" text-anchor="end" font-size="11" fill="#7B8494">${esc(lastPt.date.slice(5))}</text>
      <path d="${areaPath}" fill="url(#liveRedFill)" />
      <path d="${pathOf("hs")}" fill="none" stroke="#94A3B8" stroke-width="1.8" stroke-dasharray="2 3" />
      <path d="${pathOf("eq")}" fill="none" stroke="#1F3A5F" stroke-width="2" stroke-dasharray="5 3" />
      <path d="${pathOf("strat")}" fill="none" stroke="#DB2142" stroke-width="2.6" />
      <circle cx="${lastX.toFixed(1)}" cy="${yHs.toFixed(1)}" r="3" fill="#94A3B8" />
      <circle cx="${lastX.toFixed(1)}" cy="${yEq.toFixed(1)}" r="3.2" fill="#1F3A5F" />
      <circle cx="${lastX.toFixed(1)}" cy="${yStrat.toFixed(1)}" r="4" fill="#DB2142" />
      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.strat + 4).toFixed(1)}" font-size="12" font-weight="800" fill="#DB2142">${fmtPct(lastPt.strat)}</text>
      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.eq + 4).toFixed(1)}" font-size="11.5" font-weight="700" fill="#1F3A5F">${fmtPct(lastPt.eq)}</text>
      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.hs + 4).toFixed(1)}" font-size="11.5" font-weight="600" fill="#64748B">${fmtPct(lastPt.hs)}</text>
    `;
  }

  function renderPerf(data) {
    const box = document.getElementById("perfContent");
    const bt = data.backtest || {};
    const s = bt.summary || {};

    const points = (bt.series || []).map((p) => ({
      date: p.date,
      strat: Number(p.strategy_ret || 0),
      eq: Number(p.eq_ret || 0),
      hs: Number(p.hs300_ret || 0),
    }));

    const stratVal = Number(s.strategy_return_pct || 0);
    const eqVal = Number(s.eq_return_pct || 0);
    const hsVal = Number(s.hs300_return_pct || 0);
    const alphaHs = Number(s.alpha_vs_hs300_pct || 0);
    const buckets = s.day_buckets || {};
    const footLeft = `两点半不看盘 · ${s.start_date || "--"} ~ ${s.end_date || "--"}（${s.trading_days || "--"} 个交易日历史净值模拟）`;

    box.innerHTML = `
      <div class="card-header">
        <div class="card-title-wrap">
          <div class="card-kicker">方法有效性历史回测参考</div>
          <h2 class="card-title">近 3 年历史回测 vs 双基准</h2>
        </div>
        <span class="pill is-warn">历史回测 · 非实盘</span>
      </div>

      <div class="perf-kpis">
        <div class="perf-kpi-box is-primary">
          <div class="perf-kpi-label"><span class="line-swatch red"></span><span>本方法回测</span></div>
          <div class="perf-kpi-val num up">${fmtPct(stratVal)}</div>
        </div>
        <div class="perf-kpi-box">
          <div class="perf-kpi-label"><span class="line-swatch navy"></span><span>8 只等权基准</span></div>
          <div class="perf-kpi-val num navy">${fmtPct(eqVal)}</div>
        </div>
        <div class="perf-kpi-box">
          <div class="perf-kpi-label"><span class="line-swatch slate"></span><span>同期沪深 300</span></div>
          <div class="perf-kpi-val num muted">${fmtPct(hsVal)}</div>
        </div>
      </div>

      <div class="perf-chart-wrap">
        <svg id="curveSvg" viewBox="0 0 640 224" preserveAspectRatio="xMidYMid meet"></svg>
      </div>

      <div class="perf-stats-grid">
        <div class="perf-stat">
          <div class="perf-stat-label">跑赢沪深 300</div>
          <div class="perf-stat-val num up">${fmtPct(alphaHs)}</div>
        </div>
        <div class="perf-stat">
          <div class="perf-stat-label">最大回撤对比</div>
          <div class="perf-stat-val num">${Number(s.strategy_mdd_pct || 0).toFixed(1)}% vs ${Number(s.hs300_mdd_pct || 0).toFixed(1)}%</div>
        </div>
        <div class="perf-stat">
          <div class="perf-stat-label">日均模拟投入</div>
          <div class="perf-stat-val num">${Number(s.avg_daily_invest || 0).toFixed(0)} 元/天</div>
        </div>
        <div class="perf-stat">
          <div class="perf-stat-label">高切低轮动</div>
          <div class="perf-stat-val num">${s.rebalance_count || 0} 次</div>
        </div>
      </div>

      <div class="bucket-strip num">
        <span>3 年发车节奏分布：</span>
        <span>0只观望 <strong>${buckets["0"] || 0}</strong>天 · 买1只 <strong>${buckets["1"] || 0}</strong>天 · 买2只 <strong>${buckets["2"] || 0}</strong>天 · 买3只 <strong>${buckets["3"] || 0}</strong>天</span>
      </div>

      <div class="card-watermark">
        <span class="wm-brand">${esc(footLeft)}</span>
        <span>历史回测不代表实盘与未来收益</span>
      </div>
    `;

    const svg = document.getElementById("curveSvg");
    if (points.length < 2) {
      svg.innerHTML = '<text x="320" y="112" text-anchor="middle" fill="#7B8494" font-size="13">暂无足够曲线数据</text>';
      return;
    }

    const W = 640, H = 224, padL = 44, padR = 78, padT = 18, padB = 26;
    const allVals = points.flatMap((p) => [p.strat, p.eq, p.hs]);
    let minV = Math.min(0, ...allVals);
    let maxV = Math.max(5, ...allVals);
    const span = Math.max(2, maxV - minV);
    minV -= span * 0.08;
    maxV += span * 0.1;

    const xOf = (i) => padL + (i / (points.length - 1)) * (W - padL - padR);
    const yOf = (v) => padT + (1 - (v - minV) / (maxV - minV)) * (H - padT - padB);
    const pathOf = (key) =>
      points.map((p, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(p[key]).toFixed(1)}`).join(" ");
    const areaPath = `${pathOf("strat")} L${xOf(points.length - 1).toFixed(1)},${yOf(minV).toFixed(1)} L${xOf(0).toFixed(1)},${yOf(minV).toFixed(1)} Z`;

    let grid = "";
    for (let i = 0; i <= 3; i++) {
      const val = minV + ((maxV - minV) * i) / 3;
      const y = yOf(val);
      grid += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#EFEDE8" stroke-width="1" />`;
      grid += `<text x="${padL - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="#7B8494">${val.toFixed(0)}%</text>`;
    }
    const zeroY = yOf(0);
    grid += `<line x1="${padL}" y1="${zeroY.toFixed(1)}" x2="${W - padR}" y2="${zeroY.toFixed(1)}" stroke="#CBD5E1" stroke-dasharray="3 3" />`;

    const lastPt = points[points.length - 1];
    const lastX = xOf(points.length - 1);
    const yStrat = yOf(lastPt.strat);
    const yEq = yOf(lastPt.eq);
    const yHs = yOf(lastPt.hs);

    const adjY = layoutEndLabels(
      [
        { key: "strat", y: yStrat },
        { key: "eq", y: yEq },
        { key: "hs", y: yHs },
      ],
      padT + 8,
      H - padB - 4,
      18
    );

    const midPt = points[Math.floor(points.length / 2)];
    const midX = xOf(Math.floor(points.length / 2));

    svg.innerHTML = `
      <defs>
        <linearGradient id="perfRedFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#DB2142" stop-opacity="0.16" />
          <stop offset="100%" stop-color="#DB2142" stop-opacity="0.0" />
        </linearGradient>
      </defs>
      ${grid}
      <text x="${padL}" y="${H - 6}" text-anchor="start" font-size="11" fill="#7B8494">${points[0].date.slice(0, 7)}</text>
      <text x="${midX.toFixed(1)}" y="${H - 6}" text-anchor="middle" font-size="11" fill="#7B8494">${midPt.date.slice(0, 7)}</text>
      <text x="${lastX.toFixed(1)}" y="${H - 6}" text-anchor="end" font-size="11" fill="#7B8494">${lastPt.date.slice(0, 7)}</text>

      <path d="${areaPath}" fill="url(#perfRedFill)" />
      <path d="${pathOf("hs")}" fill="none" stroke="#94A3B8" stroke-width="1.8" stroke-dasharray="2 3" />
      <path d="${pathOf("eq")}" fill="none" stroke="#1F3A5F" stroke-width="2" stroke-dasharray="5 3" />
      <path d="${pathOf("strat")}" fill="none" stroke="#DB2142" stroke-width="2.6" />

      <circle cx="${lastX.toFixed(1)}" cy="${yHs.toFixed(1)}" r="3" fill="#94A3B8" />
      <circle cx="${lastX.toFixed(1)}" cy="${yEq.toFixed(1)}" r="3.2" fill="#1F3A5F" />
      <circle cx="${lastX.toFixed(1)}" cy="${yStrat.toFixed(1)}" r="4" fill="#DB2142" />

      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.strat + 4).toFixed(1)}" font-size="12" font-weight="800" fill="#DB2142">${fmtPct(lastPt.strat)}</text>
      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.eq + 4).toFixed(1)}" font-size="11.5" font-weight="700" fill="#1F3A5F">${fmtPct(lastPt.eq)}</text>
      <text x="${(lastX + 8).toFixed(1)}" y="${(adjY.hs + 4).toFixed(1)}" font-size="11.5" font-weight="600" fill="#64748B">${fmtPct(lastPt.hs)}</text>
    `;
  }

  function renderToday(data) {
    const box = document.getElementById("todayContent");
    const dec = data.latest_decision;
    if (!dec) {
      box.innerHTML = `
        <div class="card-header">
          <div class="card-title-wrap">
            <div class="card-kicker">操作逻辑拆解</div>
            <h2 class="card-title">今日 14:30 操作拆解</h2>
          </div>
        </div>
        <div class="empty-box"><span class="empty-dot"></span><span>等待当日 14:15 规则信号</span></div>
      `;
      return;
    }

    const totalAmt = Number(dec.total_buy_amount || 0);
    const buyCount = Number(dec.daily_buy_count || 0);
    const sells = dec.sells || [];
    const items = [...(dec.buys || []), ...(dec.rebalance_buys || []), ...sells];
    const pickedCodes = new Set(items.map((x) => x.code));
    const skipped = (dec.board || []).filter((b) => !pickedCodes.has(b.code));

    const itemsHtml =
      items.length === 0
        ? `<div class="empty-box"><span class="empty-dot"></span><span>全池均不在便宜或低吸区间，今日 0 元空仓观望。</span></div>`
        : items
            .map((it) => {
              const isSell = Boolean(it.sell_amount);
              const sName = shortName(it.code, it.name, it.short_name);
              return `
                <div class="today-item">
                  <div class="today-item-top">
                    <span class="today-item-name">${esc(it.track_name || "")} · ${esc(sName)} <span class="muted num" style="font-weight:500;font-size:12px;">${esc(it.code)}</span></span>
                    <span class="action-pill ${isSell ? "is-sell" : "is-buy"} num">${isSell ? `卖 ${Number(it.sell_amount).toFixed(0)} 元` : "+100 元"}</span>
                  </div>
                  <div class="today-item-reason">${esc(it.reason || "")}</div>
                </div>
              `;
            })
            .join("");

    const skippedChips = skipped
      .map((b) => {
        const valStr = b.pe5y != null ? `PE ${Number(b.pe5y).toFixed(0)}%` : `60日 ${fmtPct(b.bias60_pct, 1)}`;
        return `<span class="skip-chip num">${esc(b.track_name)} · ${valStr}（${esc(b.status_label)}）</span>`;
      })
      .join("");

    box.innerHTML = `
      <div class="card-header">
        <div class="card-title-wrap">
          <div class="card-kicker">大白话可解释性 · 无花哨策略名</div>
          <h2 class="card-title">今日 14:30 操作拆解</h2>
        </div>
        <span class="pill num">${esc(dec.trade_date || "--")}</span>
      </div>

      <div class="today-headline">${totalAmt <= 0 && sells.length === 0 ? "今日不动（0 元观望）" : `今日买入 ${buyCount} 只 · 合计 ${totalAmt.toFixed(0)} 元`}</div>
      <div class="card-sub">${esc(data.rules_summary || "")}</div>

      <div class="today-items">${itemsHtml}</div>

      ${skipped.length > 0 ? `
        <div class="skip-chips-box">
          <div class="skip-chips-title">今日未动标的（${skipped.length} 只观望）</div>
          <div class="skip-chips">${skippedChips}</div>
        </div>
      ` : ""}

      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘</span>
        <span>${dec.eval_data_date ? `估值基准日 ${esc(dec.eval_data_date)}` : "14:15 盘中实时过滤"}</span>
      </div>
    `;
  }

  function renderHoldings(data) {
    const box = document.getElementById("holdingsContent");
    const holdings = data.holdings || [];
    const inTransit = (data.allocation || {}).in_transit_orders || [];
    const boardMap = buildBoardMap(data);

    if (holdings.length > 0) {
      const totalMv = holdings.reduce((acc, h) => acc + Number(h.market_value || 0), 0);
      const rowsHtml = holdings
        .map((h) => {
          const mv = Number(h.market_value || 0);
          const wt = totalMv > 0 ? (mv / totalMv) * 100 : 0;
          const pnl = Number(h.profit || 0);
          const cls = pnl > 0 ? "up" : pnl < 0 ? "down" : "muted";
          const sName = shortName(h.code, h.name, h.short_name);
          const b = boardMap[h.code];
          const stHtml = b ? `<span class="status-tag ${statusClass(b.status_label)}" style="font-size:10.5px;padding:1px 6px;">${esc(b.status_label)}</span>` : "";
          return `
            <div class="data-row">
              <div class="data-row-main">
                <div class="data-row-title">
                  <span>${esc(sName)}</span>
                  <span class="muted num" style="font-size:12px;font-weight:500;">${esc(h.code)}</span>
                  ${stHtml}
                </div>
                <div class="data-row-sub num">仓位占比 ${wt.toFixed(1)}%</div>
                <div class="weight-bar"><div class="weight-bar-fill" style="width:${Math.min(100, wt).toFixed(1)}%"></div></div>
              </div>
              <div class="data-row-right num">
                <div class="data-row-val">${fmtMoney(mv)}</div>
                <div class="data-row-pnl ${cls}">${fmtSignedMoney(pnl)} (${fmtPct(h.profit_pct)})</div>
              </div>
            </div>
          `;
        })
        .join("");

      box.innerHTML = `
        <div class="card-header">
          <div class="card-title-wrap">
            <div class="card-kicker">独立分仓「两点半百元实盘」</div>
            <h2 class="card-title">当前分仓持仓</h2>
          </div>
          <span class="pill is-live num">已确认 ${holdings.length} 只</span>
        </div>
        <div class="data-list">${rowsHtml}</div>
        <div class="card-watermark">
          <span class="wm-brand">两点半不看盘</span>
          <span>合计持仓市值 ${fmtMoney(totalMv)}</span>
        </div>
      `;
      return;
    }

    if (inTransit.length > 0) {
      const transitHtml = inTransit
        .map((o) => `
          <div class="data-row">
            <div class="data-row-main">
              <div class="data-row-title">
                <span>${esc(o.short_name || shortName(o.fund_code, o.fund_name))}</span>
                <span class="muted num" style="font-size:12px;font-weight:500;">${esc(o.fund_code)}</span>
              </div>
              <div class="data-row-sub">${esc(o.status || "已受理，待 T+1 确认")}</div>
            </div>
            <div class="data-row-right num">
              <div class="data-row-val up">+${Number(o.amount || 0).toFixed(2)} 元</div>
              <div class="data-row-pnl muted">今日在途</div>
            </div>
          </div>
        `)
        .join("");

      box.innerHTML = `
        <div class="card-header">
          <div class="card-title-wrap">
            <div class="card-kicker">独立分仓「两点半百元实盘」</div>
            <h2 class="card-title">当前分仓持仓</h2>
          </div>
          <span class="pill is-warn num">今日在途 ${inTransit.length} 笔</span>
        </div>
        <div class="data-list">${transitHtml}</div>
        <div class="card-watermark">
          <span class="wm-brand">两点半不看盘</span>
          <span>首日申购将于 T+1 确认后计入持仓明细</span>
        </div>
      `;
      return;
    }

    box.innerHTML = `
      <div class="card-header">
        <div class="card-title-wrap">
          <div class="card-kicker">独立分仓「两点半百元实盘」</div>
          <h2 class="card-title">当前分仓持仓</h2>
        </div>
        <span class="pill">待确认持仓</span>
      </div>
      <div class="empty-box">
        <span class="empty-dot"></span>
        <span>开启实盘并在 T+1 确认份额后，这里将展示各基金实际持仓市值、占比与盈亏明细。</span>
      </div>
      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘</span>
        <span>演练模式不写入模拟持仓</span>
      </div>
    `;
  }

  function renderLedger(data) {
    const box = document.getElementById("ledgerContent");
    const orders = data.recent_orders || [];

    if (orders.length > 0) {
      const rowsHtml = orders
        .slice(0, 12)
        .map((o) => {
          const isSell = String(o.side).toUpperCase() === "SELL";
          const sName = shortName(o.fund_code, o.fund_name, o.short_name);
          const status = String(o.status || "已提交");
          const isConfirmed = status.includes("确认成功");
          const isCancel = status.includes("撤单") || status.includes("失败");
          const stCls = isConfirmed ? "is-live" : isCancel ? "is-warn" : "";
          return `
            <div class="data-row">
              <div class="data-row-main">
                <div class="data-row-title">
                  <span>${esc(sName)}</span>
                  <span class="muted num" style="font-size:12px;font-weight:500;">${esc(o.fund_code)}</span>
                </div>
                <div class="data-row-sub num">${esc(o.trade_date)} · ${isSell ? "高切低卖出" : "低吸买入"}</div>
              </div>
              <div class="data-row-right num">
                <div class="data-row-val ${isSell ? "down" : "up"}">${isSell ? "-" : "+"}${Number(o.amount || 0).toFixed(0)} 元</div>
                <div class="data-row-pnl"><span class="pill ${stCls}" style="padding:1px 7px;font-size:11px;">${esc(status)}</span></div>
              </div>
            </div>
          `;
        })
        .join("");

      box.innerHTML = `
        <div class="card-header">
          <div class="card-title-wrap">
            <div class="card-kicker">爱基金真实委托流水（严格过滤演练记录）</div>
            <h2 class="card-title">实盘交易记录</h2>
          </div>
          <span class="pill is-live num">共 ${orders.length} 笔</span>
        </div>
        <div class="data-list">${rowsHtml}</div>
        <div class="card-watermark">
          <span class="wm-brand">两点半不看盘</span>
          <span>最近 ${Math.min(12, orders.length)} 笔实盘记录</span>
        </div>
      `;
      return;
    }

    box.innerHTML = `
      <div class="card-header">
        <div class="card-title-wrap">
          <div class="card-kicker">爱基金真实委托流水（严格过滤演练记录）</div>
          <h2 class="card-title">实盘交易记录</h2>
        </div>
        <span class="pill">暂无实盘成交</span>
      </div>
      <div class="empty-box">
        <span class="empty-dot"></span>
        <span>开启实盘后，每日 14:15 自动委托的申购/调仓单与 T+1 确认状态会同步记录在此。</span>
      </div>
      <div class="card-watermark">
        <span class="wm-brand">两点半不看盘</span>
        <span>严禁演练记录混入实盘账本</span>
      </div>
    `;
  }

  function renderAll(data) {
    state.data = data;
    const modeBadge = document.getElementById("modeBadge");
    const isLive = data.mode === "live" || Number((data.kpis || {}).live_days || 0) > 0;
    modeBadge.textContent = isLive ? "实盘运行中" : "演练预览模式";
    modeBadge.classList.toggle("is-live", isLive);

    renderDailyPoster(data);
    renderAccountCard(data);
    renderReturns(data);
    renderRadar(data);
    renderPerf(data);
    renderToday(data);
    renderHoldings(data);
    renderLedger(data);
  }

  function initControls() {
    const params = new URLSearchParams(window.location.search);
    const shot = params.get("shot");
    const preset = params.get("preset");
    const wParam = Number(params.get("w") || 0);

    if (preset && PRESET_WIDTHS[preset]) {
      state.preset = preset;
    }
    if (shot && CARD_LABELS[shot]) {
      state.shotMode = true;
      state.focusCard = shot;
      state.shotWidth = wParam >= 320 && wParam <= 1280 ? wParam : (PRESET_WIDTHS[state.preset] || 680);
    }

    applyLayoutState();

    document.querySelectorAll(".preset-group .studio-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.preset = btn.dataset.preset;
        applyLayoutState();
      });
    });

    const selectEl = document.getElementById("focusSelect");
    selectEl.addEventListener("change", () => {
      state.focusCard = selectEl.value;
      state.shotMode = false;
      applyLayoutState();
    });

    document.getElementById("btnPureShot").addEventListener("click", () => {
      openPureShot(state.focusCard);
    });

    document.getElementById("btnOpenPureFromBar").addEventListener("click", () => {
      openPureShot(state.focusCard);
    });

    document.getElementById("btnExitFocus").addEventListener("click", () => {
      state.focusCard = "all";
      state.shotMode = false;
      applyLayoutState();
    });

    document.querySelectorAll(".card-shot-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        openPureShot(btn.dataset.shotTarget);
      });
    });
  }

  initControls();

  fetch("./data/dashboard.json?ts=" + Date.now())
    .then((r) => r.json())
    .then((json) => renderAll(json))
    .catch((err) => {
      document.getElementById("dailyPosterContent").innerHTML =
        `<h1 class="poster-headline">数据加载失败</h1><p class="muted">${esc(err)}</p>`;
    });
})();
