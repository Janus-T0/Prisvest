const rbtn=document.getElementById('refreshBtn');
const rlbl=rbtn.querySelector('.btn-label');
const rico=rbtn.querySelector('.ico-refresh');
rlbl.textContent='刷新行情';
let _lastRefreshDoneTs = 0;
const REFRESH_COOLDOWN_MS = 3000;
async function doRefresh(opts={}){
  const auto = !!opts.auto;
  if(rbtn.dataset.busy) return;
  if(!auto && _lastRefreshDoneTs && (Date.now() - _lastRefreshDoneTs) < REFRESH_COOLDOWN_MS){
    toast('刚刚已更新，请几秒后再试', 1600);
    return;
  }
  rbtn.dataset.busy='1';
  rbtn.disabled=true;
  rlbl.textContent=auto?'自动更新中…':'更新中…';
  if(rico) rico.classList.add('spin');
  if(!auto) toast('正在抓取行情与净值…', 15000);
  const t0=Date.now();
  try{
    const res=await fetch(auto?'/api/refresh?auto=1':'/api/refresh',{method:'POST'});
    if(res.status===404||res.status===405){ rbtn.disabled=false; delete rbtn.dataset.busy; if(!auto) location.reload(); return; }
    const j=await res.json();
    if(!j.ok) throw new Error(j.err||'刷新失败');
    _lastRefreshDoneTs = Date.now();
    if(auto){
      try{ sessionStorage.setItem('fplan-auto-refresh-ts', String(Date.now())); }catch(e){}
      rlbl.textContent='刷新行情';
      if(rico) rico.classList.remove('spin');
      rbtn.disabled=false;
      delete rbtn.dataset.busy;
      if(!j.skipped && j.changed){
        if(j.data) applyDashRefresh(j.data, {skipQuotes:true});
        else location.reload();
        toast('行情已自动更新');
      }
      return;
    }
    rlbl.textContent='刷新行情';
    if(rico) rico.classList.remove('spin');
    rbtn.disabled=false;
    delete rbtn.dataset.busy;
    if(j.data) applyDashRefresh(j.data, {skipQuotes:true});
    else setTimeout(()=>location.reload(), 450);
    toast(`更新完成（${((Date.now()-t0)/1000).toFixed(1)}s）`);
  }catch(e){
    if(auto){
      rlbl.textContent='刷新行情';
      if(rico) rico.classList.remove('spin');
      rbtn.disabled=false;
      delete rbtn.dataset.busy;
      return;
    }
    toast('刷新失败：'+e.message, 3500);
    rlbl.textContent='刷新失败';
    if(rico) rico.classList.remove('spin');
    setTimeout(()=>{rlbl.textContent='刷新行情'; rbtn.disabled=false; delete rbtn.dataset.busy;},1500);
  }
}
rbtn.onclick=()=>doRefresh();


/* ---- holdings market ---- */
function renderHoldingsMarket(){
  if(!DATA.market) return;
  const m=DATA.market;
  document.getElementById('mktHint').textContent =
    '快照 ' + (m.updated ? m.updated.slice(5,16) : '静态') + (m.stale ? ' · 部分沿用旧缓存' : '');
  const ALL=(m.groups||[]).flatMap(g=>g.rows||[]);
  const navDates = DATA.assets.filter(a=>a.fund_code).map(a=>a.nav_date).filter(Boolean);
  const newestNav = navDates.slice().sort().pop();
  const yHead = '昨日收益';

  const head=`<div class="hold-row hold-head">
    <span>名称</span><span title="指数点位/涨跌幅；股票指数实时，债券指数为最近交易日收盘">指数</span><span>我的市值</span><span>估值</span>
    <span class="hold-pct">历史分位</span><span class="hold-yhead">${yHead}</span><span>持有收益</span></div>`;

  const inferAssetIndex = a => {
    if (a.index) return a.index;
    const c = String(a.fund_code || '').trim().toUpperCase();
    if (/^(VOO|SPY|IVV|SPLG|VUSA\.L|VUAA\.L|CSPX\.L|SPYL\.DE|VFV\.TO|0?3140\.HK|1655\.T)$/.test(c)) return 'usINX';
    if (/^(QQQ|QQQM|ONEQ|CNDX\.L|EQQQ\.L|XQQ\.TO|0?3086\.HK|1545\.T)$/.test(c)) return 'usIXIC';
    if (/^(0?2800\.HK|0?2833\.HK)$/.test(c)) return 'hkHSI';
    if (/^(510300\.SS|510330\.SS|159919\.SZ|0?3188\.HK|ASHR)$/.test(c)) return 'sh000300';
    if (/^(515080\.SS|515180\.SS|159545\.SZ)$/.test(c)) return 'sh000922';
    if (/^(510500\.SS|510510\.SS|159922\.SZ)$/.test(c)) return 'sh000905';
    if (/^(510050\.SS|510710\.SS)$/.test(c)) return 'sh000016';
    const n = String(a.name || '');
    const s = n.toUpperCase();
    if (n.includes('沪深300') || (n.includes('300') && n.includes('沪深'))) return 'sh000300';
    if (n.includes('中证红利') || (n.includes('红利') && !n.includes('低波') && !n.includes('港股'))) return 'sh000922';
    if (n.includes('中证500')) return 'sh000905';
    if (n.includes('上证50')) return 'sh000016';
    if (s.includes('纳斯达克') || s.includes('纳指') || s.includes('NASDAQ')) return 'usIXIC';
    if (s.includes('标普500') || s.includes('标普') || s.includes('S&P')) return 'usINX';
    if (!s.includes('TECH') && !n.includes('科技') && (s.includes('恒生') || s.includes('港股') || s.includes('HSI'))) return 'hkHSI';
    if ((n.includes('债') || n.includes('存单')) && !n.includes('可转债')) return 'H11001';
    return null;
  };

  const rows = DATA.assets.filter(a=>a.fund_code).map(a=>{
    const idxCode = inferAssetIndex(a);
    const mkt = idxCode ? ALL.find(r=>r.code===idxCode) : null;
    let meta='—';
    if(mkt && mkt.pe!=null && Number.isFinite(Number(mkt.pe))){ meta=`PE ${Number(mkt.pe)}`; if(mkt.div!=null && Number.isFinite(Number(mkt.div))) meta+=` · ${Number(mkt.div)}%`; }
    const isDiv = mkt && mkt.div_pct !== undefined;
    const rawPv = mkt ? (isDiv?mkt.div_pct:mkt.pct) : null;
    const pv = (rawPv!=null && Number.isFinite(Number(rawPv))) ? Math.max(0, Math.min(100, Number(rawPv))) : null;
    const zone = pv==null?'':(isDiv ? (pv>80?'cheap':(pv<20?'exp':'')) : (pv<20?'cheap':(pv>80?'exp':'')));
    const bar = pv==null ? `<span class="hold-pct"><span class="hold-no">—</span></span>` :
      `<span class="hold-pct"><span class="pct-num ${zone}">${pv}%</span>
        <span class="pctbar"><i class="${zone}" style="width:${pv}%"></i></span></span>`;
    const num = v => v==null?'—':`${v>=0?'+':'-'}${fmt2(Math.abs(v))}`;
    const ycls = a.yesterday_pnl==null?'':(a.yesterday_pnl>=0?'up':'down');
    const hp = a.hold_pnl;
    const cost = (a.cost||0)-(a.pending||0);
    const r = (cost>0 && hp!=null) ? hp/cost*100 : null;
    const hpCls = hp==null?'':(hp>=0?'up':'down');
    const rTxt = r==null?'':`<small>(${r>=0?'+':''}${r.toFixed(2)}%)</small>`;
    const safeCode = (mkt && /^(?:sh|sz|hk|us)[A-Za-z0-9._-]+$/i.test(String(mkt.code||''))) ? String(mkt.code) : '';
    const dc = safeCode ? ` data-code="${esc(safeCode)}"` : '';
    const isFxRow = !!(a.currency && a.currency !== _cc());
    const fxRatio = (isFxRow && a.orig_value > 0) ? (Number(a.value || 0) / Number(a.orig_value)) : 1;
    const origPendRow = isFxRow ? (a.orig_pending != null ? Number(a.orig_pending) : 0) : Number(a.pending || 0);
    const dv = ` data-shares="${Number(a.shares)||0}" data-nav="${Number(a.nav)||0}" data-nav-idx="${Number(a.nav_index)||0}" data-pending="${Number(a.pending)||0}" data-fx="${Number.isFinite(fxRatio)?fxRatio:1}" data-orig-pend="${Number.isFinite(origPendRow)?origPendRow:0}"`;
    const idx = mkt
      ? `<span class="hold-idx">
          <span class="mkt-v">${mkt.close!=null?fmt2(mkt.close):'—'}</span>
          <span class="mkt-c ${mkt.chg>0?'up':(mkt.chg<0?'down':'')}">${mkt.chg!=null?`${mkt.chg>=0?'+':''}${mkt.chg.toFixed(2)}%`:'—'}</span>
        </span>`
      : `<span class="hold-idx"><span class="mkt-v">—</span></span>`;
    const hasEst = a.est_value!=null && a.shares>0 && a.nav>0 && a.nav_index>0 && mkt && /^(sh|sz|hk|us)/i.test(mkt.code||'');
    const estLbl = (typeof isEn === 'function' && isEn()) ? 'Est. ' : '估 ';
    const estHtml = hasEst ? `<small class="est-sub on">${estLbl}${fmt2(a.est_value)}</small>` : '<small class="est-sub"></small>';
    const origSub = (a.currency && a.currency !== _cc() && a.orig_value != null) ? `<small class="orig-cur-sub">${esc(_f2(a.orig_value, a.currency))}</small>` : '';
    return `<div class="hold-row"${dc}${dv} data-fund="${esc(a.fund_code||'')}" title="点击快捷校准 ${esc(a.name)}">
      <span class="hold-name"><b class="hn-t" title="${esc(a.name)}">${esc(a.name)}</b><small>${esc(a.fund_code||'')}</small></span>${idx}
      <span class="hold-val" title="${a.nav_date?`净值基准 ${esc(a.nav_date)}`:''}"><span class="val-num">${fmt2(a.value)}</span>${origSub}${estHtml}</span>
      <span class="hold-meta">${meta}</span>${bar}
      <span class="hold-yest ${ycls}" title="${a.nav_date?`净值日 ${esc(a.nav_date)}`:''}"><span class="y-num">${num(a.yesterday_pnl)}</span><small class="y-date ${a.nav_date&&newestNav&&a.nav_date!==newestNav?'stale':''}">${a.nav_date?esc(newestNav&&String(a.nav_date).slice(0,4)!==String(newestNav).slice(0,4)?String(a.nav_date).slice(2):String(a.nav_date).slice(5)):''}</small></span>
      <span class="hold-ret ${hpCls}">${num(hp)}${rTxt}</span></div>`;
  }).join('');

  const mktEl = document.getElementById('market');
  if(!DATA.assets.some(a=>a.fund_code)){
    mktEl.innerHTML = '<div class="hold-empty" style="padding:18px 8px;text-align:center;color:var(--ink3);font-size:13px">暂无基金持仓，点击右上角「+ 新增基金」或「投资设置」开始记录。</div>';
    return;
  }
  mktEl.innerHTML = head + rows;
  mktEl.querySelectorAll('.hold-row[data-fund]').forEach(row => {
    row.addEventListener('click', () => {
      const code = row.dataset.fund;
      if(!code) return;
      calMode = 'reconcile';
      document.querySelectorAll('#calTabs button').forEach(x => x.classList.toggle('on', x.dataset.mode === 'reconcile'));
      openCalModal(code);
    });
  });
}
renderHoldingsMarket();

/* ---- history & live XIRR ---- */
function renderHistoryPills(){
  const pillsEl = document.getElementById('histPills');
  if(!pillsEl) return;
  const hh = DATA.hero || {};
  const assets = DATA.assets || [];
  const fiBaseLive = assets.filter(a => assetCat(a) !== 'cash').reduce((s,a)=>s+(Number(a.value)||0),0);
  const totalCost = hh.total_cost != null ? hh.total_cost : assets.filter(a=>a.fund_code).reduce((s,a)=>s+(a.cost||0),0);
  const pnl = totalCost > 0 ? (fiBaseLive - totalCost) : 0;
  const pnlPct = totalCost > 0 ? (pnl / totalCost * 100) : 0;
  const pnlCls = pnl >= 0 ? 'up' : 'down';
  const xirrTxt = hh.xirr != null ? `${hh.xirr >= 0 ? '+' : ''}${hh.xirr.toFixed(2)}%` : '积累中';
  const xirrCls = hh.xirr == null ? '' : (hh.xirr >= 0 ? 'up' : 'down');
  pillsEl.innerHTML = [
    ['累计投入本金', _f2(totalCost), ''],
    ['当前投资市值', _f2(fiBaseLive), ''],
    ['累计持有盈亏', `${pnl>=0?'+':'-'}${_f2(Math.abs(pnl))} (${pnlPct>=0?'+':''}${pnlPct.toFixed(2)}%)`, pnlCls],
    ['实盘年化 XIRR（估算）', xirrTxt, xirrCls],
  ].map(([k,v,c]) => `<div class="hp"><span>${k}</span><b class="${c}">${v}</b></div>`).join('');
}
(() => {
  const pillsEl = document.getElementById('histPills');
  const chartEl = document.getElementById('histChart');
  const hintEl = document.getElementById('histHint');
  const legEl = document.getElementById('histLeg');
  const noteEl = document.getElementById('histNote');
  if(!pillsEl || !chartEl) return;
  renderHistoryPills();

  const hist = DATA.history || [];
  if(hintEl) hintEl.textContent = hist.length ? `月度快照 ${hist[0].month} ~ ${hist[hist.length-1].month}（共 ${hist.length} 期）` : '暂无月度快照';
  if(hist.length < 2){
    chartEl.innerHTML = '<p class="note" style="margin:4px 0 0">每月自动追加净资产、FI 基数与投入本金快照；满 2 个月后自动绘出累计走势对比图。</p>';
    if(noteEl) noteEl.textContent = '';
    return;
  }
  if(legEl){
    legEl.innerHTML = `<span><i style="background:var(--s1)"></i>净资产</span><span><i style="background:var(--s3)"></i>FI 基数</span><span><i class="dash"></i>累计本金</span>`;
    legEl.hidden = false;
  }
  const W=820, H=170, L=52, R=18, T=12, B=24, PW=W-L-R, PH=H-T-B;
  const vals = hist.flatMap(x => [x.net_worth||0, x.fi_base||0, x.cost||0]);
  const maxY = Math.max(10000, ...vals) * 1.1;
  const x = i => hist.length <= 1 ? L + PW/2 : L + i / (hist.length - 1) * PW;
  const y = v => T + (1 - v / maxY) * PH;
  const gy = [0, maxY/2, maxY].map(v => `<line x1="${L}" y1="${y(v)}" x2="${W-R}" y2="${y(v)}" stroke="var(--grid)"/><text class="pv-svg" x="${L-6}" y="${y(v)+3}" text-anchor="end" font-size="10" fill="var(--ink2)">${_fc(v)}</text>`).join('');
  const pathOf = key => hist.map((p,i)=>`${i?'L':'M'}${x(i).toFixed(1)},${y(p[key]||0).toFixed(1)}`).join(' ');
  const xTicks = hist.map((p,i) => (i===0 || i===hist.length-1 || i%Math.max(1,Math.floor(hist.length/5))===0)
    ? `<text x="${x(i)}" y="${H-6}" text-anchor="middle" font-size="10" fill="var(--ink2)">${esc(String(p.month || '').slice(2))}</text>` : '').join('');
  chartEl.innerHTML = `<svg viewBox="0 0 ${W} ${H}"><path d="${pathOf('cost')}" fill="none" stroke="var(--s2)" stroke-width="1.5" stroke-dasharray="4 4"/>${gy}${xTicks}<path d="${pathOf('net_worth')}" fill="none" stroke="var(--s1)" stroke-width="2"/><path d="${pathOf('fi_base')}" fill="none" stroke="var(--s3)" stroke-width="2"/></svg>`;
  if(noteEl) noteEl.textContent = '基于已导入的投资流水估算，不代表全账户实际年化收益；仅在现金流与当前持仓成本偏差 ≤25% 且跨度 ≥14 天时计算。';
})();

/* ---- live quotes (via local backend proxy) ---- */
function loadLiveQuotes(manual){
  const rows=[...document.querySelectorAll('#market [data-code]')];
  if(!rows.length) return;
  const codes = [...new Set(rows.map(r=>r.dataset.code).filter(Boolean))];
  if(!codes.length) return;
  fetch('/api/quotes?codes=' + encodeURIComponent(codes.join(',')))
    .then(r => { if(!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
    .then(res => {
      if(!res || !res.ok || !res.quotes) throw new Error((res && res.err) || 'empty');
      const qs = res.quotes;
      rows.forEach(row=>{
        const q = qs[row.dataset.code];
        if(!q) return;
        const price = Number(q.close), chgPct = Number(q.chg);
        const v=row.querySelector('.mkt-v'), c=row.querySelector('.mkt-c');
        if(v&&price) v.textContent=fmt2(price);
        const sub=row.querySelector('.hold-val .est-sub');
        const sh=+row.dataset.shares, nav=+row.dataset.nav, ni=+row.dataset.navIdx, fx=+(row.dataset.fx||1), op=+(row.dataset.origPend||0);
        if(sub && price && sh>0 && nav>0 && ni>0){
          const est=(sh*nav*price/ni+op)*fx;
          const estLbl=(typeof isEn === 'function' && isEn()) ? 'Est. ' : '估 ';
          sub.textContent=estLbl+fmt2(est);
          sub.classList.add('on');
        }
        if(c&&!isNaN(chgPct)){
          c.textContent=(chgPct>=0?'+':'')+chgPct.toFixed(2)+'%';
          c.className='mkt-c '+(chgPct>0?'up':(chgPct<0?'down':''));
        }
      });
      const now=new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'});
      const h=document.getElementById('mktHint');
      if(h) h.textContent='实时 · '+now;
      if(manual&&rbtn){rlbl.textContent='已更新';if(rico)rico.classList.remove('spin');setTimeout(()=>rlbl.textContent='刷新行情',1200);}
    })
    .catch(()=>{
      const h=document.getElementById('mktHint');
      if(h) h.textContent='离线 · 显示静态值';
      if(manual&&rbtn){rlbl.textContent='失败';if(rico)rico.classList.remove('spin');setTimeout(()=>rlbl.textContent='刷新行情',1500);}
    });
}
function maybeAutoRefresh(){
  try{
    const lastTs = +(sessionStorage.getItem('fplan-auto-refresh-ts') || 0);
    if(lastTs && Date.now() - lastTs < 300000) return;
  }catch(e){}
  const now = new Date();
  const todayISO = now.getFullYear() + '-' + String(now.getMonth()+1).padStart(2,'0') + '-' + String(now.getDate()).padStart(2,'0');
  const upd = (DATA.market && DATA.market.updated) || '';
  const updDate = upd ? upd.slice(0, 10) : '';
  const updTime = upd ? new Date(upd.replace(' ', 'T')) : null;
  const ageMin = (updTime && !isNaN(updTime)) ? (Date.now() - updTime.getTime()) / 60000 : 1e9;
  const wd = now.getDay();
  const hm = now.getHours() * 60 + now.getMinutes();
  const needDay = updDate !== todayISO;
  const needEveningNav = wd >= 1 && wd <= 5 && hm >= 1140 && (DATA.hero && DATA.hero.daily_pnl_date !== todayISO) && ageMin > 10;
  const needIntraday = wd >= 1 && wd <= 5 && hm >= 570 && hm <= 960 && ageMin > 30;
  if(needDay || needEveningNav || needIntraday) doRefresh({auto:true});
}
window.addEventListener('load',()=>{ loadLiveQuotes(false); maybeAutoRefresh(); });

/* ---- signals ---- */
function applyDashRefresh(freshData, opts={}){
  if(!freshData || typeof freshData !== 'object') return false;
  const prevHero = DATA.hero || {};
  const nextHero = freshData.hero || {};
  const coreChanged = prevHero.fi_base !== nextHero.fi_base
    || prevHero.net_worth !== nextHero.net_worth
    || prevHero.fi_target !== nextHero.fi_target
    || JSON.stringify(DATA.projection || null) !== JSON.stringify(freshData.projection || null);
  Object.assign(DATA, freshData);
  if(typeof syncDashRefs === 'function') syncDashRefs();
  if(coreChanged && typeof location !== 'undefined' && typeof location.reload === 'function'){
    location.reload();
    return true;
  }
  if(typeof renderHeaderMeta === 'function') renderHeaderMeta();
  if(typeof renderSidebarBadgesDash === 'function') renderSidebarBadgesDash();
  if(typeof renderHeroLive === 'function') renderHeroLive();
  if(typeof renderHoldingsMarket === 'function') renderHoldingsMarket();
  if(typeof renderHistoryPills === 'function') renderHistoryPills();
  if(typeof renderSignalsAndRadars === 'function') renderSignalsAndRadars();
  if(!opts.skipQuotes) loadLiveQuotes(false);
  return true;
}

function renderSignalsAndRadars(){
  if(!DATA.signal) return;
  const s=DATA.signal;
  // 用当前资产值现算权益占比，避免与显示的市值脱节
  const _assets = DATA.assets || [];
  const _assetTotal = _assets.reduce((acc, x) => acc + (Number(x.value) || 0), 0);
  const equityPct = (() => {
    if (_assetTotal <= 0) return null;
    const v = (typeof computeEquityPct === 'function') ? computeEquityPct(_assets) : null;
    return v != null ? v : s.equity_pct;
  })();
  const dev = equityPct != null ? (equityPct - s.target_pct) : 0;
  const bondBase=(RULES.monthly && (RULES.monthly.bond>0 ? RULES.monthly.bond : (RULES.monthly.normal_bond||0))) || 0;
  const dcaPhrase = '固定金额定投';
  const showRebal = (typeof MODS === 'undefined') ? true : Boolean(MODS.rebalance_hint);
  const showValRef = (typeof MODS === 'undefined') ? true : Boolean(MODS.valuation_ref);
  const rebalBand = (PAR && PAR.rebalance_band_pp != null) ? Number(PAR.rebalance_band_pp) : 5;
  const has5Class = !!(TGT.allocation && typeof TGT.allocation === 'object' && Object.keys(TGT.allocation).length && _assetTotal > 0);
  let worst5 = null, need5 = null, allocSummary5 = '';
  if(has5Class){
    const catNames = [['equity','权益'],['bond','债券'],['gold','黄金'],['cash','现金'],['other','其他']];
    const byCat = {equity:0, bond:0, gold:0, cash:0, other:0};
    _assets.forEach(a => { const c = assetCat(a); byCat[c] = (byCat[c] || 0) + (Number(a.value) || 0); });
    const activeCats = catNames.filter(([k]) => Number(TGT.allocation[k]) > 0 || byCat[k] > 0);
    allocSummary5 = activeCats.map(([k, lbl]) => {
      const curP = byCat[k] / _assetTotal * 100;
      const tgtP = Number(TGT.allocation[k]) || 0;
      const diff = curP - tgtP;
      if(!worst5 || Math.abs(diff) > Math.abs(worst5.diff)) worst5 = {lbl, diff};
      if(!need5 || diff < need5.diff) need5 = {lbl, diff};
      return `${lbl} ${curP.toFixed(0)}%/${tgtP}%`;
    }).join(' · ');
  }
  let todo, tone='';
  if(!showRebal){
    todo = `当前总资产 ${_f0(_assetTotal)}，按既定计划记录与复盘`;
    tone = '';
  } else if(_assetTotal <= 0 || equityPct == null){
    todo = '尚未配置持仓，添加持仓后将按目标配比给出操作建议';
    tone = '';
  } else if(has5Class && worst5){
    if(Math.abs(worst5.diff) <= 1){
      todo = '各类别配置均衡（最大偏离 ≤1pp），按既定计划定投。';
      tone = 'ok';
    } else if(worst5.diff > 0){
      tone = (rebalBand > 0 && worst5.diff > rebalBand) ? 'warn' : '';
      todo = `按既定计划固定金额定投。${worst5.lbl}超配 ${worst5.diff.toFixed(1)}pp，后续新增资金优先补${need5 && need5.diff < -0.5 ? need5.lbl : '低配类别'}。`;
    } else {
      tone = (rebalBand > 0 && Math.abs(worst5.diff) > rebalBand) ? 'warn' : '';
      todo = `按既定计划固定金额定投。${worst5.lbl}低配 ${Math.abs(worst5.diff).toFixed(1)}pp，后续新增资金优先回补${worst5.lbl}。`;
    }
  } else if(Math.abs(dev)<=1){
    todo=bondBase>0
      ? `权益已回到目标 ${s.target_pct}%（当前 ${equityPct}%），维持既定定投节奏`
      : `权益已回到目标 ${s.target_pct}%（当前 ${equityPct}%），维持既定配置`;
    tone='ok';
  }
  else if(rebalBand > 0 && dev < -rebalBand){ todo=`${dcaPhrase}。权益低配 ${Math.abs(dev).toFixed(1)}pp，靠新增资金自然回补`; tone='warn'; }
  else if(rebalBand > 0 && dev > rebalBand){ todo=`权益超配 ${dev.toFixed(1)}pp，新增资金可优先补低配类别`; tone='warn'; }
  else if(dev<0){ todo=`${dcaPhrase}。距目标还差 ${Math.abs(dev).toFixed(1)}pp`; }
  else { todo=`${dcaPhrase}。已超目标 ${dev.toFixed(1)}pp，暂不加码`; tone='warn'; }
  const t=document.getElementById('actTitle');
  t.textContent = (showRebal && !has5Class && equityPct != null) ? ((s.note && String(s.note).trim()) || todo) : todo;
  t.className='act-title '+tone;
  t.classList.toggle('has-money', !showRebal);
  const actCard=t.closest('.act-card');
  if(actCard){ actCard.classList.toggle('is-warn', tone==='warn'); actCard.classList.toggle('is-ok', tone==='ok'); }
  document.getElementById('sigHint').textContent='更新于 '+(s.as_of || (DATA.meta && DATA.meta.as_of) || '—');
  const actTodos=document.getElementById('actTodos');
  if(actTodos){
    const quickTodos = [];
    const investAssets = (DATA.assets || []).filter(a => assetCat(a) !== 'cash');
    const isDemoAssets = investAssets.some(a => String(a.name || '').includes('示例'));
    if (investAssets.length === 0 || isDemoAssets) {
      quickTodos.push({
        id: 'setup',
        tag: '待办',
        msg: investAssets.length === 0
          ? '尚未录入持仓，可随时配置你的真实持仓与定投计划'
          : '当前仍为示例持仓，请配置你的真实持仓与定投计划',
        action: '初始化持仓 →',
        run: () => { if (window.openInvestSettings) window.openInvestSettings('holdings'); else { const b = document.getElementById('prefsBtn'); if (b) b.click(); } },
      });
    }
    const cfMonths = Number((DATA.cashflow_actual && DATA.cashflow_actual.months) || 0);
    if (cfMonths < 6) {
      quickTodos.push({
        id: 'books',
        tag: '待办',
        msg: cfMonths > 0
          ? `当前记账数据仅 ${cfMonths} 个月，满 6 个月后将自动替代预算基线计算年收支`
          : '尚未导入记账数据，导入满 6 个月账单后将自动统计年收支（当前使用预算基线）',
        action: '前往记账 →',
        run: () => { location.href = '/books'; },
      });
    }
    actTodos.innerHTML = quickTodos.map((q, idx) =>
      `<button type="button" class="notice-pill warn clickable" data-qi="${idx}">` +
        `<span class="ntag">${esc(q.tag)}</span>` +
        `<span>${esc(q.msg)}</span>` +
        `<span class="nact">${esc(q.action)}</span>` +
      `</button>`
    ).join('');
    actTodos.querySelectorAll('.notice-pill[data-qi]').forEach(btn => {
      btn.addEventListener('click', () => {
        const item = quickTodos[Number(btn.dataset.qi)];
        if (item && typeof item.run === 'function') item.run();
      });
    });
  }
  const dcaItems = ((DATA.dca && DATA.dca.items) || []).filter(i => Number(i.amount) > 0);
  const mCfg = RULES.monthly || {};
  const dcaTotal = dcaItems.length
    ? dcaItems.reduce((sum, i) => sum + Number(i.amount || 0), 0)
    : (Number(mCfg.base_equity || 0) + Number(mCfg.bond || 0));
  const pauseBondHint = !has5Class && String(s.note || '').includes('暂停债券定投')
    && dcaItems.some(i => {
      const matched = _assets.find(a => (i.fund_code && a.fund_code === i.fund_code) || (i.key && a.key === i.key) || a.name === i.name);
      return matched && assetCat(matched) === 'bond';
    });
  const dcaDesc = dcaItems.length
    ? dcaItems.map(i => `${esc(i.name)} ${_f0(i.amount)}`).join(' · ') + (pauseBondHint ? '（已配置计划，可按上方建议暂缓债券）' : '')
    : `权益 ${_f0(mCfg.base_equity || 0)} · 债券 ${_f0(mCfg.bond || 0)}`;
  const dcaDay = (DATA.dca && DATA.dca.day) || 1;
  const valParts = [];
  if(showValRef){
    if(s.hs300_pe != null) valParts.push(`沪深300 PE ${s.hs300_pe}（${s.hs300_pct}%分位）`);
    if(s.div_yield != null) valParts.push(`中证红利股息率 ${s.div_yield}%（${s.div_pct}%分位）`);
  }
  let allocSigHtml = '';
  if(showRebal){
    if(has5Class){
      const ok = worst5 && Math.abs(worst5.diff) <= Math.max(1, rebalBand || 5);
      const badge = worst5 ? (Math.abs(worst5.diff) <= 1 ? '✓ 均衡' : `${worst5.lbl}${worst5.diff > 0 ? '超' : '缺'} ${Math.abs(worst5.diff).toFixed(1)}pp`) : '—';
      allocSigHtml = `<div class="sig"><span class="sig-k">配置偏离</span><span class="sig-v">${allocSummary5}</span><span class="sig-a ${ok?'ok':''}">${badge}</span></div>`;
    } else if(equityPct == null){
      allocSigHtml = `<div class="sig"><span class="sig-k">权益占比</span><span class="sig-v">暂无持仓 / 目标 ${s.target_pct}%</span><span class="sig-a">待配置</span></div>`;
    } else {
      allocSigHtml = `<div class="sig"><span class="sig-k">权益占比</span><span class="sig-v">${equityPct}% / 目标 ${s.target_pct}%</span><span class="sig-a ${Math.abs(dev)<=1?'ok':''}">${Math.abs(dev)<=1?'✓ 已达标':(dev<0?`还差 ${Math.abs(dev).toFixed(1)}pp`:`超 ${dev.toFixed(1)}pp`)}</span></div>`;
    }
  }
  document.getElementById('signals').innerHTML=
    allocSigHtml +
    `<div class="sig is-dca"><span class="sig-k">${pauseBondHint ? '已配定投' : `每月 ${dcaDay} 日`}</span><span class="sig-v">${dcaDesc}</span><span class="sig-a">${_f0(dcaTotal)}/月</span></div>` +
    (valParts.length ? `<div class="sig"><span class="sig-k">大盘估值参考</span><span class="sig-v">${valParts.join(' · ')}</span><span class="sig-a">仅供参考</span></div>` : '');

  const noticesEl = document.getElementById('sigNotices');
  if(noticesEl){
    const renderNoticePills = () => {
      const pills = [];
      if(DATA.reconcile_alert && DATA.reconcile_alert.alert && DATA.reconcile_alert.message){
        const recMonth = DATA.reconcile_alert.month || '';
        pills.push({
          tag: '对账',
          msg: DATA.reconcile_alert.message,
          cls: 'warn',
          action: '去校准 →',
          dismissMonth: recMonth,
          run: () => {
            if (typeof openCalModal === 'function') {
              calMode = 'reconcile';
              document.querySelectorAll('#calTabs button').forEach(x => x.classList.toggle('on', x.dataset.mode === 'reconcile'));
              openCalModal();
            }
          },
        });
      }
      if(DATA.cashflow_actual && DATA.cashflow_actual.core_spend_alert && DATA.cashflow_actual.core_spend_note){
        pills.push({ tag: '消费', msg: DATA.cashflow_actual.core_spend_note, cls: 'warn' });
      }
      noticesEl.innerHTML = pills.map((p, idx) => p.run
        ? `<div class="notice-pill ${p.cls}" style="align-items:center"><span class="ntag">${p.tag}</span><span class="nmsg">${esc(p.msg)}</span><span class="nacts">${p.dismissMonth ? `<button type="button" class="ndismiss-btn" data-di="${idx}" title="关闭本月对账提醒，下个新账单月若再有偏差仍会提示">忽略本月</button>` : ''}<button type="button" class="nact-btn" data-ni="${idx}">${esc(p.action)}</button></span></div>`
        : `<div class="notice-pill ${p.cls}"><span class="ntag">${p.tag}</span><span class="nmsg">${esc(p.msg)}</span></div>`
      ).join('');
      noticesEl.querySelectorAll('.nact-btn[data-ni]').forEach(btn => {
        btn.addEventListener('click', () => {
          const p = pills[Number(btn.dataset.ni)];
          if (p && typeof p.run === 'function') p.run();
        });
      });
      noticesEl.querySelectorAll('.ndismiss-btn[data-di]').forEach(btn => {
        btn.addEventListener('click', async () => {
          const p = pills[Number(btn.dataset.di)];
          if (!p) return;
          btn.disabled = true;
          try {
            const res = await fetch('/api/reconcile/dismiss', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ month: p.dismissMonth }),
            });
            const out = await res.json();
            if (!res.ok || !out.ok) throw new Error((out && out.err) || '操作失败');
            delete DATA.reconcile_alert;
            renderNoticePills();
            if (typeof toast === 'function') toast('已忽略本月对账提醒');
          } catch (err) {
            btn.disabled = false;
            if (typeof toast === 'function') toast('操作失败：' + (err.message || err));
          }
        });
      });
    };
    renderNoticePills();
  }

  const ovCfg = (RULES.overseas || {});
  const enabledRadars = Array.isArray(ovCfg.radars) ? ovCfg.radars : (ovCfg.enable_sp500_radar ? ['sp500'] : []);
  const radarCfgBtn = document.getElementById('radarCfgBtn');
  if(radarCfgBtn){
    radarCfgBtn.dataset.active = enabledRadars.length ? '1' : '0';
    radarCfgBtn.textContent = enabledRadars.length ? `QDII 雷达 (${enabledRadars.length})` : 'QDII 雷达';
  }
  let radarList = Array.isArray(DATA.qdii_radars) ? DATA.qdii_radars.filter(r => r && enabledRadars.includes(r.id)) : [];
  if(!radarList.length && enabledRadars.includes('sp500') && DATA.sp500_window){
    radarList = [{id:'sp500', name:'标普500', has_otc:true, ...DATA.sp500_window}];
  }
  const radarsEl = document.getElementById('qdiiRadars');
  if(radarsEl){
    if(radarList.length){
      const chevSvg = '<svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>';
      radarsEl.hidden = false;
      radarsEl.innerHTML = radarList.map(spw => {
        const iconSvg = spw.open
          ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M9 12l2 2 4-4"/></svg>'
          : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/></svg>';
        const showOtc = spw.has_otc !== false || (spw.otc_all || []).length > 0;
        const otcRows = (spw.otc_all || []).map(x => {
          const hit = (spw.otc_hits || []).some(k => k.code === x.code);
          const limTxt = (x.status === '开放申购' && x.limit <= 0) ? '不限额' : (x.status.includes('暂停') || x.status.includes('封闭') ? x.status : `¥${fmt(x.limit)}/天`);
          return `<tr class="${hit?'sp-hit':(x.status.includes('暂停')?'sp-pause':'')}"><td>${esc(x.name)}</td><td>${esc(x.code)}</td><td class="num">${esc(limTxt)}</td></tr>`;
        }).join('') || '<tr><td colspan="3" style="color:var(--ink3)">暂无场外数据（点刷新行情拉取）</td></tr>';
        const etfRows = (spw.etf_all || []).map(x => {
          const hit = (spw.etf_hits || []).some(k => k.code === x.code);
          return `<tr class="${hit?'sp-hit':''}"><td>${esc(x.name)}</td><td class="num">${x.price!=null?x.price.toFixed(3):'—'}</td><td class="num">${x.premium_pct!=null?(x.premium_pct>=0?'+':'')+x.premium_pct.toFixed(2)+'%':'—'}</td></tr>`;
        }).join('') || '<tr><td colspan="3" style="color:var(--ink3)">暂无场内数据（点刷新行情拉取）</td></tr>';
        const otcBlock = showOtc ? `<div class="sp500-sub"><h4>场外 QDII 限额（阈值 ≥¥${fmt(spw.min_daily||300)}/天）</h4><table><thead><tr><th>基金</th><th>代码</th><th class="num">状态/限额</th></tr></thead><tbody>${otcRows}</tbody></table></div>` : '';
        const etfBlock = `<div class="sp500-sub"><h4>场内 ETF 溢价（阈值 ≤+${Number(spw.max_premium_pct!=null?spw.max_premium_pct:1).toFixed(1)}%）</h4><table><thead><tr><th>ETF</th><th class="num">现价</th><th class="num">较上日净值溢价</th></tr></thead><tbody>${etfRows}</tbody></table></div>`;
        return `<details class="sp500-radar${spw.open?' is-open':''}"${spw.open?' open':''}><summary>${iconSvg}<span>${esc(spw.summary || ((spw.name || 'QDII') + ' 雷达'))}</span><span class="sp-right">${spw.checked_at ? esc(spw.checked_at.slice(5,16)) + ' 检查 · ' : ''}展开明细</span>${chevSvg}</summary><div class="sp500-body">${otcBlock}${etfBlock}</div></details>`;
      }).join('');
    } else {
      radarsEl.hidden = true;
      radarsEl.innerHTML = '';
    }
  }
}
renderSignalsAndRadars();

/* ---- stress test ---- */
{
  const s=DATA.signal, base=DATA.hero.fi_base || DATA.hero.net_worth;
  const eqVal=(DATA.assets||[]).filter(x=>assetCat(x)==='equity').reduce((acc,x)=>acc+(Number(x.value)||0),0);
  const eqShare=base>0?Math.min(1,eqVal/base):0;
  const nonEqVal=Math.max(0,base-eqVal);
  const has5Class=!!(TGT.allocation && typeof TGT.allocation === 'object' && Object.keys(TGT.allocation).length);
  const allTotal=(DATA.assets||[]).reduce((acc,x)=>acc+(Number(x.value)||0),0);
  const ratioBefore=has5Class ? (allTotal>0 ? eqVal/allTotal*100 : 0) : eqShare*100;
  const targetPct=(s && s.target_pct != null) ? s.target_pct : 90;
  const anxDrop=eqShare ? 30/eqShare : 40.6;   // 可投资金 −30% 对应的权益跌幅
  const scaleTicks=[5,20,30,50].map(v=>{
    const r=(v-5)/45;
    const pos=v===5?'left:0':v===50?'right:0':`left:calc(8px + (100% - 16px) * ${r.toFixed(6)});transform:translateX(-50%)`;
    return `<span style="${pos}">−${v}%</span>`;
  }).join('');
  document.getElementById('stress').innerHTML=`
    <div class="stress-ctl">
      <div class="stress-lab">假设权益下跌 <b id="sDrop">30%</b></div>
      <input id="sRange" type="range" min="5" max="50" step="1" value="30" aria-label="假设权益下跌幅度">
      <div class="stress-scale">${scaleTicks}</div>
    </div>
    <div id="sRows"></div>
    <p class="note" id="sAnx"></p>`;
  function renderStress(d){
    document.getElementById('sDrop').textContent=d+'%';
    const loss=eqVal*d/100, after=Math.max(0,base-loss), acct=base>0 ? (loss/base*100) : 0;
    const eqAfter=eqVal*(1-d/100);
    const refAfter=has5Class ? Math.max(0,allTotal-loss) : (eqAfter+nonEqVal);
    const ratio=refAfter>0 ? (eqAfter/refAfter*100) : 0;
    const buy=Math.max(0, refAfter*targetPct/100 - eqAfter);
    const rows=[
      ['浮亏', `${_f0(loss)}`],
      ['剩余可投资金', `${_f0(after)}（−${acct.toFixed(1)}%）`],
      ['权益占比', `${ratioBefore.toFixed(1)}% → ${ratio.toFixed(1)}%`],
      ['回补到目标', buy>0 ? `需买入权益 ${_f0(buy)}` : '无需回补'],
    ];
    document.getElementById('sRows').innerHTML=rows.map(([k,v])=>
      `<div class="sig"><span class="sig-k">${k}</span><span class="sig-v">${v}</span></div>`).join('');
    const gap=anxDrop-d;
    document.getElementById('sAnx').innerHTML= gap<=0
      ? `焦虑线：可投资金 −30% ≈ 权益跌 ${anxDrop.toFixed(1)}%，<b style="color:var(--s2)">已跌破 ${Math.abs(gap).toFixed(1)}pp</b>`
      : `焦虑线：可投资金 −30% ≈ 权益跌 ${anxDrop.toFixed(1)}%，距触发还有 ${gap.toFixed(1)}pp（权益再跌 ${gap.toFixed(1)}%）`;
  }
  document.getElementById('sRange').addEventListener('input', e=>renderStress(+e.target.value));
  renderStress(30);
}
