/* ---- 记账页核心状态、工具、数据加载、洞察抽屉、投资卡片与 KPI ---- */
const $ = s => document.querySelector(s);
const state = {
  month: null, preset: 'single', rangeStart: null, rangeEnd: null,
  allMonths: [], data: null, dups: false, dayFilter: null, dailyView: 'cal', drawerFilter: null,
  insights: null, selected: new Map(), lastChkIdx: -1
};
let busy = false;
let loadSeq = 0;


function openKbdModal() {
  const m = $('#kbdModal'), kv = $('#statusKv');
  if (!m) return;
  if (kv) {
    const sb = (state.data && state.data.sidebar_badges) || {};
    kv.innerHTML = `行情更新：<b>${esc(sb.data_updated || '—')}</b><br>已导入月份：<b>${(state.allMonths || []).length} 个月</b><br>本地每日备份：<b>%LOCALAPPDATA%\\FinanceModel\\backups</b>（保留最近 14 天）`;
  }
  m.hidden = false;
}

/* ---------- 工具 ---------- */
const isBankPlat = p => p === '银行卡' || p === '建设银行';

const _booksMoney = n => (typeof fmtMoney2 === 'function' ? fmtMoney2(n) : ((Math.round(Number(n) * 100) / 100 < 0 ? '-' : '') + '¥' + Math.abs(Math.round(Number(n) * 100) / 100).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })));
const money = n => _booksMoney(n);
const money0 = n => (typeof fmtMoney0 === 'function' ? fmtMoney0(n) : ((Math.round(Number(n)) < 0 ? '-' : '') + '¥' + Math.abs(Math.round(Number(n))).toLocaleString('zh-CN')));
const compact = n => (typeof fmtMoneyCompact === 'function' ? fmtMoneyCompact(n) : (() => {
  const v = Math.abs(n);
  if (v >= 10000) return (n / 10000).toFixed(1).replace(/\.0$/, '') + '万';
  if (v >= 1000) return Math.round(n).toLocaleString('zh-CN');
  return String(Math.round(n * 100) / 100);
})());
const monthLabel = m => m ? `${m.slice(0,4)}年${Number(m.slice(5))}月` : '';
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const isRangeMode = () => Boolean(state.data && state.data.is_range);
const rangeText = () => isRangeMode()
  ? `${monthLabel(state.data.range_start)} ~ ${monthLabel(state.data.range_end)}`
  : monthLabel(state.month);
const fmtDate = s => {
  if (!s) return '';
  if (isRangeMode() && state.data.range_start.slice(0, 4) !== state.data.range_end.slice(0, 4)) return s.slice(2);
  return s.slice(5);
};



function svgEl(tag, attrs) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const k in attrs) el.setAttribute(k, attrs[k]);
  return el;
}

function barPath(x, y, w, h, r) {
  r = Math.min(r, w, h / 2);
  return `M${x},${y} h${w - r} a${r},${r} 0 0 1 ${r},${r} v${h - 2*r} a${r},${r} 0 0 1 ${-r},${r} h${-(w - r)} z`;
}

/* ---------- 取数 ---------- */
const apiCache = new Map();
async function fetchCachedJson(url) {
  if (apiCache.has(url)) return apiCache.get(url);
  const res = await fetch(url);
  const d = await res.json();
  if (d && d.ok) apiCache.set(url, d);
  return d;
}

function clearSelection() {
  state.selected.clear();
  state.lastChkIdx = -1;
  const sa = $('#selAll');
  if (sa) sa.checked = false;
  document.querySelectorAll('#txnBody .row-chk').forEach(c => { c.checked = false; });
  if (typeof syncBulkBar === 'function') syncBulkBar();
}

async function load(month) {
  const seq = ++loadSeq;
  try {
    if (month && month !== state.month) state.dayFilter = null;
    const url = '/api/books/summary' + (month ? `?month=${encodeURIComponent(month)}` : '') + (state.dups ? `${month ? '&' : '?'}dups=1` : '');
    const data = await fetchCachedJson(url);
    if (seq !== loadSeq) return;
    if (!data.ok) throw new Error(data.err || '加载失败');
    if (data.is_empty && month && Array.isArray(data.months) && data.months.length > 0) {
      await load(data.months[data.months.length - 1]);
      return;
    }
    state.data = data;
    state.month = data.month;
    state.allMonths = data.months || [];
    state.rangeStart = data.month;
    state.rangeEnd = data.month;
    clearSelection();
    renderAll();
  } catch (e) {
    if (seq === loadSeq) toast('加载失败：' + e.message);
  }
}

async function loadRange(start, end) {
  let s = start, e = end;
  if (s && e && s > e) { [s, e] = [e, s]; }
  const picked = state.allMonths.filter(m => (!s || m >= s) && (!e || m <= e));
  if (picked.length <= 1) {
    await load(picked[0] || e || s);
    return;
  }
  const seq = ++loadSeq;
  state.dayFilter = null;
  try {
    const qDup = state.dups ? '&dups=1' : '';
    const d = await fetchCachedJson(`/api/books/range?start=${encodeURIComponent(picked[0])}&end=${encodeURIComponent(picked[picked.length - 1])}${qDup}`);
    if (seq !== loadSeq) return;
    if (!d.ok) throw new Error(d.err || '加载失败');
    state.data = d;
    state.month = d.month;
    state.allMonths = d.months || state.allMonths;
    state.rangeStart = d.range_start || picked[0];
    state.rangeEnd = d.range_end || picked[picked.length - 1];
    clearSelection();
    renderAll();
  } catch (err) {
    if (seq === loadSeq) toast('加载失败：' + err.message);
  }
}

async function reloadCurrent() {
  if (state.preset !== 'single' && state.rangeStart && state.rangeEnd && state.rangeStart !== state.rangeEnd) {
    await loadRange(state.rangeStart, state.rangeEnd);
  } else {
    await load(state.month);
  }
}

async function reloadAfterImport(touchedMonths) {
  apiCache.clear();
  const touched = Array.isArray(touchedMonths) ? touchedMonths.filter(Boolean).sort() : [];
  if (state.preset !== 'single') {
    const probe = await fetchCachedJson('/api/books/summary' + (state.dups ? '?dups=1' : ''));
    const ms = (probe && probe.months) || state.allMonths || [];
    state.allMonths = ms;
    if (!ms.length) { await load(); return; }
    if (state.preset === 'all') { await loadRange(ms[0], ms[ms.length - 1]); return; }
    if (state.preset === 'custom') { await loadRange(state.rangeStart || ms[0], state.rangeEnd || ms[ms.length - 1]); return; }
    const n = Number(state.preset) || 3;
    await loadRange(ms[Math.max(0, ms.length - n)], ms[ms.length - 1]);
    return;
  }
  const targetMonth = touched.length
    ? (state.month && touched.includes(state.month) ? state.month : touched[touched.length - 1])
    : undefined;
  await load(targetMonth);
}

function renderSidebarBadges(sb) {
  if (!sb) return;
  const ib = $('#navInvestBadge');
  if (ib) {
    const b = formatInvestBadge(sb);
    ib.hidden = b.n <= 0;
    if (b.n > 0) {
      ib.textContent = b.text;
      ib.classList.toggle('alert', b.alert);
      ib.title = b.title;
    }
  }
  const bb = $('#navBooksBadge');
  if (bb) {
    const unconf = sb.books_unconfirmed || 0;
    const unreimb = sb.books_unreviewed_reimb || 0;
    const n = unconf + unreimb;
    bb.hidden = n <= 0;
    if (n > 0) {
      bb.textContent = n;
      bb.title = [(unconf ? `${unconf} 笔银行卡转出未核对` : ''), (unreimb ? `${unreimb} 笔公司入账待确认报销/奖金` : '')].filter(Boolean).join(' · ');
    }
  }
  const ss = $('#sideStatus');
  if (ss) {
    const dot = ss.querySelector('.status-dot'), txt = ss.querySelector('span');
    dot.className = 'status-dot ' + (sb.data_status || 'stale');
    txt.textContent = sb.data_status === 'fresh' ? '今日已更新' : (sb.data_updated ? sb.data_updated.slice(5, 16) : '离线');
  }
}

function renderAll() {
  const d = state.data;
  if (d.currency && document.documentElement && document.documentElement.setAttribute) {
    document.documentElement.setAttribute('data-currency', d.currency);
  }
  if (typeof applyCurrencyUnits === 'function') applyCurrencyUnits();
  const unitTxt = typeof curUnit === 'function' ? curUnit() : '元';
  renderSidebarBadges(d.sidebar_badges);
  const empty = d.is_empty || !d.months.length;
  $('#meta').textContent = empty
    ? `暂无已导入账单 · 金额单位：${unitTxt}`
    : (isRangeMode()
      ? `数据区间 ${rangeText()}（${d.range_months} 个月） · ${d.months.length} 个月已导入 · 金额单位：${unitTxt}`
      : `数据月份 ${monthLabel(d.month)} · ${d.months.length} 个月已导入 · 金额单位：${unitTxt}`);
  fillMonthSelect(d.months, d.month);

  $('#emptyState').hidden = !empty;
  $('#kpis').hidden = empty;
  $('#chartsTop').hidden = empty;
  $('#chartsBottom').hidden = empty;
  $('#investCard').hidden = empty;
  $('#listCard').hidden = empty;
  if (empty) {
    ['#transferNotice', '#reimbNotice', '#invReconcileNotice', '#insightsBar', '#undoImportBtn'].forEach(sel => {
      const el = $(sel);
      if (el) el.hidden = true;
    });
    return;
  }

  renderKpis(d);
  renderCategoryBars(d);
  renderMerchants(d);
  renderDaily(d);
  renderTrend(d);
  renderCategoryFilter(d);
  renderTransferNotice(d);
  renderReimbNotice(d);
  renderInvestment(d);
  renderTable();
  loadInsights();
  const ub = $('#undoImportBtn');
  state.lastBatch = d.last_import_batch || null;
  if (ub) {
    if (state.lastBatch && state.lastBatch.count > 0) {
      ub.hidden = false;
      ub.title = `撤销最近一次导入（${state.lastBatch.at || ''}，共 ${state.lastBatch.count} 笔）`;
    } else {
      ub.hidden = true;
    }
  }
  if (typeof window._syncSegmented === 'function') requestAnimationFrame(window._syncSegmented);
}

async function loadInsights() {
  const bar = $('#insightsBar');
  if (!bar) return;
  try {
    const res = await fetch('/api/books/insights');
    const ins = await res.json();
    if (!ins || !ins.ok) return;
    state.insights = ins;
    renderInsightsBar(ins);
  } catch (e) {}
}

function renderInsightsBar(ins) {
  const bar = $('#insightsBar');
  if (!bar || !ins) return;
  const cov = ins.coverage || {total_slots: 0, covered_slots: 0, missing_items: []};
  const rec = ins.recurring || {items: [], monthly_total: 0, dismissed_count: 0};
  const missN = (cov.missing_items || []).length;
  const alertN = (rec.items || []).filter(x => x.price_alert).length;
  bar.hidden = !cov.total_slots && !(rec.items || []).length;
  bar.innerHTML =
    `<button type="button" class="ins-pill ${missN > 0 ? 'warn' : ''}" id="covPill"><i class="ins-dot"></i><span>账单覆盖</span><b>${missN > 0 ? `缺 ${missN} 份` : `${cov.covered_slots}/${cov.total_slots} 完整`}</b></button>` +
    `<button type="button" class="ins-pill ${alertN > 0 ? 'warn' : ''}" id="recPill"><i class="ins-dot"></i><span>固定支出</span><b>${rec.items.length} 项 · ${money0(rec.monthly_total)}/月${alertN > 0 ? ` · ${alertN} 涨价` : ''}</b></button>`;
  const cp = $('#covPill'), rp = $('#recPill');
  if (cp) cp.addEventListener('click', openCoverageDrawer);
  if (rp) rp.addEventListener('click', openRecurringDrawer);
}

function openCoverageDrawer() {
  const cov = (state.insights && state.insights.coverage) || {months: [], channels: []};
  const chs = cov.channels || [];
  $('#drawerTitle').textContent = '3 渠道账单覆盖矩阵（近 12 月）';
  $('#drawerInfo').textContent = `已覆盖 ${cov.covered_slots || 0}/${cov.total_slots || 0} 个渠道月 · 0 笔表示该月未导入或无流水`;
  const head = `<tr><th>月份</th>${chs.map(c => `<th>${esc(c)}</th>`).join('')}</tr>`;
  const rows = (cov.months || []).slice().reverse().map(r =>
    `<tr><td>${esc(r.month)}</td>${chs.map(c => {
      const cnt = (r.counts && r.counts[c]) || 0;
      return cnt > 0 ? `<td class="cov-ok">${cnt} 笔</td>` : `<td class="cov-miss">缺</td>`;
    }).join('')}</tr>`
  ).join('');
  $('#drawerBody').innerHTML = `<table class="cov-tbl"><thead>${head}</thead><tbody>${rows}</tbody></table>`;
  $('#drawer').classList.add('open');
  $('#drawer').setAttribute('aria-hidden', 'false');
  $('#drawerMask').classList.add('open');
}

function openRecurringDrawer() {
  const rec = (state.insights && state.insights.recurring) || {items: [], monthly_total: 0, annual_total: 0, dismissed_count: 0};
  $('#drawerTitle').textContent = '固定支出 / 订阅雷达';
  $('#drawerInfo').textContent = `共 ${rec.items.length} 项 · 约 ${money0(rec.monthly_total)}/月（年化 ${money0(rec.annual_total)}）` + (rec.dismissed_count ? ` · 已忽略 ${rec.dismissed_count} 项` : '');
  const listHtml = (rec.items || []).map(it => {
    const pTag = it.price_alert && it.price_change_pct != null
      ? `<span class="recur-tag">${it.price_change_pct > 0 ? '+' : ''}${it.price_change_pct}%</span>`
      : '';
    return `<div class="recur-item">
      <div class="rm"><b>${esc(it.merchant)}${pTag}</b><span>${esc(it.category)} · 已出现 ${it.months_count} 个月 · 约每月 ${it.typical_day} 日 · 最近 ${esc(it.latest_date)}</span></div>
      <div class="ra"><div>${money0(it.latest_amount)}/月</div><button type="button" class="btn-mini rec-dismiss" data-key="${esc(it.key)}">忽略</button></div>
    </div>`;
  }).join('') || '<p class="note">暂未检测到稳定周期性支出</p>';
  const restoreBtn = rec.dismissed_count > 0 ? `<p style="margin-top:12px"><button type="button" class="btn-mini" id="recRestore">恢复已忽略的 ${rec.dismissed_count} 项</button></p>` : '';
  $('#drawerBody').innerHTML = `<div class="recur-list">${listHtml}</div>${restoreBtn}`;
  $('#drawerBody').querySelectorAll('.rec-dismiss').forEach(btn => {
    btn.addEventListener('click', async () => {
      try {
        const res = await fetch('/api/books/recurring_dismiss', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({key: btn.dataset.key}),
        });
        const out = await res.json();
        if (!out.ok) throw new Error(out.err || '失败');
        toast('已忽略该固定支出提醒');
        await loadInsights();
        openRecurringDrawer();
      } catch (e) { toast('操作失败：' + e.message); }
    });
  });
  const rb = $('#recRestore');
  if (rb) rb.addEventListener('click', async () => {
    try {
      await fetch('/api/books/recurring_dismiss', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({restore: true}),
      });
      toast('已恢复全部固定支出提醒');
      await loadInsights();
      openRecurringDrawer();
    } catch (e) { toast('操作失败：' + e.message); }
  });
  $('#drawer').classList.add('open');
  $('#drawer').setAttribute('aria-hidden', 'false');
  $('#drawerMask').classList.add('open');
}

function renderInvestment(d) {
  const inv = d.investment || {};
  const card = $('#investCard');
  if (!inv.count) { card.hidden = true; return; }
  card.hidden = false;
  const rec = d.reconcile_alert;
  let recEl = $('#invReconcileNotice');
  if (!recEl) {
    recEl = document.createElement('div');
    recEl.id = 'invReconcileNotice';
    recEl.className = 'notice';
    card.insertBefore(recEl, card.querySelector('details'));
  }
  if (rec && rec.alert && rec.message) {
    recEl.hidden = false;
    recEl.innerHTML = `<span>${esc(rec.message)}</span><button type="button" class="btn-mini" id="invRecDismissBtn" title="关闭本月对账提醒，下个新账单月若再有偏差仍会提示" style="margin-left:auto;flex:none">忽略本月</button>`;
    const dBtn = recEl.querySelector('#invRecDismissBtn');
    if (dBtn) {
      dBtn.addEventListener('click', async () => {
        dBtn.disabled = true;
        try {
          const res = await fetch('/api/reconcile/dismiss', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ month: rec.month || '' }),
          });
          const out = await res.json();
          if (!res.ok || !out.ok) throw new Error((out && out.err) || '操作失败');
          recEl.hidden = true;
          if (typeof apiCache !== 'undefined' && apiCache.clear) apiCache.clear();
          toast('已忽略本月对账提醒');
        } catch (err) {
          dBtn.disabled = false;
          toast('操作失败：' + (err.message || err));
        }
      });
    }
  } else {
    recEl.hidden = true;
  }
  $('#invBuyLbl').textContent = isRangeMode() ? '区间买入' : '本月买入';
  $('#invBuy').textContent = money0(inv.buy || 0);
  $('#invSell').textContent = money0(inv.sell || 0);
  $('#invIncome').textContent = money0(inv.income || 0);
  $('#invInternal').textContent = money0(inv.internal || 0);
  $('#invCount').textContent = `${inv.count} 笔`;
  const kinds = {buy: '买入', sell: '赎回/卖出', income: '收益/分红', internal: '余额转入', other: '其他'};
  const rows = (inv.items || []).map(t => {
    const sign = t.kind === 'buy' ? '−' : (t.kind === 'sell' || t.kind === 'income' ? '+' : '');
    const cls = t.kind === 'buy' ? 'amt-out' : (t.kind === 'internal' ? '' : 'amt-in');
    const bVal = t.base_amount != null ? Number(t.base_amount) : Number(t.amount || 0);
    const isFx = t.currency && t.currency !== curCode();
    const origSub = isFx ? `<small class="orig-cur-sub">${esc(t.currency)} ${fmtMoney2(t.amount, t.currency)}</small>` : '';
    return `<tr>
      <td class="date">${esc(fmtDate(t.date))}</td>
      <td><span class="chip">${kinds[t.kind] || '其他'}</span></td>
      <td class="merchant" data-no-i18n title="${esc(t.merchant)}"><span class="m-txt">${esc(t.merchant)}</span></td>
      <td class="desc" data-no-i18n title="${esc(t.desc)}">${esc(t.desc)}</td>
      <td class="plat">${esc(t.platform)}</td>
      <td class="num ${cls}">${sign}${money(bVal)}${origSub}</td>
    </tr>`;
  }).join('');
  $('#invList').innerHTML = `<table><thead><tr><th style="width:64px">日期</th><th style="width:88px">类型</th><th>产品 / 商家</th><th>说明</th><th style="width:80px">平台</th><th class="num" style="width:96px">金额</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function renderTransferNotice(d) {
  const box = $('#transferNotice');
  const un = d.unconfirmed || [];
  if (!un.length) { box.hidden = true; return; }
  const total = un.reduce((s, t) => s + (t.base_amount != null ? Number(t.base_amount) : Number(t.amount || 0)), 0);
  box.hidden = false;
  box.innerHTML = `<span class="n-txt">有 <b>${un.length} 笔</b>银行转出（合计 ${money(total)}）未计入支出，可能是房租、转给个人或充值。</span> <button id="showTransfers">查看并分类</button>`;
  $('#showTransfers').addEventListener('click', showTransfers);
}

function renderReimbNotice(d) {
  const box = $('#reimbNotice');
  if (!box) return;
  const un = d.unreviewed_reimb || [];
  if (!un.length) { box.hidden = true; return; }
  const total = un.reduce((s, t) => s + (t.base_amount != null ? Number(t.base_amount) : Number(t.amount || 0)), 0);
  box.hidden = false;
  box.innerHTML = `<span class="n-txt">有 <b>${un.length} 笔</b>银行卡「其他款项」（合计 ${money(total)}）待确认入账类型（如奖金或报销）。</span> <button id="showReimbs">去确认</button>`;
  $('#showReimbs').addEventListener('click', () => {
    openDrawer({title: '银行卡入账类型确认', platform: '银行卡', type: 'income', raw_cat: '其他款项', onlyUnreviewedReimb: true});
  });
}

function showTransfers() {
  $('#typeFilter').value = 'all';
  $('#platFilter').value = '银行卡';
  $('#catFilter').value = '内部划转';
  renderTable();
  openDrawer({title: '银行转出未计入', platform: '银行卡', type: 'transfer', raw_cat: '充值'});
}

function fillMonthSelect(months, current) {
  const sel = $('#monthSel');
  sel.innerHTML = months.map(m => `<option value="${m}" ${m === current ? 'selected' : ''}>${monthLabel(m)}</option>`).join('');
  const sSel = $('#startMonthSel'), eSel = $('#endMonthSel');
  const sCur = state.rangeStart || months[0] || current;
  const eCur = state.rangeEnd || current || months[months.length - 1];
  sSel.innerHTML = months.map(m => `<option value="${m}" ${m === sCur ? 'selected' : ''}>${monthLabel(m)}</option>`).join('');
  eSel.innerHTML = months.map(m => `<option value="${m}" ${m === eCur ? 'selected' : ''}>${monthLabel(m)}</option>`).join('');
  const single = state.preset === 'single';
  sel.hidden = !single;
  $('#rangeBox').hidden = single;
  document.querySelectorAll('#rangeSeg button').forEach(b => b.classList.toggle('on', b.dataset.p === state.preset));
}

function renderKpis(d) {
  const t = d.totals;
  const rng = isRangeMode();
  const reimb = t.reimbursement || 0;
  const repayOff = t.repay_offset || 0;
  const repayOffTxt = repayOff > 0 ? ` · 代付回款 ${money0(repayOff)}` : '';
  $('#kIncomeLbl').textContent = rng ? '区间收入' : '本月收入';
  $('#kBalanceLbl').textContent = rng ? '区间结余' : '本月结余';
  $('#kIncome').textContent = money0(t.income);
  const incSub = d.income_categories.map(x => `${x.name} ${money0(x.amount)}`).join(' · ') || '—';
  $('#kIncomeSub').textContent = reimb > 0 ? `${incSub} · 差旅报销 ${money0(reimb)}` : incSub;
  if (rng && reimb > 0) {
    $('#kExpenseLbl').textContent = '区间净消费';
    $('#kExpense').textContent = money0(t.expense_net_reimb);
    $('#kExpenseSub').textContent = `账面 ${money0(t.expense)} − 报销 ${money0(reimb)} · 退款 ${money0(t.refund)}${repayOffTxt}`;
    const netDaily = (d.daily && d.daily.length) ? (t.expense_net_reimb / d.daily.length) : t.daily_avg;
    $('#kDaily').textContent = money0(netDaily);
    $('#kDailySub').textContent = d.range_months
      ? `月均 ${money0(t.expense_net_reimb / d.range_months)}（账面 ${money0(t.expense / d.range_months)}）· 共 ${t.count} 笔消费`
      : `共 ${t.count} 笔消费`;
  } else {
    $('#kExpenseLbl').textContent = rng ? '区间支出' : (reimb > 0 ? '本月账面支出' : '本月支出');
    $('#kExpense').textContent = money0(t.expense);
    $('#kExpenseSub').textContent = `毛支出 ${money0(t.expense_gross)} · 退款 ${money0(t.refund)}${repayOffTxt}`
      + (reimb > 0 ? ` · 当月报销入账 ${money0(reimb)}` : '')
      + (!rng && d.compare && d.compare.baseline_months >= 3 && d.compare.delta_pct != null
          ? ` · 较近${d.compare.baseline_months}月均 ${d.compare.delta_pct >= 0 ? '+' : ''}${d.compare.delta_pct}%`
          : '');
    $('#kDaily').textContent = money0(t.daily_avg);
    $('#kDailySub').textContent = rng && d.range_months
      ? `月均 ${money0(t.expense / d.range_months)} · 共 ${t.count} 笔消费`
      : `共 ${t.count} 笔消费`;
  }
  $('#kBalance').textContent = (t.balance > 0 ? '+' : '') + money0(t.balance);
  $('#kBalance').className = 'value ' + (t.balance >= 0 ? 'pos' : 'neg');
  $('#kBalanceSub').textContent = reimb > 0 ? `含报销入账后真实净结余` : `收入 − 支出（净额）`;
  const n = d.neutral || {};
  $('#listNote').textContent = `未计入收支：还款 ${money0(n['还款'] || 0)} · 内部划转 ${money0(n['内部划转'] || 0)}（投资已单独列示）`;
  ['#kIncome', '#kExpense', '#kBalance', '#kDaily'].forEach(sel => animKpi($(sel)));
}

function animKpi(el) {
  if (!el || typeof performance === 'undefined' || typeof requestAnimationFrame !== 'function') return;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const txt = (el.textContent || '').trim();
  const m = txt.match(/^([+\-−]?)\s*((?:HK|NT|S|A|C)?[$¥€£])([\d,]+)$/);
  if (!m) return;
  const target = parseInt(m[3].replace(/,/g, ''), 10);
  if (!target || isNaN(target)) return;
  if (el._raf) cancelAnimationFrame(el._raf);
  const sign = m[1] || '', sym = m[2], loc = (typeof isEn === 'function' && isEn()) ? 'en-US' : 'zh-CN';
  const start = Math.round(target * 0.84), t0 = performance.now(), dur = 420;
  const step = now => {
    const p = Math.min(1, (now - t0) / dur);
    const ease = p >= 1 ? 1 : 1 - Math.pow(2, -10 * p);
    el.textContent = `${sign}${sym}${Math.round(start + (target - start) * ease).toLocaleString(loc)}`;
    if (p < 1) el._raf = requestAnimationFrame(step);
    else { el.textContent = txt; el._raf = 0; }
  };
  el._raf = requestAnimationFrame(step);
}
