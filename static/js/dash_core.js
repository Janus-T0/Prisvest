const fmt = n => Math.round(n).toLocaleString('zh-CN');
const fmt2 = n => (Math.round(n*100)/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
const pct = (a,b) => (a/b*100);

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

/* ---- view tabs (persistent) ---- */
const VIEW_KEY = 'fplan-view';
function applyViewTab(v){
  const valid = ['all','overview','cashflow','plan'].includes(v) ? v : 'all';
  document.querySelectorAll('#viewTabs button').forEach(x => x.classList.toggle('on', x.dataset.v === valid));
  document.querySelectorAll('.grid > section[data-sec]').forEach(sec => {
    sec.style.display = (valid === 'all' || sec.dataset.sec === valid) ? '' : 'none';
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
  if(savedView) applyViewTab(savedView);
}catch(err){}

/* ---- data is edited via CLI; page is read-only ---- */

/* ---- header ---- */
function renderHeaderMeta(){
  const metaEl = document.getElementById('meta');
  if(!metaEl) return;
  const _meta = DATA.meta || {};
  metaEl.textContent = `数据截至 ${_meta.as_of || '—'} · ${_meta.version || '本地模式'} · 金额单位：元`;
  const s = DATA.market && DATA.market.updated;
  if(!s) return;
  const t = new Date(s.replace(' ', 'T'));
  if(isNaN(t)) return;
  const days = Math.floor((Date.now() - t) / 86400000);
  if(days > 35){
    metaEl.insertAdjacentHTML('beforeend',
      ` · <span class="stale">⚠ 行情已 ${days} 天未更新，请运行 models/update_market.py</span>`);
  }
}
renderHeaderMeta();

/* ---- hero ---- */
const h = DATA.hero;
const RULES = DATA.rules || {};
const TGT = RULES.targets || {};
const PAR = RULES.params || {};
const ASSET_TOTAL = DATA.assets.reduce((s,a)=>s+a.value,0);
const NET_WORTH = ASSET_TOTAL + (h.gjj||0) - (h.debt||0);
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
const EQUITY_PCT = (() => {  // 权益占比唯一口径：资产现值现算，信号卡与压力测试共用
  const eq = DATA.assets.filter(x => assetCat(x) === 'equity').reduce((s, x) => s + (x.value || 0), 0);
  const bd = DATA.assets.filter(x => assetCat(x) === 'bond').reduce((s, x) => s + (x.value || 0), 0);
  return eq + bd ? +(eq / (eq + bd) * 100).toFixed(1) : (DATA.signal ? DATA.signal.equity_pct : 60);
})();
const INVEST_TOTAL = DATA.assets.filter(a => assetCat(a) !== 'cash').reduce((s,a)=>s+a.value,0);
const FI_BASE = INVEST_TOTAL;  // FI 不含现金/应急金、负债与公积金
document.getElementById('netWorth').textContent = fmt2(NET_WORTH);
const pill = document.getElementById('pnlPill');
if(pill && h.daily_pnl != null && h.daily_pnl_date){
  const sign = h.daily_pnl >= 0 ? '+' : '-';
  const pend = (h.daily_pnl_pending || []).map(x => `${x.name}(${(x.nav_date||'').slice(5)})`).join('、');
  pill.textContent = `昨日 ${sign}¥${fmt2(Math.abs(h.daily_pnl))} (${h.daily_pnl_date.slice(5)})`;
  pill.className = 'pnl-pill ' + (h.daily_pnl >= 0 ? 'up' : 'down');
  if(pend) pill.title = '未出净值：' + pend;
  pill.hidden = false;
}
document.getElementById('heroSub').textContent =
  `目标 ¥${fmt(h.fi_target)}（今日购买力${h.fi_target_nominal?`，名义约 ¥${fmt(h.fi_target_nominal)}`:''}）`;
const fiBase = FI_BASE;
const fiRatio = fiBase / h.fi_target;
document.getElementById('fiFill').style.width = (fiRatio*100).toFixed(1) + '%';
document.getElementById('fiPct').textContent = `FI 进度 ${(fiRatio*100).toFixed(1)}%`;
document.getElementById('fiTarget').textContent = `目标 ¥${fmt(h.fi_target)}`;
const _m1 = (DATA.milestones || [])[0];
if(_m1){
  const mt = document.getElementById('mt1');
  mt.style.left = Math.min(100, _m1.target / h.fi_target * 100).toFixed(1) + '%';
  mt.title = `${_m1.name} · ¥${fmt(_m1.target)}`;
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
const age35 = fiAge(h.fi_target), age40 = fiAge(h.fi_target_40);
const _pr = DATA.projection || {};
const yrsToFi = Math.max(1, (age35 || _pr.end_age || 55) - (_pr.start_age || 23));
const nomTargetDyn = h.fi_target ? Math.round(h.fi_target * Math.pow(1 + (h.inflation || 0.025), yrsToFi)) : h.fi_target_nominal;
const cutPct = Math.round(((RULES.fi && RULES.fi.dynamic_bad_year_cut != null) ? RULES.fi.dynamic_bad_year_cut : 0.1) * 100);
const ratPct = Math.round(((RULES.fi && RULES.fi.ratchet_ratio != null) ? RULES.fi.ratchet_ratio : 0.75) * 100);
const scenHintEl = document.getElementById('scenHint');
if(scenHintEl) scenHintEl.textContent = `实际年化（已扣 ${((h.inflation||0.025)*100).toFixed(1)}% 通胀）下到达 FI 的年龄`;
document.getElementById('ruleGoal').textContent =
  `3.5% 主目标 ${(h.fi_target/1e4).toFixed(1)} 万 / ${age35||'—'} 岁` +
  (h.medical_annual ? `（含医保 ¥${fmt(h.medical_annual)}/年，今日购买力）` : '（今日购买力）') +
  (h.fi_target_40 ? `；4% 动态提款（坏年削减 ${cutPct}%）${(h.fi_target_40/1e4).toFixed(1)} 万 / ${age40||'—'} 岁` : '') +
  (nomTargetDyn ? `；名义等值约 ${(nomTargetDyn/1e4).toFixed(1)} 万` : '');
if(TGT.equity_ratio != null){
  const eqPctTgt = Math.round(TGT.equity_ratio*100);
  const bdPctTgt = 100 - eqPctTgt;
  const ov = RULES.overseas ? `；海外目标占权益 ${Math.round(RULES.overseas.target_share_of_equity*100)}%（场外≥300/天或场内免五/单笔≥5000且溢价≤1%）` : '';
  const hasClassic = (DATA.assets || []).some(a => a.key === 'hs300') && (DATA.assets || []).some(a => a.key === 'dividend');
  document.getElementById('ruleAlloc').textContent = hasClassic
    ? `权益 ${eqPctTgt}% = 沪深300 ${Math.round(TGT.hs300_share_of_equity*100)}% + 中证红利 ${Math.round(TGT.dividend_share_of_equity*100)}%；债券 ${bdPctTgt}%${ov}`
    : `目标权益 ${eqPctTgt}% / 债券 ${bdPctTgt}%（可按个人资产列表自定义）${ov}`;
}
document.getElementById('ruleBuy').textContent =
  `固定金额定投 ¥${fmt((RULES.monthly && RULES.monthly.base_equity) || 3500)}/月；奖金/涨薪增量约 ${ratPct}% 自动进投资仓`;
if(PAR.enable_l4 && PAR.exit_high_pct != null){
  const effPct = Math.round(TGT.equity_ratio * (TGT.hs300_share_of_equity * (PAR.exit_hs300_scale||0.5) + (1 - TGT.hs300_share_of_equity)) * 100);
  document.getElementById('ruleSell').textContent =
    `L4 估值止盈：PE 分位 >${PAR.exit_high_pct}%（经 CAPE 护栏确认）权益目标降为 ${effPct}%，` +
    `生效期停买权益转债/货基，<${PAR.exit_low_pct}% 恢复 ${Math.round((TGT.equity_ratio||0.9)*100)}%`;
} else {
  document.getElementById('ruleSell').textContent =
    '不主动择时止盈，仅按年度再平衡或达到 FI 目标后按提领率执行（L4 估值止盈默认关闭，可在 models/config.json 开启）';
}
if(PAR.rebalance_band_pp != null){
  document.getElementById('ruleRebalance').textContent =
    `每年 12 月回目标；±${PAR.rebalance_band_pp}pp 阈值触发已停用`;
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
  const eqP = Math.round((TGT.equity_ratio || 0.9) * 100);
  const mc0 = DATA.fi_mc;
  const endAge = (DATA.projection && DATA.projection.end_age) || 55;
  const fmtMcAge = a => (a == null || a > endAge) ? `${endAge}+` : String(a);
  document.getElementById('ruleExpect').textContent =
    `推演基准：实际年化 ${(realR*100).toFixed(1)}%（含 ${(infR*100).toFixed(1)}% 通胀对应名义 ${(nomR*100).toFixed(1)}%，${eqP}/${100-eqP} 保守底座）` +
    (mc0 && mc0.age_p50 != null ? `；${mc0.weights||`${eqP}/${100-eqP}`} 历史抽样中位 ${fmtMcAge(mc0.age_p50)} 岁达标（P25–P75：${fmtMcAge(mc0.age_p25)}–${fmtMcAge(mc0.age_p75)} 岁）` : '');
}

/* ---- KPI ---- */
const cf = DATA.cashflow;
const cfHintEl = document.getElementById('cfHint');
if(cfHintEl) cfHintEl.textContent = cf.label || '预算基线 · 年度';
const isActualCf = cf.source === 'actual_12m';
const kpis = [
  [isActualCf ? '年工资奖金（到手）' : '年收入（到手）', cf.income,
   (isActualCf && DATA.cashflow_actual && DATA.cashflow_actual.reimb_allowance_total > 0)
     ? `含通讯补贴 ¥${fmt(DATA.cashflow_actual.reimb_allowance_total)}，不含差旅报销`
     : '不含差旅报销'],
  ['年个人消费', cf.spend, isActualCf ? [cf.reimbursement ? `报销 ¥${fmt(cf.reimbursement)}` : '', cf.repay_offset ? `回款 ¥${fmt(cf.repay_offset)}` : ''].filter(Boolean).join(' + ').replace(/^(.+)$/, '已对冲$1') : ''],
  ['年储蓄', cf.save, ''],
  ['储蓄率', null, (cf.income ? (cf.save/cf.income*100).toFixed(1) : '0.0') + '%']
];
document.getElementById('kpis').innerHTML = kpis.map(([l,v,s]) => `
  <div class="kpi">
    <div class="label">${l}</div>
    <div class="v">${v===null ? s : '¥'+fmt(v)}</div>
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
    paths=items.map(it=>{
      const v=Number(it.value)||0;
      const a0=(acc/rawSum)*2*Math.PI-Math.PI/2;
      acc+=v;
      const a1=(acc/rawSum)*2*Math.PI-Math.PI/2;
      const large=(a1-a0)>Math.PI?1:0;
      const pt=(rad,a)=>[cx+rad*Math.cos(a),cy+rad*Math.sin(a)];
      const [x1,y1]=pt(R,a0),[x2,y2]=pt(R,a1),[x3,y3]=pt(r,a1),[x4,y4]=pt(r,a0);
      const sIdx = getSlotIdx(it);
      return `<path class="donut-slice" data-a0="${a0}" data-a1="${a1}" data-cx="${cx}" data-cy="${cy}" data-r-out="${R}" data-r-in="${r}" data-tip="${esc(it.name)} ${fmt(v)} 元（${(v/rawSum*100).toFixed(1)}%）" d="M${x1.toFixed(2)},${y1.toFixed(2)} A${R},${R} 0 ${large} 1 ${x2.toFixed(2)},${y2.toFixed(2)} L${x3.toFixed(2)},${y3.toFixed(2)} A${r},${r} 0 ${large} 0 ${x4.toFixed(2)},${y4.toFixed(2)} Z" fill="var(--s${sIdx})" stroke="var(--surface)" stroke-width="2"></path>`;
    }).join('');
  }else{
    paths=`<circle cx="${cx}" cy="${cy}" r="${((R+r)/2).toFixed(2)}" fill="none" stroke="var(--track)" stroke-width="${(R-r).toFixed(2)}"/>`;
  }
  const center = `<text x="${cx}" y="${cy-3}" text-anchor="middle" font-size="10.5" fill="var(--ink2)">投资仓</text>
<text class="donut-val" x="${cx}" y="${cy+14}" text-anchor="middle" font-size="13.5" font-weight="600" fill="var(--ink)">¥${fmt(rawSum)}</text>`;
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
  const netWorth = assetTotal + (hh.gjj || 0) - (hh.debt || 0);
  const investTotal = INVEST.reduce((s, a) => s + (Number(a.value) || 0), 0);
  const nwEl = document.getElementById('netWorth');
  if(nwEl) nwEl.textContent = fmt2(netWorth);
  const pEl = document.getElementById('pnlPill');
  if(pEl){
    if(hh.daily_pnl != null && hh.daily_pnl_date){
      const sign = hh.daily_pnl >= 0 ? '+' : '-';
      const pend = (hh.daily_pnl_pending || []).map(x => `${x.name}(${(x.nav_date||'').slice(5)})`).join('、');
      pEl.textContent = `昨日 ${sign}¥${fmt2(Math.abs(hh.daily_pnl))} (${hh.daily_pnl_date.slice(5)})`;
      pEl.className = 'pnl-pill ' + (hh.daily_pnl >= 0 ? 'up' : 'down');
      if(pend) pEl.title = '未出净值：' + pend;
      else pEl.removeAttribute('title');
      pEl.hidden = false;
    }else{
      pEl.hidden = true;
    }
  }
  const hsEl = document.getElementById('heroSub');
  if(hsEl) hsEl.textContent = `目标 ¥${fmt(hh.fi_target)}（今日购买力${hh.fi_target_nominal?`，名义约 ¥${fmt(hh.fi_target_nominal)}`:''}）`;
  const ratio = hh.fi_target ? investTotal / hh.fi_target : 0;
  const ff = document.getElementById('fiFill');
  if(ff) ff.style.width = (ratio*100).toFixed(1) + '%';
  const fp = document.getElementById('fiPct');
  if(fp) fp.textContent = `FI 进度 ${(ratio*100).toFixed(1)}%`;
  const ft = document.getElementById('fiTarget');
  if(ft) ft.textContent = `目标 ¥${fmt(hh.fi_target)}`;
  const m1 = (DATA.milestones || [])[0];
  if(m1){
    const mt = document.getElementById('mt1');
    if(mt){ mt.style.left = Math.min(100, m1.target / hh.fi_target * 100).toFixed(1) + '%'; mt.title = `${m1.name} · ¥${fmt(m1.target)}`; }
  }
  const ab = document.getElementById('allocBar');
  if(ab) ab.innerHTML = donutSVG(INVEST);
  const al = document.getElementById('allocLegend');
  if(al) al.innerHTML = INVEST.map(a => {
    const tag = a.pending ? `<span class="pending-tag">在途 ${fmt(a.pending)}</span>` : '';
    const sIdx = getSlotIdx(a);
    const share = investTotal > 0 ? pct(a.value,investTotal).toFixed(1) : '0.0';
    return `<div class="item"><span class="sw" style="background:var(--s${sIdx})"></span>
    <span class="nm">${esc(a.name)}${tag}</span><span class="val">¥${fmt2(a.value)} · ${share}%</span></div>`;
  }).join('') + (CASH ? (() => {
    const cashNet = Math.max(0, CASH.value - (hh.debt || 0));
    const months = (DATA.cashflow.spend/12) ? cashNet/(DATA.cashflow.spend/12) : 0;
    const covTxt = (hh.debt || 0) > 0 ? `扣负债净覆盖 ${months.toFixed(1)} 月` : `覆盖 ${months.toFixed(1)} 个月`;
    return `<div class="item cash-item"><span class="sw" style="background:var(--s${cashSlotIdx});opacity:.45"></span>
    <span class="nm">${esc(CASH.name)}<span class="pending-tag">应急金</span></span>
    <span class="val">¥${fmt(CASH.value)} · ${covTxt}</span></div>`;
  })() : '');
  const hm = document.getElementById('heroMetrics');
  if(hm){
    const cashNet = CASH ? Math.max(0, CASH.value - (hh.debt||0)) : 0;
    const cashM = (DATA.cashflow.spend/12) ? cashNet/(DATA.cashflow.spend/12) : 0;
    hm.innerHTML = [
      ['FI 基数', '¥'+fmt2(investTotal)],
      ['净应急金', `${fmt(cashNet)} (${cashM.toFixed(1)}月)`],
      ['公积金', '¥'+fmt(hh.gjj||0)],
      ['负债', '¥'+fmt(hh.debt||0)],
    ].map(([k,v])=>`<div class="hm"><span>${k}</span><b>${v}</b></div>`).join('');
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
  <span class="nm">${f.name}</span><span class="val">¥${fmt(f.value)} · ${pct(f.value,cf.income).toFixed(1)}%</span></div>`).join('');
{
  let note = `口径：月均${isActualCf ? '工资' : '收入'} ¥${fmt(cf.income/12)}；月均个人消费 ¥${fmt(cf.spend/12)}；月均储蓄 ¥${fmt(cf.save/12)}。`;
  const ca = DATA.cashflow_actual;
  if(ca){
    const reimb = ca.reimbursement_total || 0;
    const repayOff = ca.repay_offset_total || 0;
    const offTxt = repayOff > 0 ? `、代付回款 ¥${fmt(repayOff)}` : '';
    note += ` 近 ${ca.months} 个月记账：毛收入 ¥${fmt(ca.gross_income_total||ca.income_total)}，差旅报销 ¥${fmt(reimb)}${offTxt}（已与账面垫付对冲），个人净消费 ¥${fmt(ca.expense_total)}。`;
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
if(expHintEl) expHintEl.textContent = (isActualCf && caExp)
  ? `近 ${caExp.months} 月记账分类 · 含垫付，总额对冲报销`
  : '预算基线 · 年度';
const maxExp = Math.max(1, ...expList.map(e=>e.value));
document.getElementById('expenseBars').innerHTML = expList.map(e => `
  <div class="row">
    <div class="nm">${e.name}</div>
    <div class="track"><div class="fill" style="width:${(e.value/maxExp*100).toFixed(1)}%"></div></div>
    <div class="val">¥${fmt(e.value)}</div>
  </div>`).join('');
const expSum = expList.reduce((a,b)=>a+b.value,0);
{
  let note = `分类合计 ¥${fmt(expSum)}/年（月均 ¥${fmt(expSum/12)}）。`;
  if(isActualCf && caExp){
    const reimb = caExp.reimbursement_total || 0;
    const repayOff = caExp.repay_offset_total || 0;
    const offStr = repayOff > 0 ? ` − 代付回款 ¥${fmt(repayOff)}` : '';
    note += ` 减去已确认差旅报销 ¥${fmt(reimb)}${offStr} → 个人真实消费 ¥${fmt(caExp.expense_total)}/年（月均 ¥${fmt(caExp.expense_month_avg)}）。`;
  } else if(caExp){
    note += ` 记账实际年化（含未拆垫付）：` + caExp.expenses.map(e=>`${e.name} ¥${fmt(e.value)}`).join(' / ') + '。';
  }
  document.getElementById('expenseNote').textContent = note;
}
