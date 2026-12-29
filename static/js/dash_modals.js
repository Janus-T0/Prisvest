/* ---- calibrate modal ---- */
const calModal=document.getElementById('calibrateModal'), calForm=document.getElementById('calForm'), calSaveBtn=document.getElementById('calSave');
let calMode='trade';
const getFunds = () => (DATA.assets || []).filter(a => a.fund_code);
const _fundInfoCache = {};
async function lookupFundInfo(code){
  const c = typeof normalizeAssetCode === 'function' ? normalizeAssetCode(code) : String(code || '').trim().toUpperCase();
  const valid = typeof isValidAssetCode === 'function' ? isValidAssetCode(c) : /^\d{6}$/.test(c);
  if(!valid) return null;
  if(_fundInfoCache[c]) return _fundInfoCache[c];
  try{
    const res = await fetch('/api/fund_info?code=' + encodeURIComponent(c));
    if(!res.ok) return null;
    const j = await res.json();
    if(j && j.ok && j.info){ _fundInfoCache[c] = j.info; return j.info; }
  }catch(e){}
  return null;
}
function renderCalForm(preFund){
  const FUNDS = getFunds();
  const calBox = calModal && calModal.querySelector ? calModal.querySelector('.box') : null;
  if(calBox && calBox.classList) calBox.classList.toggle('is-wide', calMode==='add_fund');
  if(calSaveBtn) {
    calSaveBtn.textContent = calMode==='bonus' ? '去记申购' : '保存';
    calSaveBtn.disabled = false;
  }
  if(calMode==='emergency'){
    const cashVal = CASH ? (CASH.value || 0) : 0;
    const debtVal = h.debt || 0;
    const moSpend = (DATA.cashflow && DATA.cashflow.spend) ? DATA.cashflow.spend / 12 : 0;
    calForm.innerHTML=`
      <label>应急金（${_cu()}）<input id="cfEmCash" type="number" step="0.01" min="0" value="${cashVal}"></label>
      <div id="cfEmPreview" style="font-size:12px;color:var(--ink2);margin-top:4px"></div>`;
    const emCashEl = document.getElementById('cfEmCash');
    const prevEl = document.getElementById('cfEmPreview');
    const updPrev = () => {
      if(!prevEl) return;
      if(moSpend > 0){
        const net = Math.max(0, (parseFloat(emCashEl.value) || 0) - debtVal);
        prevEl.textContent = `按当前月均消费 ${_f0(moSpend)}，约覆盖 ${(net / moSpend).toFixed(1)} 个月`;
      } else {
        prevEl.textContent = '';
      }
    };
    emCashEl.addEventListener('input', updPrev);
    updPrev();
  }else if(calMode==='debt'){
    calForm.innerHTML=`
      <label>负债（${_cu()}）<input id="cfDebtOnly" type="number" step="0.01" min="0" value="${h.debt||0}"></label>`;
  }else if(calMode==='trade'){
    if(!FUNDS.length){
      calForm.innerHTML='<p class="hint">暂无持仓基金，请先在持仓列表点击「+ 新增基金」或「投资设置」添加持仓。</p>';
      if(calSaveBtn) calSaveBtn.disabled = true;
      return;
    }
    const opts=FUNDS.map(f=>`<option value="${esc(f.fund_code)}">${esc(f.name)} (${esc(f.fund_code)})</option>`).join('');
    const nowLocal=new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,16).replace('T',' ');
    calForm.innerHTML=`
      <label>基金<select id="cfFund">${opts}</select></label>
      <label>方向<select id="cfAction"><option value="buy">买入 / 申购（按下一交易日净值/收盘价确认）</option><option value="sell">卖出 / 赎回（按最新净值/收盘价扣减份额）</option></select></label>
      <label>金额（${_cu()}）<input id="cfAmt" type="number" step="0.01" placeholder="例如 1000"></label>
      <label>下单时间（可选）<input id="cfTime" type="text" value="${nowLocal}"></label>`;
    if(preFund) document.getElementById('cfFund').value=preFund;
  }else if(calMode==='reconcile'){
    if(!FUNDS.length){
      calForm.innerHTML='<p class="hint">暂无持仓基金，请先在持仓列表点击「+ 新增基金」或「投资设置」添加持仓。</p>';
      if(calSaveBtn) calSaveBtn.disabled = true;
      return;
    }
    const selFund = FUNDS.find(f=>f.fund_code===preFund) || FUNDS[0];
    const opts=FUNDS.map(f=>`<option value="${esc(f.fund_code)}" data-sh="${f.shares||0}" data-cost="${f.cost||0}" ${f===selFund?'selected':''}>${esc(f.name)} (${esc(f.fund_code)})</option>`).join('');
    calForm.innerHTML=`
      <label>基金<select id="cfFund">${opts}</select></label>
      <label>实际份额<input id="cfShares" type="number" step="0.0001" value="${selFund?selFund.shares||0:0}"></label>
      <label>持仓成本（${_cu()}）<input id="cfCost" type="number" step="0.01" placeholder="可选"></label>`;
    document.getElementById('cfFund').addEventListener('change', e=>{
      const o=e.target.selectedOptions[0];
      document.getElementById('cfShares').value=o.dataset.sh||'0';
    });
  }else if(calMode==='add_fund'){
    calForm.innerHTML=`
      <div class="cal-grid2">
        <label><span class="lbl-row">代码 / Ticker<span class="help-q" tabindex="0" role="note" aria-label="说明" data-tip="支持 6 位国内基金代码或美/港股/ETF 代码（如 050025、VOO、2800.HK），输入后自动识别名称、类别与币种。">?</span></span><input id="cfNewCode" type="text" maxlength="16" placeholder="例如 050025 / VOO / 2800.HK"></label>
        <label>基金名称<input id="cfNewName" type="text" placeholder="自动识别，可修改"></label>
        <label>资产类别<select id="cfNewKey">
          <option value="equity">权益</option>
          <option value="bond">债券</option>
          <option value="gold">黄金</option>
          <option value="other">其他</option>
        </select></label>
        <label><span class="lbl-row">跟踪指数<span class="help-q" tabindex="0" role="note" aria-label="说明" data-tip="可选，选择后可按对应指数涨跌提供盘中参考估值。">?</span></span><select id="cfNewIdx">
          <option value="none">无（按净值日更新）</option>
          <option value="sh000300">沪深300 (sh000300)</option>
          <option value="sh000922">中证红利 (sh000922)</option>
          <option value="sh000905">中证500 (sh000905)</option>
          <option value="sh000016">上证50 (sh000016)</option>
          <option value="usINX">标普500 (usINX)</option>
          <option value="usIXIC">纳斯达克 (usIXIC)</option>
          <option value="hkHSI">恒生指数 (hkHSI)</option>
          <option value="H11001">中证全债 (H11001)</option>
        </select></label>
      </div>
      <div class="cal-sec-lbl">持仓与定投（可选）</div>
      <div class="cal-grid2">
        <label><span class="lbl-row">资产币种</span><select id="cfNewCur">${typeof currencyShortOptionsHtml === 'function' ? currencyShortOptionsHtml(_cc()) : '<option value="CNY">CNY</option>'}</select></label>
        <label><span class="lbl-row">已确认份额<span class="help-q" tabindex="0" role="note" aria-label="说明" data-tip="已确认到账的基金份额；新买尚未确认请填 0。">?</span></span><input id="cfNewShares" type="number" step="0.0001" placeholder="0"></label>
        <label><span class="lbl-row">持仓成本<span class="help-q" tabindex="0" role="note" aria-label="说明" data-tip="累计投入该基金的真实本金（含在途申购金额，按所选币种填写），用于计算持有收益与收益率。">?</span></span><input id="cfNewCost" type="number" step="0.01" placeholder="0"></label>
        <label><span class="lbl-row">在途申购<span class="help-q" tabindex="0" role="note" aria-label="说明" data-tip="已扣款但尚未确认份额的申购金额；到确认日刷新行情后会自动按确认净值折算份额并清零在途。">?</span></span><input id="cfNewPending" type="number" step="0.01" placeholder="0"></label>
        <label><span class="lbl-row">月定投金额<span class="help-q" tabindex="0" role="note" aria-label="说明" data-tip="填 0 表示不加入每月自动定投计划。">?</span></span><input id="cfNewDca" type="number" step="10" placeholder="0"></label>
        <label><span class="lbl-row">申购费率 (%)<span class="help-q" tabindex="0" role="note" aria-label="说明" data-tip="输入 6 位代码自动带出主流平台 1 折费率，可按实际购买渠道手改；用于定投及在途确认折算份额。">?</span></span><input id="cfNewFee" type="number" step="0.01" placeholder="0.10"></label>
      </div>`;
    const defIdx = {equity:'sh000300', bond:'H11001'};
    const keyEl = document.getElementById('cfNewKey');
    const idxEl = document.getElementById('cfNewIdx');
    const codeEl = document.getElementById('cfNewCode');
    const nameEl = document.getElementById('cfNewName');
    const basePh = nameEl.placeholder;
    let _lastCode = '';
    let _autoName = '';
    let _autoFee = '';
    let _autoIdx = '';
    let _reqSeq = 0;
    let _curManual = false;
    keyEl.addEventListener('change', e=>{
      const c = (codeEl.value || '').trim();
      if (_autoIdx && (!c || !/^\d{6}$/.test(c))) return;
      idxEl.value = (!c || /^\d{6}$/.test(c)) ? (defIdx[e.target.value] || 'none') : 'none';
    });
    let _lookupTimer = 0;
    const feeEl = document.getElementById('cfNewFee');
    const curEl = document.getElementById('cfNewCur');
    if (curEl) curEl.addEventListener('change', () => { _curManual = true; });
    const normCode = v => (typeof normalizeAssetCode === 'function' ? normalizeAssetCode(v) : String(v || '').trim().toUpperCase());
    const validCode = v => (typeof isValidAssetCode === 'function' ? isValidAssetCode(v) : /^\d{6}$/.test(v));
    const runLookup = async () => {
      const c = normCode(codeEl.value);
      const valid = validCode(c);
      if(!valid || c === _lastCode) return;
      _lastCode = c;
      const seq = ++_reqSeq;
      if(!nameEl.value.trim()) nameEl.placeholder = typeof tr === 'function' ? tr('正在查询名称…') : '正在查询名称…';
      const info = await lookupFundInfo(c);
      if(seq !== _reqSeq) return;
      nameEl.placeholder = basePh;
      if(!info) return;
      if(!nameEl.value.trim() || nameEl.value.trim() === _autoName){
        nameEl.value = info.name;
        _autoName = info.name;
      }
      if(info.category && [...keyEl.options].some(o => o.value === info.category)){
        keyEl.value = info.category;
      }
      idxEl.value = (info.index && [...idxEl.options].some(o => o.value === info.index)) ? info.index : 'none';
      if(curEl && !_curManual && info.currency){
        curEl.value = info.currency;
      }
      if(feeEl && info.fee_rate_pct != null){
        const curFee = feeEl.value.trim();
        if(!curFee || curFee === _autoFee){
          feeEl.value = String(info.fee_rate_pct);
          _autoFee = String(info.fee_rate_pct);
        }
      }
    };
    codeEl.addEventListener('input', () => {
      clearTimeout(_lookupTimer);
      const c = normCode(codeEl.value);
      if (c !== _lastCode) {
        _reqSeq++;
        nameEl.placeholder = basePh;
        if (_autoName && nameEl.value.trim() === _autoName) {
          nameEl.value = '';
          _autoName = '';
        }
        if (feeEl && _autoFee && feeEl.value.trim() === _autoFee) {
          feeEl.value = '';
          _autoFee = '';
        }
        _lastCode = '';
      }
      if (/^\d{6}$/.test(c)) runLookup();
      else if (validCode(c)) _lookupTimer = setTimeout(runLookup, 450);
    });
    codeEl.addEventListener('blur', runLookup);
  }else{
    const defRat = Math.round(((RULES.fi && RULES.fi.ratchet_ratio != null) ? RULES.fi.ratchet_ratio : 0.75) * 100);
    calForm.innerHTML=`
      <label>额外收入 / 奖金（<span class="cur-unit">${_cu()}</span>）<input id="cfBonus" type="number" step="10" value="5000"></label>
      <label>追加投资比例 <b id="cfRatLbl">${defRat}%</b><input id="cfRat" type="range" min="0" max="100" step="5" value="${defRat}"></label>
      <div class="bonus-box" id="cfBonusRes"></div>`;
    const updBonus = () => {
      const gross = Math.max(0, parseFloat(document.getElementById('cfBonus').value) || 0);
      const rawRat = parseFloat(document.getElementById('cfRat').value);
      const rPct = Number.isFinite(rawRat) ? rawRat : 75;
      document.getElementById('cfRatLbl').textContent = rPct + '%';
      const inv = Math.round(gross * rPct / 100);
      const keep = Math.max(0, Math.round(gross - inv));
      const eqFunds = FUNDS.filter(f => assetCat(f) === 'equity');
      const hsFund = FUNDS.find(f => f.key === 'hs300');
      const dvFund = FUNDS.find(f => f.key === 'dividend');
      const rows = [];
      let prefillAmt = inv;
      let prefillCode = FUNDS[0] && FUNDS[0].fund_code;
      if (hsFund && dvFund && TGT.hs300_share_of_equity != null) {
        const hsAmt = Math.round(inv * TGT.hs300_share_of_equity);
        const dvAmt = Math.max(0, inv - hsAmt);
        rows.push([`买入 ${hsFund.name} (${hsFund.fund_code})`, hsAmt]);
        rows.push([`买入 ${dvFund.name} (${dvFund.fund_code})`, dvAmt]);
        prefillAmt = hsAmt;
        prefillCode = hsFund.fund_code;
      } else if (eqFunds.length) {
        const dcaItems = (DATA.dca && DATA.dca.items) || [];
        const matchDca = f => (f.fund_code && dcaItems.find(d => d.fund_code === f.fund_code)) || (f.key && dcaItems.find(d => d.key === f.key)) || dcaItems.find(d => d.name === f.name);
        const dcaW = eqFunds.map(f => Number((matchDca(f) || {}).amount) || 0);
        const dcaSum = dcaW.reduce((a, b) => a + b, 0);
        const valW = eqFunds.map(f => Math.max(0, Number(f.value) || 0));
        const valSum = valW.reduce((a, b) => a + b, 0);
        const weights = dcaSum > 0 ? dcaW : (valSum > 0 ? valW : eqFunds.map(() => 1));
        const wSum = weights.reduce((a, b) => a + b, 0) || 1;
        let left = inv;
        eqFunds.forEach((f, idx) => {
          const share = idx === eqFunds.length - 1 ? Math.max(0, left) : Math.round(inv * weights[idx] / wSum);
          left -= share;
          rows.push([`买入 ${f.name} (${f.fund_code})`, share]);
          if (idx === 0) { prefillAmt = share; prefillCode = f.fund_code; }
        });
      }
      document.getElementById('cfBonusRes').innerHTML =
        `<div class="bonus-row"><span>建议追加投资总额（${rPct}%）</span><strong>${_f0(inv)}</strong></div>` +
        rows.map(([lbl, amt]) => `<div class="bonus-row"><span>${esc(lbl)}</span><strong>${_f0(amt)}</strong></div>`).join('') +
        `<div class="bonus-row"><span>个人留存 / 消费奖励</span><span style="color:var(--ink2)">${_f0(keep)}</span></div>`;
      window._bonusPrefill = prefillAmt;
      window._bonusFundCode = prefillCode;
    };
    document.getElementById('cfBonus').addEventListener('input', updBonus);
    document.getElementById('cfRat').addEventListener('input', updBonus);
    updBonus();
  }
}
function openCalModal(preFund, mode){
  const calTabsEl = document.getElementById('calTabs');
  const calTitleEl = document.getElementById('calTitle');
  const standaloneTitles = {add_fund: '新增基金', emergency: '修改应急金', debt: '修改负债'};
  if(mode && standaloneTitles[mode]){
    calMode = mode;
    if(calTitleEl) calTitleEl.textContent = standaloneTitles[mode];
    if(calTabsEl) calTabsEl.hidden = true;
  } else {
    if(mode) calMode = mode;
    else if(standaloneTitles[calMode]) calMode = 'trade';
    if(calTitleEl) calTitleEl.textContent = '校准 / 记一笔';
    if(calTabsEl) calTabsEl.hidden = false;
    document.querySelectorAll('#calTabs button').forEach(x=>x.classList.toggle('on', x.dataset.mode === calMode));
  }
  renderCalForm(preFund);
  calModal.hidden=false;
  if(calTabsEl && !calTabsEl.hidden && window._syncSegmented) requestAnimationFrame(() => window._syncSegmented());
}
document.getElementById('calBtn').addEventListener('click', ()=>openCalModal());
const addFundBtn = document.getElementById('addFundBtn');
if(addFundBtn) addFundBtn.addEventListener('click', ()=>openCalModal(null, 'add_fund'));
const heroMetricsEl = document.getElementById('heroMetrics');
if(heroMetricsEl){
  heroMetricsEl.addEventListener('click', e=>{
    const hit = e.target.closest('[data-hm]');
    if(hit) openCalModal(null, hit.dataset.hm);
  });
  heroMetricsEl.addEventListener('keydown', e=>{
    const hit = e.target.closest('[data-hm]');
    if((e.key === 'Enter' || e.key === ' ') && hit){
      e.preventDefault();
      openCalModal(null, hit.dataset.hm);
    }
  });
}
const calCloseX = document.getElementById('calCloseX');
if (calCloseX) calCloseX.addEventListener('click', ()=>{ calModal.hidden=true; });
const calCancel = document.getElementById('calCancel');
if (calCancel) calCancel.addEventListener('click', ()=>{ calModal.hidden=true; });
document.getElementById('calTabs').addEventListener('click', e=>{
  const b=e.target.closest('button[data-mode]');
  if(!b) return;
  calMode=b.dataset.mode;
  document.querySelectorAll('#calTabs button').forEach(x=>x.classList.toggle('on', x===b));
  renderCalForm();
});
let _calSaving = false;
calSaveBtn.addEventListener('click', async ()=>{
  if(_calSaving) return;
  if(calMode==='bonus'){
    const FUNDS = getFunds();
    if(!FUNDS.length){ toast('请先添加基金持仓'); return; }
    const amt = window._bonusPrefill || 0;
    const fCode = window._bonusFundCode || (FUNDS[0] && FUNDS[0].fund_code);
    calMode = 'trade';
    document.querySelectorAll('#calTabs button').forEach(x=>x.classList.toggle('on', x.dataset.mode==='trade'));
    renderCalForm(fCode);
    const cfAmt = document.getElementById('cfAmt');
    if(cfAmt && amt>0) cfAmt.value = amt;
    return;
  }
  let payload={mode:calMode};
  if(calMode==='emergency'){
    payload.cash=document.getElementById('cfEmCash').value.trim()||'0';
  }else if(calMode==='debt'){
    payload.debt=document.getElementById('cfDebtOnly').value.trim()||'0';
  }else if(calMode==='trade'){
    const fSel = document.getElementById('cfFund');
    if(!fSel || !fSel.value){ toast('请先添加基金持仓'); return; }
    payload.fund_code=fSel.value;
    payload.action=document.getElementById('cfAction').value;
    payload.amount=document.getElementById('cfAmt').value;
    payload.order_time=document.getElementById('cfTime').value;
  }else if(calMode==='add_fund'){
    payload.fund_code=document.getElementById('cfNewCode').value.trim();
    payload.name=document.getElementById('cfNewName').value.trim();
    payload.key=document.getElementById('cfNewKey').value;
    payload.index=document.getElementById('cfNewIdx').value;
    payload.shares=document.getElementById('cfNewShares').value;
    payload.cost=document.getElementById('cfNewCost').value;
    payload.pending=document.getElementById('cfNewPending').value;
    payload.dca_amount=document.getElementById('cfNewDca').value;
    payload.currency=(document.getElementById('cfNewCur') && document.getElementById('cfNewCur').value) || _cc();
    const rawFeeEl = document.getElementById('cfNewFee');
    if (rawFeeEl && rawFeeEl.value.trim() !== '') payload.fee_rate=(parseFloat(rawFeeEl.value)||0)/100;
  }else{
    payload.fund_code=document.getElementById('cfFund').value;
    payload.shares=document.getElementById('cfShares').value;
    payload.cost=document.getElementById('cfCost').value;
  }
  _calSaving = true;
  calSaveBtn.disabled = true;
  try{
    const res=await fetch('/api/calibrate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const out=await res.json();
    if(!out.ok) throw new Error(out.err||'保存失败');
    calModal.hidden=true;
    toast(calMode==='add_fund'?'已新增基金':calMode==='emergency'?'已更新应急金':calMode==='debt'?'已更新负债':'已保存校准');
    setTimeout(()=>location.reload(), 400);
  }catch(e){
    toast('保存失败：'+e.message, 3000);
    _calSaving = false;
    calSaveBtn.disabled = false;
  }
});

/* ---- Unified Investment Settings modal (holdings + modules + alloc/radar + fire + memo) ---- */
(() => {
  const modal = document.getElementById('prefsModal');
  const openBtn = document.getElementById('prefsBtn');
  const rowsBox = document.getElementById('suAssetRows');
  const optsBox = document.getElementById('radarOpts');
  if (!modal || !openBtn) return;

  let curGoalMode = 'none';
  let curNavFirst = 'invest';
  const navOrderBtns = [...modal.querySelectorAll('#pfNavOrder button[data-norder]')];
  const setNavFirst = k => {
    curNavFirst = k === 'books' ? 'books' : 'invest';
    navOrderBtns.forEach(b => b.classList.toggle('on', b.dataset.norder === curNavFirst));
  };
  navOrderBtns.forEach(b => b.addEventListener('click', () => setNavFirst(b.dataset.norder)));
  let initHoldingsSig = '';
  let initRadarSig = '';
  const tabBtns = [...document.querySelectorAll('#prefsTabs button[data-ptab]')];
  const panes = [...modal.querySelectorAll('.pf-pane[data-ppane]')];
  const modeBtns = [...modal.querySelectorAll('#pfGoalMode button[data-gmode]')];
  const customRow = document.getElementById('pfCustomGoalRow');
  const allocIds = ['pfAllocEq', 'pfAllocBond', 'pfAllocGold', 'pfAllocCash', 'pfAllocOther'];
  const allocSumEl = document.getElementById('pfAllocSum');
  const totalEl = document.getElementById('suTotal');
  const suCashEl = document.getElementById('suCash');
  const fmtYen = v => (typeof fmtMoney0 === 'function' ? fmtMoney0(v) : ('¥' + Math.round(v).toLocaleString('zh-CN')));

  const guessCat = a => {
    if (a.category) return a.category;
    const k = String(a.key || '').toLowerCase();
    if (['hs300', 'dividend', 'overseas', 'equity'].includes(k)) return 'equity';
    if (k === 'bond') return 'bond';
    if (k === 'cash') return 'cash';
    return 'other';
  };
  const findDcaAmt = a => {
    const items = (DATA.dca && DATA.dca.items) || [];
    const hit = (a.fund_code && items.find(i => i.fund_code === a.fund_code))
      || (a.key && items.find(i => i.key === a.key))
      || (a.name && items.find(i => i.name === a.name));
    if (!hit) return 0;
    const isFx = !!(a.currency && a.currency !== _cc());
    if (isFx && hit.orig_amount != null) return hit.orig_amount;
    return hit.amount ?? 0;
  };
  const updateTotals = () => {
    if (!rowsBox) return;
    const rows = [...rowsBox.children];
    const baseC = _cc();
    const loc = (typeof isEn === 'function' && isEn()) ? 'en-US' : 'zh-CN';
    const fmtGroup = (byCur) => {
      const entries = [...byCur.entries()].filter(([, v]) => Math.abs(v) > 0.004);
      if (!entries.length) return fmtYen(0);
      if (entries.length === 1 && entries[0][0] === baseC) return fmtYen(entries[0][1]);
      return entries.map(([c, v]) => c === baseC ? fmtYen(v) : `${c} ${Math.round(v).toLocaleString(loc)}`).join(' + ');
    };
    const valByCur = new Map();
    const dcaByCur = new Map();
    rows.forEach(r => {
      const c = String((r.querySelector('.su-cur') || {}).value || baseC).toUpperCase();
      const v = parseFloat(r.querySelector('.su-val').value) || 0;
      const d = parseFloat(r.querySelector('.su-dca').value) || 0;
      if (v > 0) valByCur.set(c, (valByCur.get(c) || 0) + v);
      if (d > 0) dcaByCur.set(c, (dcaByCur.get(c) || 0) + d);
    });
    const cashV = suCashEl ? (parseFloat(suCashEl.value) || 0) : 0;
    if (totalEl) totalEl.innerHTML = `共 <b>${rows.length}</b> 项持仓 · 投资 <b>${esc(fmtGroup(valByCur))}</b> · 应急金 <b>${fmtYen(cashV)}</b> · 月定投 <b>${esc(fmtGroup(dcaByCur))}</b>`;
    rows.forEach(r => {
      const del = r.querySelector('.su-del');
      if (del) del.disabled = rows.length <= 1;
    });
  };
  const addRow = (a = {}) => {
    if (!rowsBox) return;
    const row = document.createElement('div');
    row.className = 'su-grid su-row';
    row.dataset.key = a.key || '';
    const rawCat = guessCat(a);
    const cat = rawCat === 'cash' ? 'other' : rawCat;
    const rowCur = a.currency || (typeof curCode === 'function' ? curCode() : 'CNY');
    const curOpts = typeof currencyShortOptionsHtml === 'function' ? currencyShortOptionsHtml(rowCur) : '<option value="CNY">CNY</option>';
    const dispVal = (a.currency && a.currency !== _cc() && a.orig_value != null) ? a.orig_value : (a.value ?? 0);
    const dispCost = (a.currency && a.currency !== _cc() && a.orig_cost != null) ? a.orig_cost : a.cost;
    row.innerHTML = `
      <button type="button" class="su-del" title="删除该项" aria-label="删除">×</button>
      <input type="text" class="su-code" maxlength="16" placeholder="代码/Ticker" value="${esc(a.fund_code || '')}">
      <input type="text" class="su-name" placeholder="输代码自动匹配，可改" value="${esc(a.name || '')}">
      <select class="su-cat">
        <option value="equity"${cat === 'equity' ? ' selected' : ''}>权益</option>
        <option value="bond"${cat === 'bond' ? ' selected' : ''}>债券</option>
        <option value="gold"${cat === 'gold' ? ' selected' : ''}>黄金</option>
        <option value="other"${cat === 'other' ? ' selected' : ''}>其他</option>
      </select>
      <select class="su-cur" aria-label="币种">${curOpts}</select>
      <input type="number" class="su-val" min="0" step="0.01" value="${dispVal}">
      <input type="number" class="su-cost" min="0" step="0.01" placeholder="同当前" value="${dispCost != null ? dispCost : ''}">
      <input type="number" class="su-dca" min="0" step="50" value="${a.monthly_dca ?? 0}">
      <input type="number" class="su-fee" min="0" max="9.99" step="0.01" placeholder="0.10" value="${(a.fee_rate == null || a.fee_rate === '' || isNaN(Number(a.fee_rate))) ? '' : String(+(Number(a.fee_rate) * 100).toFixed(4))}">
    `;
    row.querySelector('.su-del').addEventListener('click', () => {
      if (rowsBox.children.length > 1) {
        row.remove();
        updateTotals();
      }
    });
    const suCode = row.querySelector('.su-code');
    const suName = row.querySelector('.su-name');
    const suCat = row.querySelector('.su-cat');
    const suCur = row.querySelector('.su-cur');
    const suFee = row.querySelector('.su-fee');
    const normSu = v => (typeof normalizeAssetCode === 'function' ? normalizeAssetCode(v) : String(v || '').trim().toUpperCase());
    const validSu = v => (typeof isValidAssetCode === 'function' ? isValidAssetCode(v) : /^\d{6}$/.test(v));
    const basePh = suName.placeholder;
    let _suLastCode = normSu(a.fund_code || '');
    let _suAutoName = _suLastCode ? String(a.name || '').trim() : '';
    let _suSeq = 0;
    let _suAutoFee = suFee ? suFee.value.trim() : '';
    let _suCurManual = false;
    let _suTimer = 0;
    if (suCur) suCur.addEventListener('change', () => { _suCurManual = true; });
    const runSuLookup = async () => {
      const c = normSu(suCode.value);
      const valid = validSu(c);
      if (!valid || c === _suLastCode) return;
      _suLastCode = c;
      const seq = ++_suSeq;
      if (!suName.value.trim()) suName.placeholder = typeof tr === 'function' ? tr('查询中…') : '查询中…';
      const info = await lookupFundInfo(c);
      if (seq !== _suSeq) return;
      suName.placeholder = basePh;
      if (!info) return;
      if ((!suName.value.trim() || suName.value.trim() === _suAutoName) && info.name) {
        suName.value = info.name;
        _suAutoName = info.name;
      }
      if (info.category && info.category !== 'cash' && [...suCat.options].some(o => o.value === info.category)) {
        suCat.value = info.category;
      }
      if (suCur && !_suCurManual && info.currency) {
        suCur.value = info.currency;
      }
      if (suFee && info.fee_rate_pct != null) {
        const curF = suFee.value.trim();
        if (!curF || curF === _suAutoFee) {
          suFee.value = String(info.fee_rate_pct);
          _suAutoFee = String(info.fee_rate_pct);
        }
      }
    };
    suCode.addEventListener('input', () => {
      clearTimeout(_suTimer);
      const c = normSu(suCode.value);
      if (c !== _suLastCode) {
        _suSeq++;
        suName.placeholder = basePh;
        if (_suAutoName && suName.value.trim() === _suAutoName) {
          suName.value = '';
          _suAutoName = '';
        }
        if (suFee && _suAutoFee && suFee.value.trim() === _suAutoFee) {
          suFee.value = '';
          _suAutoFee = '';
        }
        _suLastCode = '';
      }
      if (/^\d{6}$/.test(c)) runSuLookup();
      else if (validSu(c)) _suTimer = setTimeout(runSuLookup, 450);
    });
    suCode.addEventListener('blur', runSuLookup);
    row.querySelector('.su-val').addEventListener('input', updateTotals);
    row.querySelector('.su-dca').addEventListener('input', updateTotals);
    rowsBox.appendChild(row);
    updateTotals();
  };
  const readHoldings = () => {
    const assets = rowsBox ? [...rowsBox.children].map((row, i) => {
      const costRaw = (row.querySelector('.su-cost') || {}).value;
      const feeRaw = (row.querySelector('.su-fee') || {}).value;
      const suCurEl = row.querySelector('.su-cur');
      const item = {
        key: row.dataset.key || `asset_${i + 1}`,
        name: row.querySelector('.su-name').value.trim(),
        category: row.querySelector('.su-cat').value,
        currency: (suCurEl && suCurEl.value) || _cc(),
        fund_code: typeof normalizeAssetCode === 'function' ? normalizeAssetCode(row.querySelector('.su-code').value) : row.querySelector('.su-code').value.trim().toUpperCase(),
        value: +row.querySelector('.su-val').value || 0,
        monthly_dca: +row.querySelector('.su-dca').value || 0,
      };
      if (costRaw !== undefined && String(costRaw).trim() !== '') item.cost = +costRaw;
      if (feeRaw !== undefined && String(feeRaw).trim() !== '') {
        const fp = parseFloat(feeRaw);
        if (Number.isFinite(fp) && fp >= 0 && fp < 10) item.fee_rate = +(fp / 100).toFixed(6);
      }
      return item;
    }).filter(a => a.name || (typeof isValidAssetCode === 'function' ? isValidAssetCode(a.fund_code) : /^\d{6}$/.test(a.fund_code))) : [];
    const cashRaw = suCashEl ? suCashEl.value.trim() : '';
    return { cash: cashRaw === '' ? 0 : +cashRaw, assets };
  };
  const readRadar = () => {
    const radars = optsBox ? [...optsBox.querySelectorAll('input[type="checkbox"]:checked')].map(el => el.value) : [];
    const minDaily = +document.getElementById('rdMinDaily').value || 0;
    const maxPremRaw = +document.getElementById('rdMaxPrem').value;
    const maxPrem = isNaN(maxPremRaw) ? 1.0 : maxPremRaw;
    return { radars, minDaily, maxPrem };
  };

  if (suCashEl) suCashEl.addEventListener('input', updateTotals);
  const suAddBtn = document.getElementById('suAddAsset');
  if (suAddBtn) suAddBtn.addEventListener('click', () => addRow({ name: '', category: 'equity', value: 0, monthly_dca: 0 }));

  const PANE_META = {
    holdings: { title: '持仓与定投', sub: '本地保存持仓、应急金与月度定投计划；行情仅拉取公开净值' },
    modules: { title: '目标与模块', sub: '选择财务目标模式，按需开启或隐藏首页功能卡片' },
    alloc: { title: '配置与雷达', sub: '设置 5 类目标资产配比、定投预警与 QDII 限购/溢价雷达' },
    fire: { title: '自由测算', sub: '估算每年结余、财务自由目标与预计达标年龄' },
    memo: { title: '投资纪律', sub: '记录个人配置、定投与再平衡原则，展示在首页纪律卡片中' },
  };
  const paneTitleEl = document.getElementById('pfPaneTitle');
  const paneSubEl = document.getElementById('pfPaneSub');
  const pfBodyEl = modal.querySelector('.pf-body');

  const switchTab = id => {
    tabBtns.forEach(b => b.classList.toggle('on', b.dataset.ptab === id));
    panes.forEach(p => { p.hidden = p.dataset.ppane !== id; });
    const meta = PANE_META[id] || PANE_META.holdings;
    if (paneTitleEl) paneTitleEl.textContent = meta.title;
    if (paneSubEl) paneSubEl.textContent = meta.sub;
    if (pfBodyEl) pfBodyEl.scrollTop = 0;
    if (totalEl) totalEl.hidden = id !== 'holdings';
  };
  tabBtns.forEach(b => b.addEventListener('click', () => switchTab(b.dataset.ptab)));

  const setGoalMode = m => {
    curGoalMode = ['none', 'custom', 'fire'].includes(m) ? m : 'none';
    modeBtns.forEach(b => b.classList.toggle('on', b.dataset.gmode === curGoalMode));
    if (customRow) customRow.hidden = curGoalMode !== 'custom';
    updateFirePreview();
  };
  modeBtns.forEach(b => b.addEventListener('click', () => setGoalMode(b.dataset.gmode)));

  const updateFirePreview = () => {
    const prevEl = document.getElementById('pfFirePreview');
    const offBanner = document.getElementById('pfFireOffBanner');
    const projChk = modal.querySelector('#pfModGrid input[type="checkbox"][data-mod="projection"]');
    if (offBanner) {
      offBanner.hidden = curGoalMode === 'fire' || !!(projChk && projChk.checked);
    }
    if (!prevEl) return;
    const age = parseFloat((document.getElementById('pfStartAge') || {}).value) || 25;
    const fiCfg = (DATA.rules && DATA.rules.fi) || {};
    const ca = DATA.cashflow_actual || {};
    const useActual = fiCfg.baseline_mode === 'actual_12m'
      && (ca.months || 0) >= 6
      && Number(ca.annualized_salary || 0) > 0
      && Number(ca.annualized_expense || 0) > 0;
    const inc = useActual ? Number(ca.annualized_salary) : (parseFloat((document.getElementById('pfAnnualInc') || {}).value) || 0);
    const spend = useActual ? Number(ca.annualized_expense) : (parseFloat((document.getElementById('pfBaseSpend') || {}).value) || 0);
    const med = parseFloat((document.getElementById('pfMedical') || {}).value) || 0;
    const realRet = parseFloat((document.getElementById('pfRealRet') || {}).value);
    const wrRaw = parseFloat((document.getElementById('pfPrimaryWr') || {}).value);
    const r = (Number.isFinite(realRet) ? realRet : 3.5) / 100;
    const wr = Math.max(0.5, Number.isFinite(wrRaw) ? wrRaw : 3.5) / 100;
    const annualSpend = Math.max(1, spend + med);
    const annualSave = Math.max(0, inc - spend);
    const target = annualSpend / wr;
    const mult = (1 / wr).toFixed(1);
    const curBase = (DATA.hero && Number(DATA.hero.fi_base)) || (typeof FI_BASE === 'number' ? FI_BASE : 0);
    let ageTxt = '暂难达标';
    if (curBase >= target) {
      ageTxt = '已达标';
    } else if (annualSave > 0 || curBase > 0) {
      let w = curBase;
      for (let y = 1; y <= 65; y++) {
        w = (w + annualSave) * (1 + r);
        if (w >= target) {
          ageTxt = `约 ${Math.round(age + y)} 岁`;
          break;
        }
      }
    }
    const fmtWan = v => (typeof isEn === 'function' && isEn()) ? (_cs() + _fc(v)) : (v >= 10000 ? `${_cs()}${(v / 10000).toFixed(v >= 100000 ? 0 : 1)} 万` : _f0(v));
    prevEl.innerHTML =
      `<div class="pf-pv-item"><span>预计年结余</span><b>${fmtYen(annualSave)}</b><small>${useActual ? `近 ${ca.months} 月实记收支` : '收入 − 支出'}</small></div>` +
      `<div class="pf-pv-item"><span>财务自由目标</span><b>${fmtWan(target)}</b><small>${mult} 倍年支出${med > 0 ? '（含医疗）' : ''}</small></div>` +
      `<div class="pf-pv-item"><span>预计达标年龄</span><b class="is-hi">${ageTxt}</b><small>按当前投资仓 ${fmtWan(curBase)} 起算</small></div>`;
  };
  ['pfStartAge', 'pfAnnualInc', 'pfBaseSpend', 'pfMedical', 'pfRealRet', 'pfPrimaryWr'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('input', updateFirePreview);
  });
  modal.querySelectorAll('#pfModGrid input[type="checkbox"][data-mod]').forEach(ch => {
    ch.addEventListener('change', updateFirePreview);
  });
  const enableFireBtn = document.getElementById('pfEnableFireBtn');
  if (enableFireBtn) enableFireBtn.addEventListener('click', () => {
    setGoalMode('fire');
    ['projection', 'post_fi', 'scenarios'].forEach(k => {
      const el = modal.querySelector(`#pfModGrid input[type="checkbox"][data-mod="${k}"]`);
      if (el) el.checked = true;
    });
    updateFirePreview();
    toast('已勾选 FIRE 推演模式，点右下角保存生效');
  });

  const updateAllocSum = () => {
    const sum = allocIds.reduce((s, id) => s + (parseFloat(document.getElementById(id).value) || 0), 0);
    const ok = sum >= 99.5 && sum <= 100.5;
    if (allocSumEl) {
      allocSumEl.textContent = `合计 ${sum.toFixed(0)}%${ok ? '' : '（须为 100%）'}`;
      allocSumEl.classList.toggle('bad', !ok);
    }
    return ok;
  };
  allocIds.forEach(id => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('input', updateAllocSum);
  });

  const setMods = obj => {
    modal.querySelectorAll('#pfModGrid input[type="checkbox"][data-mod]').forEach(ch => {
      ch.checked = Boolean(obj[ch.dataset.mod]);
    });
  };
  const presetMin = document.getElementById('pfPresetMin');
  if (presetMin) presetMin.addEventListener('click', () => {
    setGoalMode('none');
    setMods({ action_plan: true, rebalance_hint: true, valuation_ref: false, badges: false, projection: false, post_fi: false, scenarios: false, stress_test: false, strategy_notes: false });
  });
  const presetFire = document.getElementById('pfPresetFire');
  if (presetFire) presetFire.addEventListener('click', () => {
    setGoalMode('fire');
    setMods({ action_plan: true, rebalance_hint: true, valuation_ref: true, badges: true, projection: true, post_fi: true, scenarios: true, stress_test: true, strategy_notes: true });
  });
  const memoTpl = document.getElementById('pfMemoTpl');
  if (memoTpl) memoTpl.addEventListener('click', () => {
    const _t = s => typeof _uiTr === 'function' ? _uiTr(s) : (typeof tr === 'function' ? tr(s) : s);
    document.getElementById('pfMemo').value = [
      '【配置目标】权益 60% / 债券 20% / 黄金 10% / 现金 10%',
      '【定投节奏】发薪后固定日执行，不预测短期涨跌',
      '【再平衡】单类别偏离目标超过 ±5pp 时优先用新增资金回补',
      '【退出规则】达到个人财务目标或资金用途临近时逐步降波动',
    ].map(_t).join('\n');
  });
  const memoClr = document.getElementById('pfMemoClear');
  if (memoClr) memoClr.addEventListener('click', () => { document.getElementById('pfMemo').value = ''; });

  const openInvestSettings = (tab = 'holdings', opts = {}) => {
    const r = DATA.rules || {};
    const pf = r.preferences || PREFS || {};
    const tgt = r.targets || {};
    const ov = r.overseas || {};
    const eqD = Math.round((tgt.equity_ratio != null ? tgt.equity_ratio : 0.6) * 100);
    const al = (tgt.allocation && typeof tgt.allocation === 'object')
      ? tgt.allocation
      : { equity: eqD, bond: Math.max(0, 100 - eqD), gold: 0, cash: 0, other: 0 };
    const par = r.params || {};
    const fi = r.fi || {};
    const post = r.post_fi || {};

    // Holdings pane
    const cashAsset = (DATA.assets || []).find(a => guessCat(a) === 'cash');
    if (suCashEl) suCashEl.value = cashAsset ? (cashAsset.value ?? 0) : 0;
    const cfBanner = document.getElementById('suCfBanner');
    if (cfBanner) {
      const ca = DATA.cashflow_actual;
      const cfNow = DATA.cashflow || {};
      if (ca && ca.months >= 6) {
        cfBanner.className = 'su-cf-banner';
        cfBanner.innerHTML = `<span>年收入与消费已自动关联记账（近 ${ca.months} 个月年化：收入 ${fmtYen(cfNow.income || 0)} · 消费 ${fmtYen(cfNow.spend || 0)}）</span><a href="/books">查看记账</a>`;
      } else if (ca && ca.months > 0) {
        cfBanner.className = 'su-cf-banner warn';
        cfBanner.innerHTML = `<span>当前仅有 ${ca.months} 个月记账数据，满 6 个月后将自动替代预算基线，建议继续导入或补录账单。</span><a href="/books">去记账页补充</a>`;
      } else {
        cfBanner.className = 'su-cf-banner warn';
        cfBanner.innerHTML = '<span>尚未导入记账账单，满 6 个月后将自动按记账数据统计年收支（当前使用预算基线）。</span><a href="/books">去记账页补充</a>';
      }
    }
    if (rowsBox) {
      rowsBox.innerHTML = '';
      const existing = (DATA.assets || []).filter(a => guessCat(a) !== 'cash');
      if (existing.length) {
        existing.forEach(a => addRow({ ...a, monthly_dca: findDcaAmt(a) }));
      } else {
        addRow({ name: '', category: 'equity', value: 0, monthly_dca: 0 });
      }
    }
    updateTotals();

    // Modules pane
    setGoalMode(pf.goal_mode || 'none');
    setNavFirst(Array.isArray(pf.nav_order) && pf.nav_order[0] === 'books' ? 'books' : (window.getNavOrder ? window.getNavOrder()[0] : 'invest'));
    document.getElementById('pfGoalName').value = pf.custom_goal_name || '储蓄目标';
    document.getElementById('pfGoalAmt').value = pf.custom_goal_amount != null ? pf.custom_goal_amount : 500000;
    setMods(Object.assign({}, DEFAULT_PREFS.modules, pf.modules || {}));

    // Alloc + Radar pane
    document.getElementById('pfAllocEq').value = al.equity ?? 60;
    document.getElementById('pfAllocBond').value = al.bond ?? 20;
    document.getElementById('pfAllocGold').value = al.gold ?? 10;
    document.getElementById('pfAllocCash').value = al.cash ?? 10;
    document.getElementById('pfAllocOther').value = al.other ?? 0;
    updateAllocSum();
    document.getElementById('pfDcaDay').value = (DATA.dca && DATA.dca.day) || 1;
    document.getElementById('pfRebalBand').value = par.rebalance_band_pp != null ? par.rebalance_band_pp : 5;
    document.getElementById('pfRatchetPct').value = Math.round(((fi.ratchet_ratio != null ? fi.ratchet_ratio : 0.75) * 100));
    document.getElementById('pfCoreAlert').value = par.core_spend_alert_monthly != null ? par.core_spend_alert_monthly : 5000;
    if (optsBox) {
      const selected = new Set(Array.isArray(ov.radars) ? ov.radars : (ov.enable_sp500_radar ? ['sp500'] : []));
      const catalog = DATA.radar_catalog || [];
      optsBox.innerHTML = catalog.map(it => `
        <label class="radar-opt">
          <input type="checkbox" value="${esc(it.id)}"${selected.has(it.id) ? ' checked' : ''}>
          <span class="rd-meta"><b>${esc(it.name)}</b><small>${esc(it.desc || '')}</small></span>
        </label>
      `).join('');
    }
    document.getElementById('rdMinDaily').value = ov.otc_min_daily_limit != null ? ov.otc_min_daily_limit : 300;
    document.getElementById('rdMaxPrem').value = ov.etf_max_premium_pct != null ? ov.etf_max_premium_pct : 1.0;

    // FIRE pane
    document.getElementById('pfStartAge').value = (DATA.projection && DATA.projection.start_age) || 25;
    document.getElementById('pfAnnualInc').value = fi.annual_income != null ? fi.annual_income : ((DATA.cashflow && DATA.cashflow.income) || 120000);
    document.getElementById('pfBaseSpend').value = fi.base_spend != null ? fi.base_spend : ((DATA.cashflow && DATA.cashflow.spend) || 60000);
    document.getElementById('pfInflation').value = +(((fi.inflation != null ? fi.inflation : 0.025) * 100).toFixed(2));
    document.getElementById('pfRealRet').value = +(((fi.real_return_rate != null ? fi.real_return_rate : 0.036) * 100).toFixed(2));
    document.getElementById('pfMedical').value = fi.medical_annual != null ? fi.medical_annual : 0;
    document.getElementById('pfPrimaryWr').value = +(((fi.primary_wr != null ? fi.primary_wr : 0.035) * 100).toFixed(2));
    document.getElementById('pfDynWr').value = +(((fi.dynamic_wr != null ? fi.dynamic_wr : 0.04) * 100).toFixed(2));
    document.getElementById('pfDynCut').value = Math.round(((fi.dynamic_bad_year_cut != null ? fi.dynamic_bad_year_cut : 0.1) * 100));
    document.getElementById('pfSwitchAge').value = post.switch_age != null ? post.switch_age : 60;
    document.getElementById('pfLateRate').value = +(((post.late_rate != null ? post.late_rate : 0.12) * 100).toFixed(2));
    document.getElementById('pfEndAge').value = post.end_age != null ? post.end_age : 85;
    document.getElementById('pfMemo').value = pf.strategy_memo || '';
    updateFirePreview();

    initHoldingsSig = JSON.stringify(readHoldings());
    initRadarSig = JSON.stringify(readRadar());
    switchTab(tab);
    modal.hidden = false;
    if (opts.scrollToRadar) {
      const rSec = document.getElementById('pfRadarSec');
      if (rSec) requestAnimationFrame(() => rSec.scrollIntoView({ behavior: 'smooth', block: 'nearest' }));
    }
  };
  window.openInvestSettings = openInvestSettings;

  openBtn.addEventListener('click', () => openInvestSettings('holdings'));
  const radarCfgBtn = document.getElementById('radarCfgBtn');
  if (radarCfgBtn) radarCfgBtn.addEventListener('click', () => openInvestSettings('alloc', { scrollToRadar: true }));
  const closeX = document.getElementById('prefsCloseX');
  if (closeX) closeX.addEventListener('click', () => { modal.hidden = true; });
  const cancelBtn = document.getElementById('prefsCancel');
  if (cancelBtn) cancelBtn.addEventListener('click', () => { modal.hidden = true; });
  registerModalEsc(modal, 45);

  document.getElementById('prefsSave').addEventListener('click', async () => {
    if (!updateAllocSum()) {
      switchTab('alloc');
      toast('各类别目标占比之和必须为 100%');
      return;
    }
    const holdings = readHoldings();
    const radar = readRadar();
    const holdingsChanged = (JSON.stringify(holdings) !== initHoldingsSig) || ((DATA.meta || {}).version === '演示数据');
    const radarChanged = JSON.stringify(radar) !== initRadarSig;
    if (holdingsChanged && !holdings.assets.length) {
      switchTab('holdings');
      toast('请至少保留一项有效持仓');
      return;
    }
    const modules = {};
    modal.querySelectorAll('#pfModGrid input[type="checkbox"][data-mod]').forEach(ch => {
      modules[ch.dataset.mod] = ch.checked;
    });
    const eqPct = +document.getElementById('pfAllocEq').value || 0;
    const startAge = +document.getElementById('pfStartAge').value || 25;
    const switchAge = +document.getElementById('pfSwitchAge').value || 60;
    const endAge = +document.getElementById('pfEndAge').value || 85;
    if (endAge <= switchAge) {
      switchTab('fire');
      toast('终了年龄必须大于切换年龄');
      return;
    }
    if (startAge >= endAge) {
      switchTab('fire');
      toast('终了年龄必须大于当前年龄');
      return;
    }
    if (startAge > switchAge) {
      switchTab('fire');
      toast('切换年龄不能小于当前年龄');
      return;
    }
    const prefPayload = {
      goal_mode: curGoalMode,
      nav_order: curNavFirst === 'books' ? ['books', 'invest'] : ['invest', 'books'],
      custom_goal_name: document.getElementById('pfGoalName').value.trim() || '储蓄目标',
      custom_goal_amount: +document.getElementById('pfGoalAmt').value || 0,
      modules,
      allocation: {
        equity: eqPct,
        bond: +document.getElementById('pfAllocBond').value || 0,
        gold: +document.getElementById('pfAllocGold').value || 0,
        cash: +document.getElementById('pfAllocCash').value || 0,
        other: +document.getElementById('pfAllocOther').value || 0,
      },
      dca_day: +document.getElementById('pfDcaDay').value || 1,
      rebalance_band_pp: +document.getElementById('pfRebalBand').value || 0,
      ratchet_ratio_pct: +document.getElementById('pfRatchetPct').value || 0,
      core_spend_alert_monthly: +document.getElementById('pfCoreAlert').value || 0,
      start_age: startAge,
      annual_income: +document.getElementById('pfAnnualInc').value || 0,
      base_spend: Math.max(1, +document.getElementById('pfBaseSpend').value || 1),
      inflation_pct: +document.getElementById('pfInflation').value || 0,
      real_return_pct: +document.getElementById('pfRealRet').value || 0,
      medical_annual: +document.getElementById('pfMedical').value || 0,
      primary_wr_pct: +document.getElementById('pfPrimaryWr').value || 3.5,
      dynamic_wr_pct: +document.getElementById('pfDynWr').value || 4.0,
      dynamic_bad_year_cut_pct: +document.getElementById('pfDynCut').value || 0,
      switch_age: switchAge,
      late_rate_pct: +document.getElementById('pfLateRate').value || 12,
      end_age: endAge,
      strategy_memo: document.getElementById('pfMemo').value,
    };
    const btn = document.getElementById('prefsSave');
    const oldTxt = btn.textContent;
    btn.disabled = true;
    try {
      if (holdingsChanged) {
        const sr = await fetch('/api/setup', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            start_age: startAge,
            equity_ratio: eqPct,
            cash: holdings.cash,
            assets: holdings.assets,
          }),
        });
        const sout = await sr.json();
        if (!sr.ok || !sout.ok) throw new Error(sout.err || '持仓保存失败');
        initHoldingsSig = JSON.stringify(holdings);
        if (DATA.meta) DATA.meta.version = '本地配置';
      }
      const res = await fetch('/api/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(prefPayload),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.err || '设置保存失败');
      if (radarChanged) {
        btn.textContent = radar.radars.length ? '检测雷达中...' : '保存中...';
        const rr = await fetch('/api/radars', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            radars: radar.radars,
            min_daily: radar.minDaily,
            max_premium_pct: radar.maxPrem,
          }),
        });
        const rout = await rr.json();
        if (!rr.ok || !rout.ok) throw new Error(rout.err || '雷达保存失败');
      }
      modal.hidden = true;
      location.reload();
    } catch (err) {
      toast('保存失败：' + (err.message || err), 3500);
    } finally {
      btn.disabled = false;
      btn.textContent = oldTxt;
    }
  });

  if ((DATA.meta || {}).version === '演示数据') {
    const bar = document.createElement('div');
    bar.style.cssText = 'margin:0 0 12px;padding:8px 14px;border:1px solid var(--border);border-radius:6px;font-size:13px;display:flex;align-items:center;justify-content:space-between;gap:12px;background:var(--surface,transparent)';
    bar.innerHTML = '<span>当前为虚构演示数据，点击右侧自定义你的资产与持仓（不限标的）。</span><button type="button" class="primary" style="flex:none">开始配置</button>';
    bar.querySelector('button').addEventListener('click', () => openInvestSettings('holdings'));
    const tabs = document.getElementById('viewTabs');
    if (tabs && tabs.parentNode) tabs.parentNode.insertBefore(bar, tabs);
  } else if (!(DATA.assets || []).length) {
    const bar = document.createElement('div');
    bar.style.cssText = 'margin:0 0 12px;padding:10px 14px;border:1px solid var(--border);border-radius:6px;font-size:13px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;background:var(--surface,transparent)';
    bar.innerHTML = '<span>还没有持仓记录，随时录入现金、基金或定投计划开始资产追踪。</span><span style="display:inline-flex;gap:8px;flex:none"><button type="button" id="emptyAddFundBtn">新增基金</button><button type="button" class="primary" id="emptyCfgBtn">配置持仓与定投</button></span>';
    bar.querySelector('#emptyCfgBtn').addEventListener('click', () => openInvestSettings('holdings'));
    bar.querySelector('#emptyAddFundBtn').addEventListener('click', () => {
      const af = document.getElementById('addFundBtn');
      if (af) af.click();
    });
    const tabs = document.getElementById('viewTabs');
    if (tabs && tabs.parentNode) tabs.parentNode.insertBefore(bar, tabs);
  }
})();

/* ---- In-app update check & backup modals (shared via common.js) ---- */
initUpdateModal((DATA.app_info && DATA.app_info.version) || '1.1.0');
initBackupModal(() => location.reload());
