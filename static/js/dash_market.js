const rbtn=document.getElementById('refreshBtn');
const rlbl=rbtn.querySelector('.btn-label');
const rico=rbtn.querySelector('.ico-refresh');
rlbl.textContent='刷新行情';
async function doRefresh(opts={}){
  const auto = !!opts.auto;
  if(rbtn.dataset.busy) return;
  rbtn.dataset.busy='1';
  rlbl.textContent=auto?'自动更新中…':'更新中…';
  if(rico) rico.classList.add('spin');
  if(!auto) toast('正在抓取行情与净值…', 15000);
  const t0=Date.now();
  try{
    const res=await fetch(auto?'/api/refresh?auto=1':'/api/refresh',{method:'POST'});
    if(res.status===404||res.status===405){ if(!auto) location.reload(); return; }
    const j=await res.json();
    if(!j.ok) throw new Error(j.err||'刷新失败');
    if(auto){
      try{ sessionStorage.setItem('fplan-auto-refresh-ts', String(Date.now())); }catch(e){}
      rlbl.textContent='刷新行情';
      if(rico) rico.classList.remove('spin');
      delete rbtn.dataset.busy;
      if(!j.skipped && j.changed){
        if(j.data) applyDashRefresh(j.data);
        else location.reload();
        toast('行情已自动更新');
      }
      return;
    }
    rlbl.textContent='刷新行情';
    if(rico) rico.classList.remove('spin');
    delete rbtn.dataset.busy;
    if(j.data) applyDashRefresh(j.data);
    else setTimeout(()=>location.reload(), 450);
    toast(`更新完成（${((Date.now()-t0)/1000).toFixed(1)}s）`);
  }catch(e){
    if(auto){
      rlbl.textContent='刷新行情';
      if(rico) rico.classList.remove('spin');
      delete rbtn.dataset.busy;
      return;
    }
    toast('刷新失败：'+e.message, 3500);
    rlbl.textContent='刷新失败';
    if(rico) rico.classList.remove('spin');
    setTimeout(()=>{rlbl.textContent='刷新行情'; delete rbtn.dataset.busy;},1500);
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
  const yHead = '昨日收益<small>按净值日</small>';

  const head=`<div class="hold-row hold-head">
    <span>名称</span><span title="指数点位/涨跌幅；股票指数实时，债券指数为最近交易日收盘">指数</span><span>我的市值</span><span>估值</span>
    <span class="hold-pct">历史分位</span><span class="hold-yhead">${yHead}</span><span>持有收益</span></div>`;

  const rows = DATA.assets.filter(a=>a.fund_code).map(a=>{
    const mkt = a.index ? ALL.find(r=>r.code===a.index) : null;
    let meta='—';
    if(mkt && mkt.pe!=null){ meta=`PE ${mkt.pe}`; if(mkt.div!=null) meta+=` · ${mkt.div}%`; }
    const isDiv = mkt && mkt.div_pct !== undefined;
    const pv = mkt ? (isDiv?mkt.div_pct:mkt.pct) : null;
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
    const dc = (mkt && /^(sh|sz|hk|us)/i.test(mkt.code)) ? ` data-code="${mkt.code}"` : '';
    const dv = ` data-shares="${a.shares||0}" data-nav="${a.nav||0}" data-nav-idx="${a.nav_index||0}" data-pending="${a.pending||0}"`;
    const idx = mkt
      ? `<span class="hold-idx">
          <span class="mkt-v">${mkt.close!=null?fmt2(mkt.close):'—'}</span>
          <span class="mkt-c ${mkt.chg>0?'up':(mkt.chg<0?'down':'')}">${mkt.chg!=null?`${mkt.chg>=0?'+':''}${mkt.chg.toFixed(2)}%`:'—'}</span>
        </span>`
      : `<span class="hold-idx"><span class="mkt-v">—</span></span>`;
    return `<div class="hold-row"${dc}${dv} data-fund="${esc(a.fund_code||'')}" title="点击快捷校准 ${esc(a.name)}">
      <span class="hold-name">${esc(a.name)}<small>${esc(a.fund_code||'')}</small></span>${idx}
      <span class="hold-val" title="${a.nav_date?`净值基准 ${a.nav_date}`:''}"><span class="val-num">${fmt2(a.value)}</span><small class="est-sub"></small></span>
      <span class="hold-meta">${meta}</span>${bar}
      <span class="hold-yest ${ycls}" title="${a.nav_date?`净值日 ${a.nav_date}`:''}"><span class="y-num">${num(a.yesterday_pnl)}</span><small class="y-date ${a.nav_date&&newestNav&&a.nav_date!==newestNav?'stale':''}">${a.nav_date?a.nav_date.slice(5):''}</small></span>
      <span class="hold-ret ${hpCls}">${num(hp)}${rTxt}</span></div>`;
  }).join('');

  const mktEl = document.getElementById('market');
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
    ['累计投入本金', '¥'+fmt2(totalCost), ''],
    ['当前投资市值', '¥'+fmt2(fiBaseLive), ''],
    ['累计持有盈亏', `${pnl>=0?'+':'-'}¥${fmt2(Math.abs(pnl))} (${pnlPct>=0?'+':''}${pnlPct.toFixed(2)}%)`, pnlCls],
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
    chartEl.innerHTML = '<p class="note" style="margin:4px 0 0">自 2026-12 起每月自动追加净资产、FI 基数与投入本金快照；满 2 个月后自动绘出累计走势对比图。</p>';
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
  const gy = [0, maxY/2, maxY].map(v => `<line x1="${L}" y1="${y(v)}" x2="${W-R}" y2="${y(v)}" stroke="var(--grid)"/><text class="pv-svg" x="${L-6}" y="${y(v)+3}" text-anchor="end" font-size="10" fill="var(--ink2)">${(v/1e4).toFixed(1)}万</text>`).join('');
  const pathOf = key => hist.map((p,i)=>`${i?'L':'M'}${x(i).toFixed(1)},${y(p[key]||0).toFixed(1)}`).join(' ');
  const xTicks = hist.map((p,i) => (i===0 || i===hist.length-1 || i%Math.max(1,Math.floor(hist.length/5))===0)
    ? `<text x="${x(i)}" y="${H-6}" text-anchor="middle" font-size="10" fill="var(--ink2)">${p.month.slice(2)}</text>` : '').join('');
  chartEl.innerHTML = `<svg viewBox="0 0 ${W} ${H}"><path d="${pathOf('cost')}" fill="none" stroke="var(--s2)" stroke-width="1.5" stroke-dasharray="4 4"/>${gy}${xTicks}<path d="${pathOf('net_worth')}" fill="none" stroke="var(--s1)" stroke-width="2"/><path d="${pathOf('fi_base')}" fill="none" stroke="var(--s3)" stroke-width="2"/></svg>`;
  if(noteEl) noteEl.textContent = '基于支付宝投资记录估算，不代表全账户实际年化收益；仅在现金流与当前持仓成本偏差 ≤25% 且跨度 ≥14 天时计算。';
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
        const sh=+row.dataset.shares, nav=+row.dataset.nav, ni=+row.dataset.navIdx, pend=+(row.dataset.pending||0);
        if(sub && price && sh>0 && nav>0 && ni>0){
          const est=sh*nav*price/ni+pend;
          sub.textContent='估 '+fmt2(est);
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
function applyDashRefresh(freshData){
  if(!freshData || typeof freshData !== 'object') return false;
  Object.assign(DATA, freshData);
  if(typeof renderHeaderMeta === 'function') renderHeaderMeta();
  if(typeof renderSidebarBadgesDash === 'function') renderSidebarBadgesDash();
  if(typeof renderHeroLive === 'function') renderHeroLive();
  if(typeof renderHoldingsMarket === 'function') renderHoldingsMarket();
  if(typeof renderHistoryPills === 'function') renderHistoryPills();
  if(typeof renderSignalsAndRadars === 'function') renderSignalsAndRadars();
  loadLiveQuotes(false);
  return true;
}

function renderSignalsAndRadars(){
  if(!DATA.signal) return;
  const s=DATA.signal;
  // 用当前资产值现算权益占比，避免与显示的市值脱节
  const _assets = DATA.assets || [];
  const _eq = _assets.filter(x => assetCat(x) === 'equity').reduce((acc, x) => acc + (Number(x.value) || 0), 0);
  const _bd = _assets.filter(x => assetCat(x) === 'bond').reduce((acc, x) => acc + (Number(x.value) || 0), 0);
  const equityPct = (_eq + _bd) ? +(_eq / (_eq + _bd) * 100).toFixed(1) : s.equity_pct;
  const dev=equityPct-s.target_pct;
  const exitTarget=Math.round(TGT.equity_ratio*(TGT.hs300_share_of_equity*(PAR.exit_hs300_scale||0.5)+(1-TGT.hs300_share_of_equity))*100);
  const bondBase=(RULES.monthly && (RULES.monthly.bond>0 ? RULES.monthly.bond : RULES.monthly.normal_bond)) || 500;
  const dcaPhrase = '固定金额定投';
  let todo, tone='';
  if(s.exit_on){
    todo = equityPct > exitTarget + 0.5
      ? `触发 L4 止盈：把权益从 ${equityPct}% 降到 ${exitTarget}%`
      : `L4 止盈生效中：权益目标 ${exitTarget}%（当前 ${equityPct}%），分位回落到 <${PAR.exit_low_pct||50}% 再恢复 ${Math.round((TGT.equity_ratio||0.9)*100)}%`;
    tone='warn';
  }
  else if(Math.abs(dev)<=1){
    todo=`权益已回到目标 ${s.target_pct}%（当前 ${equityPct}%），可以把债券定投恢复为 ¥${fmt(bondBase)}/月`;
    tone='ok';
  }
  else if(dev<-5){ todo=`${dcaPhrase}。权益低配 ${Math.abs(dev).toFixed(1)}pp，靠新增资金自然回补`; }
  else if(dev>5){ todo=`权益超配 ${dev.toFixed(1)}pp，新增资金优先补债券，12 月再平衡回目标`; tone='warn'; }
  else if(dev<0){ todo=`${dcaPhrase}。距目标还差 ${Math.abs(dev).toFixed(1)}pp`; }
  else { todo=`${dcaPhrase}。已超目标 ${dev.toFixed(1)}pp，暂不加码`; tone='warn'; }
  const t=document.getElementById('actTitle');
  t.textContent=todo; t.className='act-title '+tone;
  const actCard=t.closest('.act-card');
  if(actCard){ actCard.classList.toggle('is-warn', tone==='warn'); actCard.classList.toggle('is-ok', tone==='ok'); }
  document.getElementById('sigHint').textContent='更新于 '+s.as_of+(s.l4_as_of?` · L4 按 ${s.l4_as_of.slice(5)} 决策日`:'');
  const _now=new Date();
  const _cur=_now.getFullYear()+'-'+String(_now.getMonth()+1).padStart(2,'0');
  const todos=(DATA.checklist||[]).map((c,i)=>({c,i})).filter(({c})=>{
    if(!c.todo && c.status==='done') return false;
    if(c.due){
      if(c.status==='done') return c.due===_cur;  // 本月完成的保留成绿胶囊
      return c.due<=_cur;                         // 本月及逾期未办的显示
    }
    return true;
  });
  const actTodos=document.getElementById('actTodos');
  if(actTodos){
    actTodos.innerHTML = todos.length
      ? `<span class="t">本月待办</span>` + todos.map(({c,i})=>{
          const done=c.status==='done';
          return `<button class="chip ${done?'done':''}" data-i="${i}" data-done="${done}" title="${esc(done?'已完成，点击撤销':c.text)}">${done?'✓ ':''}${esc(c.short||c.text)}</button>`;
        }).join('')
      : '';
    actTodos.querySelectorAll('.chip').forEach(btn=>{
      btn.addEventListener('click', async ()=>{
        const i=+btn.dataset.i, done=btn.dataset.done!=='true';
        btn.disabled=true;
        try{
          const res=await fetch('/api/checklist',{
            method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({index:i,done}),
          });
          const out=await res.json();
          if(!out.ok) throw new Error(out.err||'保存失败');
          const c=DATA.checklist[i];
          c.status=done?'done':'pending';
          btn.dataset.done=String(done);
          btn.classList.toggle('done',done);
          btn.textContent=(done?'✓ ':'')+(c.short||c.text);
          btn.title=done?'已完成，点击撤销':c.text;
          const sb = DATA.sidebar_badges || {};
          sb.invest_todos = Math.max(0, (sb.invest_todos || 0) + (done ? -1 : 1));
          const ib = document.getElementById('navInvestBadge');
          if(ib){
            const b = formatInvestBadge(sb);
            ib.hidden = b.n <= 0;
            if(b.n > 0){
              ib.textContent = b.text;
              ib.classList.toggle('alert', b.alert);
              ib.title = b.title;
            }
          }
        }catch(e){
          btn.title='保存失败：'+e.message;
        }finally{
          btn.disabled=false;
        }
      });
    });
  }
  document.getElementById('signals').innerHTML=`
    <div class="sig"><span class="sig-k">沪深300</span><span class="sig-v">PE ${s.hs300_pe} · 历史分位 ${s.hs300_pct}%${s.hs300_as_of?`（${s.hs300_as_of.slice(5)} ${s.hs300_basis||'日频'}）`:''}</span><span class="sig-a">${s.exit_on?'L4 生效 · 停买转债/货基':`固定 ¥${fmt(s.hs300_amt)}/月`}</span></div>
    <div class="sig"><span class="sig-k">中证红利</span><span class="sig-v">股息率 ${s.div_yield}% · 历史分位 ${s.div_pct}%</span><span class="sig-a">固定 ¥${fmt(s.div_amt)}/月</span></div>
    <div class="sig"><span class="sig-k">权益占比</span><span class="sig-v">${equityPct}% / 目标 ${s.target_pct}%</span><span class="sig-a ${Math.abs(dev)<=1?'ok':''}">${Math.abs(dev)<=1?'✓ 已达标':(dev<0?`还差 ${Math.abs(dev).toFixed(1)}pp`:`超 ${dev.toFixed(1)}pp`)}</span></div>`;

  const noticesEl = document.getElementById('sigNotices');
  if(noticesEl){
    const pills = [];
    if(s.note) pills.push(['策略', s.note, 'info']);
    if(DATA.reconcile_alert && DATA.reconcile_alert.alert && DATA.reconcile_alert.message){
      pills.push(['对账', DATA.reconcile_alert.message, 'warn']);
    }
    if(DATA.cashflow_actual && DATA.cashflow_actual.core_spend_alert && DATA.cashflow_actual.core_spend_note){
      pills.push(['消费', DATA.cashflow_actual.core_spend_note, 'warn']);
    }
    noticesEl.innerHTML = pills.map(([tag, msg, cls]) =>
      `<div class="notice-pill ${cls}"><span class="ntag">${tag}</span><span>${esc(msg)}</span></div>`
    ).join('');
  }

  const ovCfg = (RULES.overseas || {});
  const enabledRadars = Array.isArray(ovCfg.radars) ? ovCfg.radars : (ovCfg.enable_sp500_radar ? ['sp500'] : []);
  const radarCfgBtn = document.getElementById('radarCfgBtn');
  if(radarCfgBtn){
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
  const eqShare=EQUITY_PCT/100;
  const bondValue=base*(1-eqShare);
  const targetPct=(s && s.target_pct) || 90;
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
    <p class="note" id="sAnx"></p>
    <div id="sL4"></div>`;
  function renderStress(d){
    document.getElementById('sDrop').textContent=d+'%';
    const loss=base*eqShare*d/100, after=base-loss, acct=loss/base*100;
    const eqAfter=base*eqShare*(1-d/100);
    const ratio=eqAfter/(eqAfter+bondValue)*100;
    const buy=Math.max(0, after*targetPct/100 - eqAfter);
    const rows=[
      ['浮亏', `¥${fmt(loss)}`],
      ['剩余可投资金', `¥${fmt(after)}（−${acct.toFixed(1)}%）`],
      ['权益占比', `${(eqShare*100).toFixed(1)}% → ${ratio.toFixed(1)}%`],
      ['回补到目标', buy>0 ? `需买入权益 ¥${fmt(buy)}` : '无需回补'],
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
  let l4note='';
  const l4=DATA.market && DATA.market.l4;
  if(l4 && l4.trigger_close!=null){
    const baseEq=TGT.equity_ratio||0.9, hsSh=TGT.hs300_share_of_equity||0.7, hsSc=PAR.exit_hs300_scale??0.5;
    const hi=PAR.exit_high_pct||80, tgt=Math.round(baseEq*(hsSh*hsSc+(1-hsSh))*100);
    const sigPct=(s && s.l4_pct!=null? s.l4_pct : l4.pct);
    const basis=(s && s.l4_as_of)? ` ${s.l4_as_of.slice(5)} 决策日` : '';
    const done=(sigPct!=null && sigPct>hi);
    l4note=`<p class="note" style="color:var(--s2)">L4 止盈（上涨触发，按${basis||'决策日'}分位）：分位 ${sigPct}% → >${hi}% 约对应 ${fmt2(l4.trigger_close)} 点（按最新 PE 估算，较现价 ${l4.upside_pct>=0?'+':''}${l4.upside_pct}%）`+
      (done?`，已触发，权益目标 ${tgt}%。`:`，届时权益目标 ${tgt}%。`)+`</p>`;
  }
  document.getElementById('sL4').innerHTML=l4note;
}
