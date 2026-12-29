const _dataCur = (DATA && (DATA.currency || (DATA.rules && DATA.rules.preferences && DATA.rules.preferences.currency))) || 'CNY';
if (document.documentElement && document.documentElement.setAttribute) {
  document.documentElement.setAttribute('data-currency', _dataCur);
}
if (typeof applyCurrencyUnits === 'function') applyCurrencyUnits();
const _cs = () => (typeof curSym === 'function' ? curSym() : '¥');
const _cu = () => (typeof curUnit === 'function' ? curUnit() : '元');
const _cc = () => (typeof curCode === 'function' ? curCode() : 'CNY');
const _f0 = (n, code) => (typeof fmtMoney0 === 'function' ? fmtMoney0(n, code) : ('¥' + Math.round(Number(n) || 0).toLocaleString('zh-CN')));
const _f2 = (n, code) => (typeof fmtMoney2 === 'function' ? fmtMoney2(n, code) : ('¥' + (Math.round((Number(n) || 0) * 100) / 100).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })));
const _fc = n => (typeof fmtMoneyCompact === 'function' ? fmtMoneyCompact(n) : ((Number(n) || 0) / 1e4).toFixed(1) + '万');
const _curLoc = () => (typeof isEn === 'function' && isEn() ? 'en-US' : 'zh-CN');
const _curDec = () => (typeof curMeta === 'function' ? curMeta().decimals : 2);
const fmt = n => Math.round(Number(n) || 0).toLocaleString(_curLoc());
const fmt2 = n => {
  const d = _curDec();
  const f = Math.pow(10, d);
  return (Math.round((Number(n) || 0) * f) / f).toLocaleString(_curLoc(), { minimumFractionDigits: d, maximumFractionDigits: d });
};
const pct = (a,b) => (b > 0 && Number.isFinite(a / b)) ? (a / b * 100) : 0;

function openKbdModal(){
  const m = document.getElementById('kbdModal');
  const kv = document.getElementById('statusKv');
  if(!m) return;
  if(kv){
    const upd = (DATA.market && DATA.market.updated) || '未知';
    const pnlD = (DATA.hero && DATA.hero.daily_pnl_date) || '—';
    kv.innerHTML = `行情更新：<b>${esc(upd)}</b><br>最新净值日：<b>${esc(pnlD)}</b><br>本地每日备份：<b>%LOCALAPPDATA%\\FinanceModel\\backups</b>（保留最近 14 天）`;
  }
  m.hidden = false;
}


/* ---- sidebar badges & status ---- */
function renderSidebarBadgesDash(){
  const sb = DATA.sidebar_badges || {};
  const ib = document.getElementById('navInvestBadge');
  if(ib){
    const ov = (DATA.rules || {}).overseas || {};
    const enabledRadars = Array.isArray(ov.radars) ? ov.radars : (ov.enable_sp500_radar ? ['sp500'] : []);
    const spOpen = enabledRadars.length > 0 && !!(sb.sp500_open || (DATA.qdii_radars || []).some(r => r && r.open && enabledRadars.includes(r.id)));
    const b = formatInvestBadge(sb, spOpen);
    ib.hidden = b.n <= 0;
    if(b.n > 0){
      ib.textContent = b.text;
      ib.classList.toggle('alert', b.alert);
      ib.title = b.title;
    }
  }
  const bb = document.getElementById('navBooksBadge');
  if(bb){
    const unconf = sb.books_unconfirmed || 0;
    const unreimb = sb.books_unreviewed_reimb || 0;
    const n = unconf + unreimb;
    bb.hidden = n <= 0;
    if(n > 0){
      bb.textContent=n;
      bb.title=[(unconf?`${unconf} 笔银行卡转出未核对`:''), (unreimb?`${unreimb} 笔公司入账待确认报销/奖金`:'')].filter(Boolean).join(' · ');
    }
  }
  const ss = document.getElementById('sideStatus');
  if(ss){
    const dot = ss.querySelector('.status-dot'), txt = ss.querySelector('span');
    dot.className = 'status-dot ' + (sb.data_status||'stale');
    txt.textContent = sb.data_status==='fresh' ? '今日已更新' : (sb.data_updated ? sb.data_updated.slice(5,16) : '离线');
    ss.title = sb.data_updated ? '数据更新时间 ' + sb.data_updated : '暂无更新记录';
  }
}
renderSidebarBadgesDash();

const DEFAULT_PREFS = {
  goal_mode: 'none',
  custom_goal_name: '储蓄目标',
  custom_goal_amount: 500000,
  modules: {
    action_plan: true,
    rebalance_hint: true,
    valuation_ref: false,
    badges: false,
    projection: false,
    post_fi: false,
    scenarios: false,
    stress_test: false,
    strategy_notes: false,
  },
  strategy_memo: '',
};
let _rawPrefs = ((DATA.rules || {}).preferences) || {};
let PREFS = {
  goal_mode: ['none', 'custom', 'fire'].includes(_rawPrefs.goal_mode) ? _rawPrefs.goal_mode : 'none',
  custom_goal_name: String(_rawPrefs.custom_goal_name || DEFAULT_PREFS.custom_goal_name),
  custom_goal_amount: Number(_rawPrefs.custom_goal_amount != null ? _rawPrefs.custom_goal_amount : DEFAULT_PREFS.custom_goal_amount) || 0,
  modules: Object.assign({}, DEFAULT_PREFS.modules, (_rawPrefs.modules && typeof _rawPrefs.modules === 'object') ? _rawPrefs.modules : {}),
  strategy_memo: String(_rawPrefs.strategy_memo || ''),
};
let MODS = PREFS.modules;

function isModuleVisible(sec){
  const m = sec.getAttribute && sec.getAttribute('data-mod');
  return !m || Boolean(MODS[m]);
}

function hasVisiblePlanModules(){
  const secs = [...document.querySelectorAll('.grid > section[data-sec="plan"]')];
  return secs.some(isModuleVisible);
}

/* ---- view tabs (persistent) ---- */
const VIEW_KEY = 'fplan-view';
function applyViewTab(v){
  const hasPlan = hasVisiblePlanModules();
  const planBtn = document.querySelector('#viewTabs button[data-v="plan"]');
  if(planBtn) planBtn.hidden = !hasPlan;
  let valid = ['all','overview','cashflow','plan'].includes(v) ? v : 'all';
  if(valid === 'plan' && !hasPlan) valid = 'all';
  document.querySelectorAll('#viewTabs button').forEach(x => x.classList.toggle('on', x.dataset.v === valid));
  document.querySelectorAll('.grid > section[data-sec]').forEach(sec => {
    const modOk = isModuleVisible(sec);
    sec.style.display = (modOk && (valid === 'all' || sec.dataset.sec === valid)) ? '' : 'none';
  });
}
document.getElementById('viewTabs').addEventListener('click', e => {
  const b = e.target.closest('button[data-v]');
  if(!b) return;
  const v = b.dataset.v;
  try{ localStorage.setItem(VIEW_KEY, v); }catch(err){}
  applyViewTab(v);
});
try{
  const savedView = localStorage.getItem(VIEW_KEY);
  applyViewTab(savedView || 'all');
}catch(err){
  applyViewTab('all');
}

/* ---- data is edited via CLI; page is read-only ---- */

/* ---- header ---- */
function renderHeaderMeta(){
  const metaEl = document.getElementById('meta');
  if(!metaEl) return;
  const _meta = DATA.meta || {};
  metaEl.textContent = `数据截至 ${_meta.as_of || '—'} · ${_meta.version || '本地模式'} · 金额单位：${_cu()}`;
  const s = DATA.market && DATA.market.updated;
  if(!s) return;
  const t = new Date(s.replace(' ', 'T'));
  if(isNaN(t)) return;
  const days = Math.floor((Date.now() - t) / 86400000);
  if(days > 35){
    metaEl.insertAdjacentHTML('beforeend',
      ` · <span class="stale">⚠ 行情已 ${days} 天未更新，请点击「刷新行情」更新</span>`);
  }
}
renderHeaderMeta();

/* ---- hero ---- */
let h = DATA.hero;
let RULES = DATA.rules || {};
let TGT = RULES.targets || {};
let PAR = RULES.params || {};
let ASSET_TOTAL = DATA.assets.reduce((s,a)=>s+a.value,0);
let NET_WORTH = ASSET_TOTAL - (h.debt||0);
function syncDashRefs(){
  h = DATA.hero || {};
  RULES = DATA.rules || {};
  TGT = RULES.targets || {};
  PAR = RULES.params || {};
  _rawPrefs = (RULES.preferences) || {};
  PREFS = {
    goal_mode: ['none', 'custom', 'fire'].includes(_rawPrefs.goal_mode) ? _rawPrefs.goal_mode : 'none',
    custom_goal_name: String(_rawPrefs.custom_goal_name || DEFAULT_PREFS.custom_goal_name),
    custom_goal_amount: Number(_rawPrefs.custom_goal_amount != null ? _rawPrefs.custom_goal_amount : DEFAULT_PREFS.custom_goal_amount) || 0,
    modules: Object.assign({}, DEFAULT_PREFS.modules, (_rawPrefs.modules && typeof _rawPrefs.modules === 'object') ? _rawPrefs.modules : {}),
    strategy_memo: String(_rawPrefs.strategy_memo || ''),
  };
  MODS = PREFS.modules;
  ASSET_TOTAL = (DATA.assets || []).reduce((s,a)=>s+(Number(a.value)||0),0);
  NET_WORTH = ASSET_TOTAL - (h.debt||0);
}
const assetCat = a => {
  const cat = String((a && a.category) || '').trim().toLowerCase();
  if(['equity','bond','cash','gold','other'].includes(cat)) return cat;
  const k = String((a && a.key) || '').trim().toLowerCase();
  const n = String((a && a.name) || '').trim();
  if(['hs300','dividend','overseas','equity'].includes(k) || n === '沪深300' || n === '中证红利') return 'equity';
  if(k === 'bond' || n === '债券基金') return 'bond';
  if(k === 'cash' || ['现金/余额宝','现金/货币基金','现金/应急金'].includes(n)) return 'cash';
  return 'other';
};
const POS = k => DATA.assets.filter(x => x.key === k).reduce((s, x) => s + (x.value || 0), 0);
function computeEquityPct(assets){
  const list = Array.isArray(assets) ? assets : [];
  const eq = list.filter(x => assetCat(x) === 'equity').reduce((s, x) => s + (Number(x.value) || 0), 0);
  if(TGT.allocation && typeof TGT.allocation === 'object' && Object.keys(TGT.allocation).length){
    const tot = list.reduce((s, x) => s + (Number(x.value) || 0), 0);
    return tot > 0 ? +(eq / tot * 100).toFixed(1) : null;
  }
  const bd = list.filter(x => assetCat(x) === 'bond').reduce((s, x) => s + (Number(x.value) || 0), 0);
  return eq + bd ? +(eq / (eq + bd) * 100).toFixed(1) : null;
}
const EQUITY_PCT = (() => {
  const v = computeEquityPct(DATA.assets || []);
  return v != null ? v : ((DATA.signal && DATA.signal.equity_pct != null) ? DATA.signal.equity_pct : 60);
})();
const INVEST_TOTAL = DATA.assets.filter(a => assetCat(a) !== 'cash').reduce((s,a)=>s+a.value,0);
const FI_BASE = INVEST_TOTAL;  // FI 不含现金/应急金与负债
document.getElementById('netWorth').textContent = fmt2(NET_WORTH);
const pill = document.getElementById('pnlPill');
if(pill && h.daily_pnl != null && h.daily_pnl_date){
  const sign = h.daily_pnl >= 0 ? '+' : '-';
  const pend = (h.daily_pnl_pending || []).map(x => `${x.name}(${(x.nav_date||'').slice(5)})`).join('、');
  pill.textContent = `昨日 ${sign}${_f2(Math.abs(h.daily_pnl))} (${h.daily_pnl_date.slice(5)})`;
  pill.className = 'pnl-pill ' + (h.daily_pnl >= 0 ? 'up' : 'down');
  if(pend) pill.title = '未出净值：' + pend;
  pill.hidden = false;
}
document.getElementById('heroSub').textContent =
  `目标 ${_f0(h.fi_target)}（今日购买力${h.fi_target_nominal?`，名义约 ${_f0(h.fi_target_nominal)}`:''}）`;
const fiBase = FI_BASE;
const fiRatio = h.fi_target > 0 ? fiBase / h.fi_target : 0;
document.getElementById('fiFill').style.width = Math.min(100, fiRatio*100).toFixed(1) + '%';
document.getElementById('fiPct').textContent = `FI 进度 ${(fiRatio*100).toFixed(1)}%`;
document.getElementById('fiTarget').textContent = `目标 ${_f0(h.fi_target)}`;
const _m1 = (DATA.milestones || [])[0];
if(_m1 && h.fi_target > 0){
  const mt = document.getElementById('mt1');
  mt.style.left = Math.min(100, _m1.target / h.fi_target * 100).toFixed(1) + '%';
  mt.title = `${_m1.name} · ${_f0(_m1.target)}`;
}

/* 按当前 FI 基数与投影收益率算到达年龄 */
function fiAge(target){
  const pr = DATA.projection;
  if(!pr || !target) return null;
  let b = FI_BASE;
  const repay = pr.repay_first_year || 0;
  for(let a = pr.start_age; a < pr.end_age; a++){
    const save = pr.annual_save - (a === pr.start_age ? repay : 0);
    b = (b + save) * (1 + pr.rate);
    if(b >= target) return a + 1;
  }
  return null;
}
const activeGoalTarget = () => PREFS.goal_mode === 'fire' ? (h.fi_target || 0) : (PREFS.goal_mode === 'custom' ? (PREFS.custom_goal_amount || 0) : 0);
const age35 = fiAge(h.fi_target), age40 = fiAge(h.fi_target_40);
const _pr = DATA.projection || {};
const yrsToFi = Math.max(1, (age35 || _pr.end_age || 55) - (_pr.start_age || 25));
const nomTargetDyn = h.fi_target ? Math.round(h.fi_target * Math.pow(1 + (h.inflation || 0.025), yrsToFi)) : h.fi_target_nominal;
const cutPct = Math.round(((RULES.fi && RULES.fi.dynamic_bad_year_cut != null) ? RULES.fi.dynamic_bad_year_cut : 0.1) * 100);
const ratPct = Math.round(((RULES.fi && RULES.fi.ratchet_ratio != null) ? RULES.fi.ratchet_ratio : 0.75) * 100);
const scenHintEl = document.getElementById('scenHint');
if(scenHintEl) scenHintEl.textContent = `实际年化（已扣 ${((h.inflation||0.025)*100).toFixed(1)}% 通胀）下到达目标的年龄`;
const memoViewEl = document.getElementById('strategyMemoView');
const rulesBoxEl = document.getElementById('strategyRulesBox');
if(PREFS.strategy_memo && PREFS.strategy_memo.trim()){
  if(memoViewEl){ memoViewEl.textContent = PREFS.strategy_memo.trim(); memoViewEl.hidden = false; }
  if(rulesBoxEl) rulesBoxEl.hidden = true;
} else {
  if(memoViewEl) memoViewEl.hidden = true;
  if(rulesBoxEl) rulesBoxEl.hidden = false;
}
document.getElementById('ruleGoal').textContent = PREFS.goal_mode === 'fire'
  ? (`${((RULES.fi && RULES.fi.primary_wr || 0.035)*100).toFixed(1)}% 主目标 ${_cs()}${_fc(h.fi_target)} / ${age35||'—'} 岁` +
     (h.medical_annual ? `（含预留医疗 ${_f0(h.medical_annual)}/年，今日购买力）` : '（今日购买力）') +
     (h.fi_target_40 ? `；${((RULES.fi && RULES.fi.dynamic_wr || 0.04)*100).toFixed(1)}% 动态提款（坏年削减 ${cutPct}%）${_cs()}${_fc(h.fi_target_40)} / ${age40||'—'} 岁` : '') +
     (nomTargetDyn ? `；名义等值约 ${_cs()}${_fc(nomTargetDyn)}` : ''))
  : (PREFS.goal_mode === 'custom'
     ? `${PREFS.custom_goal_name}：${_f0(PREFS.custom_goal_amount)}`
     : '未设定财务目标（可在「投资设置」切换为自定义目标或 FIRE 模式）');
if(TGT.allocation && typeof TGT.allocation === 'object'){
  const al = TGT.allocation;
  const parts = [['equity','权益'],['bond','债券'],['gold','黄金'],['cash','现金'],['other','其他']]
    .filter(([k]) => Number(al[k]) > 0)
    .map(([k,lbl]) => `${lbl} ${al[k]}%`);
  document.getElementById('ruleAlloc').textContent = parts.length ? parts.join(' / ') : '未设置目标配比';
} else if(TGT.equity_ratio != null){
  const eqPctTgt = Math.round(TGT.equity_ratio*100);
  document.getElementById('ruleAlloc').textContent = `目标权益 ${eqPctTgt}% / 债券 ${100 - eqPctTgt}%（可在「投资设置」细化 5 类资产配比）`;
}
const _baseEqM = (RULES.monthly && RULES.monthly.base_equity != null) ? RULES.monthly.base_equity : 0;
const _dcaDay = (DATA.dca && DATA.dca.day) || 1;
document.getElementById('ruleBuy').textContent =
  (_baseEqM > 0 ? `每月 ${_dcaDay} 日固定定投权益 ${_f0(_baseEqM)}` : `每月定投日：${_dcaDay} 日（可在「投资设置」维护金额）`) + `；额外收入约 ${ratPct}% 用于追加投资`;
document.getElementById('ruleSell').textContent =
  '可在上方「投资纪律」文本框写下你的止盈/退出规则（默认不启用自动择时）';
if(PAR.rebalance_band_pp != null){
  document.getElementById('ruleRebalance').textContent =
    PAR.rebalance_band_pp > 0 ? `当各类别偏离目标超过 ±${PAR.rebalance_band_pp}pp 时提示再平衡` : '已关闭偏离阈值提示';
}
const ruleCustomWrap = document.getElementById('ruleCustomWrap');
const ruleCustomEl = document.getElementById('ruleCustom');
if(ruleCustomWrap && ruleCustomEl){
  if(RULES.notes && String(RULES.notes).trim()){
    ruleCustomEl.textContent = String(RULES.notes).trim();
    ruleCustomWrap.hidden = false;
  } else {
    ruleCustomWrap.hidden = true;
  }
}
{
  const realR = DATA.projection.rate, infR = h.inflation || 0.025;
  const nomR = (1 + realR) * (1 + infR) - 1;
  document.getElementById('ruleExpect').textContent =
    `推演基准：实际年化 ${(realR*100).toFixed(1)}%（按 ${(infR*100).toFixed(1)}% 通胀折算名义 ${(nomR*100).toFixed(1)}%）`;
}

/* ---- KPI ---- */
const cf = DATA.cashflow;
const cfHintEl = document.getElementById('cfHint');
if(cfHintEl) cfHintEl.textContent = cf.label || '预算基线 · 年度';
const isActualCf = cf.source === 'actual_12m';
const incSubs = [];
if(isActualCf && DATA.cashflow_actual && DATA.cashflow_actual.reimb_allowance_total > 0){
  incSubs.push(`含补贴 ${_f0(DATA.cashflow_actual.reimb_allowance_total)}`);
}
if(isActualCf && cf.reimbursement > 0){
  incSubs.push('不含报销');
}
const kpis = [
  [isActualCf ? '年收入（实记）' : '年收入（到手）', cf.income, incSubs.join('，')],
  ['年个人消费', cf.spend, isActualCf ? [cf.reimbursement ? `报销 ${_f0(cf.reimbursement)}` : '', cf.repay_offset ? `回款 ${_f0(cf.repay_offset)}` : ''].filter(Boolean).join(' + ').replace(/^(.+)$/, '已对冲$1') : ''],
  ['年储蓄', cf.save, ''],
  ['储蓄率', null, (cf.income ? (cf.save/cf.income*100).toFixed(1) : '0.0') + '%']
];
document.getElementById('kpis').innerHTML = kpis.map(([l,v,s]) => `
  <div class="kpi">
    <div class="label">${l}</div>
    <div class="v">${v===null ? s : _f0(v)}</div>
    <div class="s">${v===null ? '占收入' : s}</div>
  </div>`).join('');

/* ---- allocation ---- */
const total = ASSET_TOTAL;
const slotColor = s => getComputedStyle(document.documentElement).getPropertyValue('--s'+s).trim();
const SLOT_ORDER = [1, 5, 3, 2, 6, 7, 4, 8];
function buildInvestSlotMap(invest, cash){
  const m = new Map();
  const used = new Set();
  const cIdx = cash ? ((Number(cash.slot || 8) - 1) % 8) + 1 : 8;
  if (cash && invest.length < SLOT_ORDER.length) used.add(cIdx);
  invest.forEach((a, i) => {
    const raw = Number(a.slot || 0);
    let idx = raw >= 1 ? ((raw - 1) % 8) + 1 : 0;
    if (!idx || used.has(idx)) {
      idx = SLOT_ORDER.find(s => !used.has(s)) || SLOT_ORDER[i % SLOT_ORDER.length];
    }
    used.add(idx);
    m.set(a, idx);
  });
  return { map: m, cashSlotIdx: cIdx };
}
let INVEST = DATA.assets.filter(a => assetCat(a) !== 'cash');
let CASH = DATA.assets.find(a => assetCat(a) === 'cash');
let _slotInfo = buildInvestSlotMap(INVEST, CASH);
let cashSlotIdx = _slotInfo.cashSlotIdx;
let investSlotMap = _slotInfo.map;
const getSlotIdx = it => investSlotMap.get(it) || (((Number(it.slot || 1) - 1) % 8) + 1);
function donutSVG(items, size=150){
  const rawSum = items.reduce((s,i)=>s+(Number(i.value)||0),0);
  const R=size/2-3, r=R*0.60, cx=size/2, cy=size/2;
  let paths='';
  if(rawSum > 0){
    let acc=0;
    paths=items.map((it, idx)=>{
      const v=Number(it.value)||0;
      if(v <= 0) return '';
      const a0=(acc/rawSum)*2*Math.PI-Math.PI/2;
      acc+=v;
      const a1=(acc/rawSum)*2*Math.PI-Math.PI/2;
      const sIdx = getSlotIdx(it);
      if(a1 - a0 >= Math.PI * 2 - 0.0005){
        const d = `M${cx.toFixed(2)},${(cy - R).toFixed(2)} A${R},${R} 0 1 1 ${cx.toFixed(2)},${(cy + R).toFixed(2)} A${R},${R} 0 1 1 ${cx.toFixed(2)},${(cy - R).toFixed(2)} Z ` +
                  `M${cx.toFixed(2)},${(cy - r).toFixed(2)} A${r},${r} 0 1 0 ${cx.toFixed(2)},${(cy + r).toFixed(2)} A${r},${r} 0 1 0 ${cx.toFixed(2)},${(cy - r).toFixed(2)} Z`;
        return `<path class="donut-slice" data-idx="${idx}" data-a0="${a0}" data-a1="${a1}" data-cx="${cx}" data-cy="${cy}" data-r-out="${R}" data-r-in="${r}" data-tip="${esc(it.name)} ${_f0(v)}（100.0%）" d="${d}" fill="var(--s${sIdx})" fill-rule="evenodd" stroke="none"></path>`;
      }
      const large=(a1-a0)>Math.PI?1:0;
      const pt=(rad,a)=>[cx+rad*Math.cos(a),cy+rad*Math.sin(a)];
      const [x1,y1]=pt(R,a0),[x2,y2]=pt(R,a1),[x3,y3]=pt(r,a1),[x4,y4]=pt(r,a0);
      return `<path class="donut-slice" data-idx="${idx}" data-a0="${a0}" data-a1="${a1}" data-cx="${cx}" data-cy="${cy}" data-r-out="${R}" data-r-in="${r}" data-tip="${esc(it.name)} ${_f0(v)}（${(v/rawSum*100).toFixed(1)}%）" d="M${x1.toFixed(2)},${y1.toFixed(2)} A${R},${R} 0 ${large} 1 ${x2.toFixed(2)},${y2.toFixed(2)} L${x3.toFixed(2)},${y3.toFixed(2)} A${r},${r} 0 ${large} 0 ${x4.toFixed(2)},${y4.toFixed(2)} Z" fill="var(--s${sIdx})" stroke="var(--surface)" stroke-width="2"></path>`;
    }).join('');
  }else{
    paths=`<circle cx="${cx}" cy="${cy}" r="${((R+r)/2).toFixed(2)}" fill="none" stroke="var(--track)" stroke-width="${(R-r).toFixed(2)}"/>`;
  }
  const center = `<text x="${cx}" y="${cy-3}" text-anchor="middle" font-size="10.5" fill="var(--ink2)">投资仓</text>
<text class="donut-val" x="${cx}" y="${cy+14}" text-anchor="middle" font-size="13.5" font-weight="600" fill="var(--ink)">${_f0(rawSum)}</text>`;
  return `<svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" style="flex:none">${paths}${center}</svg>`;
}
function renderHeroLive(){
  const hh = DATA.hero || {};
  const assets = DATA.assets || [];
  INVEST = assets.filter(a => assetCat(a) !== 'cash');
  CASH = assets.find(a => assetCat(a) === 'cash');
  _slotInfo = buildInvestSlotMap(INVEST, CASH);
  cashSlotIdx = _slotInfo.cashSlotIdx;
  investSlotMap = _slotInfo.map;
  const assetTotal = assets.reduce((s, a) => s + (Number(a.value) || 0), 0);
  const netWorth = assetTotal - (hh.debt || 0);
  const investTotal = INVEST.reduce((s, a) => s + (Number(a.value) || 0), 0);
  const nwEl = document.getElementById('netWorth');
  if(nwEl) nwEl.textContent = fmt2(netWorth);
  const pEl = document.getElementById('pnlPill');
  if(pEl){
    if(hh.daily_pnl != null && hh.daily_pnl_date){
      const sign = hh.daily_pnl >= 0 ? '+' : '-';
      const pend = (hh.daily_pnl_pending || []).map(x => `${x.name}(${(x.nav_date||'').slice(5)})`).join('、');
      pEl.textContent = `昨日 ${sign}${_f2(Math.abs(hh.daily_pnl))} (${hh.daily_pnl_date.slice(5)})`;
      pEl.className = 'pnl-pill ' + (hh.daily_pnl >= 0 ? 'up' : 'down');
      if(pend) pEl.title = '未出净值：' + pend;
      else pEl.removeAttribute('title');
      pEl.hidden = false;
    }else{
      pEl.hidden = true;
    }
  }
  const hsEl = document.getElementById('heroSub');
  const hhHint = document.getElementById('heroHint');
  const gpWrap = document.getElementById('goalProgressWrap');
  const mt = document.getElementById('mt1');
  const ms = document.getElementById('mileStrip');
  const gMode = PREFS.goal_mode;
  if(hhHint){
    hhHint.textContent = gMode === 'fire'
      ? 'FI 基数=投资仓（不含现金/应急金）'
      : (gMode === 'custom' ? `目标：${PREFS.custom_goal_name}` : '净资产 = 全部资产 − 负债');
  }
  if(gMode === 'none'){
    if(hsEl) hsEl.hidden = true;
    if(gpWrap) gpWrap.hidden = true;
  } else {
    const gTarget = gMode === 'fire' ? (hh.fi_target || 0) : (PREFS.custom_goal_amount || 0);
    const ratio = gTarget > 0 ? Math.min(1, investTotal / gTarget) : 0;
    const rawPct = gTarget > 0 ? (investTotal / gTarget * 100) : 0;
    if(hsEl){
      hsEl.hidden = false;
      hsEl.textContent = gMode === 'fire'
        ? `目标 ${_f0(gTarget)}（今日购买力${hh.fi_target_nominal?`，名义约 ${_f0(hh.fi_target_nominal)}`:''}）`
        : `${PREFS.custom_goal_name}：${_f0(gTarget)}`;
    }
    if(gpWrap) gpWrap.hidden = false;
    const ff = document.getElementById('fiFill');
    if(ff) ff.style.width = (ratio*100).toFixed(1) + '%';
    const fp = document.getElementById('fiPct');
    if(fp) fp.textContent = (gMode === 'fire' ? 'FI 进度 ' : `${PREFS.custom_goal_name} `) + `${rawPct.toFixed(1)}%`;
    const ft = document.getElementById('fiTarget');
    if(ft) ft.textContent = `目标 ${_f0(gTarget)}`;
    if(mt) mt.hidden = gMode !== 'fire';
    if(ms) ms.hidden = gMode !== 'fire';
    const m1 = (DATA.milestones || [])[0];
    if(gMode === 'fire' && m1 && gTarget > 0 && mt){
      mt.style.left = Math.min(100, m1.target / gTarget * 100).toFixed(1) + '%';
      mt.title = `${m1.name} · ${_f0(m1.target)}`;
    }
  }
  const ab = document.getElementById('allocBar');
  if(ab) ab.innerHTML = donutSVG(INVEST);
  const al = document.getElementById('allocLegend');
  if(al) al.innerHTML = INVEST.map((a, idx) => {
    const tag = a.pending ? `<span class="pending-tag">在途 ${fmt(a.pending)}</span>` : '';
    const origTag = (a.currency && a.currency !== _cc() && a.orig_value != null) ? `<span class="orig-cur-tag">${esc(_f0(a.orig_value, a.currency))}</span>` : '';
    const sIdx = getSlotIdx(a);
    const share = investTotal > 0 ? pct(a.value,investTotal).toFixed(1) : '0.0';
    return `<div class="item" data-idx="${idx}"><span class="sw" style="background:var(--s${sIdx})"></span>
    <span class="nm"><span data-no-i18n>${esc(a.name)}</span>${tag}${origTag}</span><span class="val">${_f2(a.value)} · ${share}%</span></div>`;
  }).join('') + (CASH ? (() => {
    const cashNet = Math.max(0, CASH.value - (hh.debt || 0));
    const months = (DATA.cashflow && DATA.cashflow.spend/12) ? cashNet/(DATA.cashflow.spend/12) : 0;
    const covTxt = (hh.debt || 0) > 0 ? `扣负债净覆盖 ${months.toFixed(1)} 月` : `覆盖 ${months.toFixed(1)} 个月`;
    const cashOrig = (CASH.currency && CASH.currency !== _cc() && CASH.orig_value != null) ? `<span class="orig-cur-tag">${esc(_f0(CASH.orig_value, CASH.currency))}</span>` : '';
    return `<div class="item cash-item"><span class="sw" style="background:var(--s${cashSlotIdx});opacity:.45"></span>
    <span class="nm">${esc(CASH.name)}<span class="pending-tag">应急金</span>${cashOrig}</span>
    <span class="val">${_f0(CASH.value)} · ${covTxt}</span></div>`;
  })() : '');
  const hm = document.getElementById('heroMetrics');
  if(hm){
    const cashNet = CASH ? Math.max(0, CASH.value - (hh.debt||0)) : 0;
    const cashM = (DATA.cashflow && DATA.cashflow.spend/12) ? cashNet/(DATA.cashflow.spend/12) : 0;
    const editIco = '<svg class="hm-edit-ico" viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17 3a2.83 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/></svg>';
    hm.innerHTML = [
      [PREFS.goal_mode === 'fire' ? 'FI 基数' : '投资仓', _f2(investTotal), '', ''],
      ['净应急金', `${_f0(cashNet)} (${cashM.toFixed(1)}月)`, 'emergency', '点击修改应急金'],
      ['负债', _f0(hh.debt||0), 'debt', '点击修改负债'],
    ].map(([k,v,act,tip]) => act
      ? `<div class="hm hm-click" data-hm="${act}" role="button" tabindex="0" title="${tip}"><span>${k}${editIco}</span><b>${v}</b></div>`
      : `<div class="hm"><span>${k}</span><b>${v}</b></div>`
    ).join('');
  }
}
renderHeroLive();

/* ---- flow ---- */
const flow = [
  {name:'储蓄', value:Math.max(0, cf.save), slot:1},
  {name:'消费', value:cf.spend, slot:2}
];
document.getElementById('flowBar').innerHTML = flow.map(f => {
  const p = pct(f.value,cf.income);
  return `<div class="part" style="width:${p}%;background:var(--s${f.slot})"></div>`;
}).join('');
document.getElementById('flowLegend').innerHTML = flow.map(f => `
  <div class="item"><span class="sw" style="background:var(--s${f.slot})"></span>
  <span class="nm">${f.name}</span><span class="val">${_f0(f.value)} · ${pct(f.value,cf.income).toFixed(1)}%</span></div>`).join('');
{
  let note = `口径：月均收入 ${_f0(cf.income/12)}；月均个人消费 ${_f0(cf.spend/12)}；月均储蓄 ${_f0(cf.save/12)}。`;
  const ca = DATA.cashflow_actual;
  if(ca){
    const reimb = ca.reimbursement_total || 0;
    const repayOff = ca.repay_offset_total || 0;
    const offParts = [reimb > 0 ? `报销 ${_f0(reimb)}` : '', repayOff > 0 ? `代付回款 ${_f0(repayOff)}` : ''].filter(Boolean);
    const offTxt = offParts.length ? `，${offParts.join('、')}（已与账面垫付对冲）` : '';
    note += ` 近 ${ca.months} 个月记账：总收入 ${_f0(ca.gross_income_total||ca.income_total)}${offTxt}，净消费 ${_f0(ca.expense_total)}。`;
  }
  const cashAsset = (DATA.assets||[]).find(a=>assetCat(a)==='cash');
  const moSpend = cf.spend > 0 ? cf.spend / 12 : 0;
  if(cashAsset && cashAsset.value > 0 && moSpend > 0){
    const covM = (cashAsset.value / moSpend).toFixed(1);
    note += ` 现金安全垫约覆盖 ${covM} 个月消费。`;
  }
  document.getElementById('flowNote').textContent = note;
}

/* ---- expenses ---- */
const caExp = (DATA.cashflow_actual && DATA.cashflow_actual.expenses && DATA.cashflow_actual.expenses.length) ? DATA.cashflow_actual : null;
const expList = (isActualCf && caExp) ? caExp.expenses : DATA.expenses;
const expHintEl = document.getElementById('expHint');
const hasExpOffset = !!(caExp && ((caExp.reimbursement_total || 0) > 0 || (caExp.repay_offset_total || 0) > 0));
if(expHintEl) expHintEl.textContent = (isActualCf && caExp)
  ? `近 ${caExp.months} 月记账分类${hasExpOffset ? ' · 已对冲报销/回款' : ''}`
  : '预算基线 · 年度';
const maxExp = Math.max(1, ...expList.map(e=>e.value));
document.getElementById('expenseBars').innerHTML = expList.map(e => `
  <div class="row">
    <div class="nm">${esc(e.name)}</div>
    <div class="track"><div class="fill" style="width:${(e.value/maxExp*100).toFixed(1)}%"></div></div>
    <div class="val">${_f0(e.value)}</div>
  </div>`).join('');
const expSum = expList.reduce((a,b)=>a+b.value,0);
{
  let note = `分类合计 ${_f0(expSum)}/年（月均 ${_f0(expSum/12)}）。`;
  if(isActualCf && caExp && hasExpOffset){
    const reimb = caExp.reimbursement_total || 0;
    const repayOff = caExp.repay_offset_total || 0;
    const offParts = [reimb > 0 ? `报销 ${_f0(reimb)}` : '', repayOff > 0 ? `代付回款 ${_f0(repayOff)}` : ''].filter(Boolean);
    note += ` 减去已确认${offParts.join(' − ')} → 净消费 ${_f0(caExp.expense_total)}/年（月均 ${_f0(caExp.expense_month_avg)}）。`;
  } else if(!isActualCf && caExp){
    note += ` 记账实际年化：` + caExp.expenses.map(e=>`${e.name} ${_f0(e.value)}`).join(' / ') + '。';
  }
  document.getElementById('expenseNote').textContent = note;
}
