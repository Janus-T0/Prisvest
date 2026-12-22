/* ---- calibrate modal ---- */
const calModal=document.getElementById('calibrateModal'), calForm=document.getElementById('calForm'), calSaveBtn=document.getElementById('calSave');
let calMode='balances';
const getFunds = () => (DATA.assets || []).filter(a => a.fund_code);
function renderCalForm(preFund){
  const FUNDS = getFunds();
  if(calSaveBtn) calSaveBtn.textContent = calMode==='bonus' ? '去记申购' : '保存';
  if(calMode==='balances'){
    calForm.innerHTML=`
      <label>现金 / 余额宝（元）<input id="cfCash" type="number" step="0.01" value="${CASH?CASH.value:0}"></label>
      <label>负债（固定借款，不含当期免息花呗，元）<input id="cfDebt" type="number" step="0.01" value="${h.debt||0}"></label>
      <label>公积金（元）<input id="cfGjj" type="number" step="0.01" value="${h.gjj||0}"></label>`;
  }else if(calMode==='trade'){
    const opts=FUNDS.map(f=>`<option value="${f.fund_code}">${esc(f.name)} (${f.fund_code})</option>`).join('');
    const nowLocal=new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,16).replace('T',' ');
    calForm.innerHTML=`
      <label>基金<select id="cfFund">${opts}</select></label>
      <label>方向<select id="cfAction"><option value="buy">申购（按 15:00 算 T+1 确认）</option><option value="sell">赎回（按最新净值扣减份额）</option></select></label>
      <label>金额（元）<input id="cfAmt" type="number" step="0.01" placeholder="例如 1000"></label>
      <label>下单时间（可选）<input id="cfTime" type="text" value="${nowLocal}"></label>`;
    if(preFund) document.getElementById('cfFund').value=preFund;
  }else if(calMode==='reconcile'){
    const selFund = FUNDS.find(f=>f.fund_code===preFund) || FUNDS[0];
    const opts=FUNDS.map(f=>`<option value="${f.fund_code}" data-sh="${f.shares||0}" data-cost="${f.cost||0}" ${f===selFund?'selected':''}>${esc(f.name)} (${f.fund_code})</option>`).join('');
    calForm.innerHTML=`
      <label>基金<select id="cfFund">${opts}</select></label>
      <label>支付宝实际份额<input id="cfShares" type="number" step="0.0001" value="${selFund?selFund.shares||0:0}"></label>
      <label>持仓成本（留空不改）<input id="cfCost" type="number" step="0.01" placeholder="可选"></label>`;
    document.getElementById('cfFund').addEventListener('change', e=>{
      const o=e.target.selectedOptions[0];
      document.getElementById('cfShares').value=o.dataset.sh||'0';
    });
  }else if(calMode==='add_fund'){
    calForm.innerHTML=`
      <label>基金代码（6位）<input id="cfNewCode" type="text" maxlength="6" placeholder="例如 050025"></label>
      <label>基金名称<input id="cfNewName" type="text" placeholder="例如 标普500"></label>
      <label>资产类别<select id="cfNewKey">
        <option value="overseas">海外权益（QDII）</option>
        <option value="hs300">沪深300</option>
        <option value="dividend">中证红利</option>
        <option value="bond">债券</option>
      </select></label>
      <label>跟踪指数（可选，用于盘中估值）<select id="cfNewIdx">
        <option value="usINX">标普500 (usINX)</option>
        <option value="usIXIC">纳斯达克 (usIXIC)</option>
        <option value="hkHSI">恒生指数 (hkHSI)</option>
        <option value="sh000300">沪深300 (sh000300)</option>
        <option value="sh000922">中证红利 (sh000922)</option>
        <option value="H11001">中证全债 (H11001)</option>
        <option value="none">无（按净值日更新）</option>
      </select></label>
      <label>已确认份额（新买填 0）<input id="cfNewShares" type="number" step="0.0001" value="0"></label>
      <label>持仓成本（元，含在途）<input id="cfNewCost" type="number" step="0.01" value="0"></label>
      <label>在途申购金额（元，可选）<input id="cfNewPending" type="number" step="0.01" value="0"></label>
      <label>月定投金额（元，0=不加入定投）<input id="cfNewDca" type="number" step="10" value="0"></label>
      <label>申购费率（%）<input id="cfNewFee" type="number" step="0.01" value="0.12"></label>`;
    const defIdx = {overseas:'usINX', hs300:'sh000300', dividend:'sh000922', bond:'H11001'};
    document.getElementById('cfNewKey').addEventListener('change', e=>{
      document.getElementById('cfNewIdx').value = defIdx[e.target.value] || 'none';
    });
  }else{
    const defRat = Math.round(((RULES.fi && RULES.fi.ratchet_ratio != null) ? RULES.fi.ratchet_ratio : 0.75) * 100);
    calForm.innerHTML=`
      <label>到手奖金 / 13 薪 / 涨薪增量（元）<input id="cfBonus" type="number" step="10" value="5000"></label>
      <label>棘轮投入比例 <b id="cfRatLbl">${defRat}%</b><input id="cfRat" type="range" min="50" max="90" step="5" value="${defRat}"></label>
      <div class="bonus-box" id="cfBonusRes"></div>`;
    const updBonus = () => {
      const gross = Math.max(0, parseFloat(document.getElementById('cfBonus').value) || 0);
      const rPct = parseFloat(document.getElementById('cfRat').value) || 75;
      document.getElementById('cfRatLbl').textContent = rPct + '%';
      const inv = Math.round(gross * rPct / 100);
      const keep = Math.max(0, Math.round(gross - inv));
      const l4On = Boolean(DATA.signal && DATA.signal.exit_on);
      const eqFunds = FUNDS.filter(f => assetCat(f) === 'equity');
      const hsFund = FUNDS.find(f => f.key === 'hs300');
      const dvFund = FUNDS.find(f => f.key === 'dividend');
      const bdFund = FUNDS.find(f => f.key === 'bond' || assetCat(f) === 'bond');
      const rows = [];
      let prefillAmt = inv;
      let prefillCode = (l4On && bdFund) ? bdFund.fund_code : (FUNDS[0] && FUNDS[0].fund_code);
      if (hsFund && dvFund && TGT.hs300_share_of_equity != null) {
        const hsAmt = Math.round(inv * TGT.hs300_share_of_equity);
        const dvAmt = Math.max(0, inv - hsAmt);
        const firstLbl = l4On
          ? `转买 ${bdFund ? `${bdFund.name} (${bdFund.fund_code})` : '债券/货基'}（L4 止盈中）`
          : `买入 ${hsFund.name} (${hsFund.fund_code})`;
        rows.push([firstLbl, hsAmt]);
        rows.push([`买入 ${dvFund.name} (${dvFund.fund_code})`, dvAmt]);
        prefillAmt = hsAmt;
        prefillCode = (l4On && bdFund) ? bdFund.fund_code : hsFund.fund_code;
      } else if (l4On && bdFund) {
        rows.push([`转买 ${bdFund.name} (${bdFund.fund_code})（L4 止盈中）`, inv]);
        prefillCode = bdFund.fund_code;
      } else if (eqFunds.length) {
        const dcaItems = (DATA.dca && DATA.dca.items) || [];
        const dcaW = eqFunds.map(f => Number((dcaItems.find(d => d.key === f.key) || {}).amount) || 0);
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
        `<div class="bonus-row"><span>建议追加投资总额（${rPct}%）</span><strong>¥${fmt(inv)}</strong></div>` +
        rows.map(([lbl, amt]) => `<div class="bonus-row"><span>${esc(lbl)}</span><strong>¥${fmt(amt)}</strong></div>`).join('') +
        `<div class="bonus-row"><span>个人留存 / 消费奖励</span><span style="color:var(--ink2)">¥${fmt(keep)}</span></div>`;
      window._bonusPrefill = prefillAmt;
      window._bonusFundCode = prefillCode;
    };
    document.getElementById('cfBonus').addEventListener('input', updBonus);
    document.getElementById('cfRat').addEventListener('input', updBonus);
    updBonus();
  }
}
function openCalModal(preFund){ renderCalForm(preFund); calModal.hidden=false; }
document.getElementById('calBtn').addEventListener('click', ()=>openCalModal());
document.getElementById('calCancel').addEventListener('click', ()=>{ calModal.hidden=true; });
const calCloseX = document.getElementById('calCloseX');
if (calCloseX) calCloseX.addEventListener('click', ()=>{ calModal.hidden=true; });
calModal.addEventListener('click', e=>{ if(e.target===calModal) calModal.hidden=true; });
document.getElementById('calTabs').addEventListener('click', e=>{
  const b=e.target.closest('button[data-mode]');
  if(!b) return;
  calMode=b.dataset.mode;
  document.querySelectorAll('#calTabs button').forEach(x=>x.classList.toggle('on', x===b));
  renderCalForm();
});
document.getElementById('calSave').addEventListener('click', async ()=>{
  if(calMode==='bonus'){
    const FUNDS = getFunds();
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
  if(calMode==='balances'){
    payload.cash=document.getElementById('cfCash').value;
    payload.debt=document.getElementById('cfDebt').value;
    payload.gjj=document.getElementById('cfGjj').value;
  }else if(calMode==='trade'){
    payload.fund_code=document.getElementById('cfFund').value;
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
    payload.fee_rate=(parseFloat(document.getElementById('cfNewFee').value)||0)/100;
  }else{
    payload.fund_code=document.getElementById('cfFund').value;
    payload.shares=document.getElementById('cfShares').value;
    payload.cost=document.getElementById('cfCost').value;
  }
  try{
    const res=await fetch('/api/calibrate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const out=await res.json();
    if(!out.ok) throw new Error(out.err||'保存失败');
    calModal.hidden=true;
    toast(calMode==='add_fund'?'已新增基金':'已保存校准');
    setTimeout(()=>location.reload(), 400);
  }catch(e){
    toast('保存失败：'+e.message, 3000);
  }
});

// 通用初始化配置向导（支持任意资产列表）
(() => {
  const modal = document.getElementById('setupModal');
  const openBtn = document.getElementById('setupBtn');
  const rowsBox = document.getElementById('suAssetRows');
  if (!modal || !openBtn || !rowsBox) return;
  const guessCat = a => {
    if (a.category) return a.category;
    const k = String(a.key || '').toLowerCase();
    if (['hs300', 'dividend', 'overseas', 'equity'].includes(k)) return 'equity';
    if (k === 'bond') return 'bond';
    if (k === 'cash') return 'cash';
    return 'other';
  };
  const dcaByKey = k => (((DATA.dca || {}).items || []).find(i => i.key === k) || {}).amount ?? 0;
  const totalEl = document.getElementById('suTotal');
  const fmtYen = v => '¥' + Math.round(v).toLocaleString('zh-CN');
  const updateTotals = () => {
    const rows = [...rowsBox.children];
    const sumVal = rows.reduce((s, r) => s + (parseFloat(r.querySelector('.su-val').value) || 0), 0);
    const sumDca = rows.reduce((s, r) => s + (parseFloat(r.querySelector('.su-dca').value) || 0), 0);
    if (totalEl) totalEl.innerHTML = `共 <b>${rows.length}</b> 项 · 持仓合计 <b>${fmtYen(sumVal)}</b> · 月定投 <b>${fmtYen(sumDca)}</b>`;
    rows.forEach(r => {
      const del = r.querySelector('.su-del');
      if (del) del.disabled = rows.length <= 1;
    });
  };
  const addRow = (a = {}) => {
    const row = document.createElement('div');
    row.className = 'su-grid su-row';
    row.dataset.key = a.key || '';
    const cat = guessCat(a);
    row.innerHTML = `
      <button type="button" class="su-del" title="删除该项" aria-label="删除">×</button>
      <input type="text" class="su-name" placeholder="如 纳指100 / 黄金ETF" value="${String(a.name || '').replace(/"/g, '&quot;')}">
      <select class="su-cat">
        <option value="equity"${cat === 'equity' ? ' selected' : ''}>权益</option>
        <option value="bond"${cat === 'bond' ? ' selected' : ''}>债券</option>
        <option value="cash"${cat === 'cash' ? ' selected' : ''}>现金</option>
        <option value="gold"${cat === 'gold' ? ' selected' : ''}>黄金</option>
        <option value="other"${cat === 'other' ? ' selected' : ''}>其他</option>
      </select>
      <input type="text" class="su-code" placeholder="选填" value="${String(a.fund_code || '').replace(/"/g, '&quot;')}">
      <input type="number" class="su-val" min="0" step="0.01" value="${a.value ?? 0}">
      <input type="number" class="su-cost" min="0" step="0.01" placeholder="同当前" value="${a.cost != null ? a.cost : ''}">
      <input type="number" class="su-dca" min="0" step="50" value="${a.monthly_dca ?? 0}">
    `;
    row.querySelector('.su-del').addEventListener('click', () => {
      if (rowsBox.children.length > 1) {
        row.remove();
        updateTotals();
      }
    });
    row.querySelector('.su-val').addEventListener('input', updateTotals);
    row.querySelector('.su-dca').addEventListener('input', updateTotals);
    rowsBox.appendChild(row);
    updateTotals();
  };
  const openSetup = () => {
    document.getElementById('suAge').value = (DATA.projection || {}).start_age ?? 25;
    document.getElementById('suEqPct').value = (DATA.signal || {}).target_pct ?? 60;
    document.getElementById('suInc').value = (DATA.cashflow || {}).income ?? 120000;
    document.getElementById('suSpend').value = (DATA.cashflow || {}).spend ?? 60000;
    document.getElementById('suMed').value = (DATA.hero || {}).medical_annual ?? 0;
    rowsBox.innerHTML = '';
    const existing = DATA.assets || [];
    if (existing.length) {
      existing.forEach(a => addRow({ ...a, monthly_dca: dcaByKey(a.key) }));
    } else {
      addRow({ name: '权益资产', category: 'equity', value: 0, monthly_dca: 0 });
      addRow({ name: '债券资产', category: 'bond', value: 0, monthly_dca: 0 });
      addRow({ name: '现金/应急金', category: 'cash', value: 0, monthly_dca: 0 });
    }
    updateQuiz();
    updateTotals();
    modal.hidden = false;
  };
  const calcProfile = () => {
    const h = +document.getElementById('qzHorizon').value;
    const d = +document.getElementById('qzDrawdown').value;
    const inc = +document.getElementById('qzIncome').value;
    const noDebt = +document.getElementById('qzDebt').value;
    if (!noDebt) {
      return { name: '现金优先型', eqPct: 20, cashHint: '先还高息债、留足 6–12 月应急金', weights: [20, 30, 50] };
    }
    const score = h + d + inc;
    if (score <= 2) return { name: '保守型', eqPct: 30, cashHint: '建议保留 6–12 月应急金', weights: [30, 50, 20] };
    if (score <= 4) return { name: '稳健型', eqPct: 50, cashHint: '建议保留 6 月应急金', weights: [50, 40, 10] };
    if (score <= 6) return { name: '平衡型', eqPct: 60, cashHint: '经典股债平衡，波动适中', weights: [60, 30, 10] };
    return { name: '进取型', eqPct: 80, cashHint: '需能承受约 -30% 回撤，可自行微调', weights: [80, 15, 5] };
  };
  const updateQuiz = () => {
    const p = calcProfile();
    const el = document.getElementById('qzResult');
    if (el) el.textContent = `匹配：${p.name}（目标权益 ${p.eqPct}% · ${p.cashHint}，仅供参考）`;
  };
  ['qzHorizon', 'qzDrawdown', 'qzIncome', 'qzDebt'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('change', updateQuiz);
  });
  const qzApply = document.getElementById('qzApply');
  if (qzApply) qzApply.addEventListener('click', () => {
    const p = calcProfile();
    document.getElementById('suEqPct').value = p.eqPct;
    const total = [...rowsBox.children].reduce((s, r) => s + (+r.querySelector('.su-val').value || 0), 0);
    rowsBox.innerHTML = '';
    const base = total > 0 ? total : 0;
    addRow({ key: 'equity_core', name: '权益资产', category: 'equity', value: +(base * p.weights[0] / 100).toFixed(0), monthly_dca: 0 });
    addRow({ key: 'bond_core', name: '债券资产', category: 'bond', value: +(base * p.weights[1] / 100).toFixed(0), monthly_dca: 0 });
    addRow({ key: 'cash_core', name: '现金/应急金', category: 'cash', value: +(base * p.weights[2] / 100).toFixed(0), monthly_dca: 0 });
    updateTotals();
    toast(`已应用「${p.name}」参考模板，请按真实持仓微调`);
  });
  document.getElementById('suAddAsset').addEventListener('click', () => addRow({ name: '', category: 'equity', value: 0, monthly_dca: 0 }));
  openBtn.addEventListener('click', openSetup);
  const setupClose = document.getElementById('setupClose');
  if (setupClose) setupClose.addEventListener('click', () => { modal.hidden = true; });
  document.getElementById('setupCancel').addEventListener('click', () => { modal.hidden = true; });
  modal.addEventListener('click', e => { if (e.target === modal) modal.hidden = true; });
  registerModalEsc(modal, 45);
  document.getElementById('setupSave').addEventListener('click', async () => {
    const assets = [...rowsBox.children].map((row, i) => {
      const costRaw = (row.querySelector('.su-cost') || {}).value;
      const item = {
        key: row.dataset.key || `asset_${i + 1}`,
        name: row.querySelector('.su-name').value.trim(),
        category: row.querySelector('.su-cat').value,
        fund_code: row.querySelector('.su-code').value.trim(),
        value: +row.querySelector('.su-val').value || 0,
        monthly_dca: +row.querySelector('.su-dca').value || 0,
      };
      if (costRaw !== undefined && String(costRaw).trim() !== '') item.cost = +costRaw;
      return item;
    }).filter(a => a.name);
    const payload = {
      start_age: +document.getElementById('suAge').value,
      equity_ratio: +document.getElementById('suEqPct').value,
      annual_income: +document.getElementById('suInc').value,
      annual_spend: +document.getElementById('suSpend').value,
      medical_annual: +document.getElementById('suMed').value,
      assets,
    };
    const btn = document.getElementById('setupSave');
    btn.disabled = true;
    try {
      const res = await fetch('/api/setup', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.err || '保存失败');
      modal.hidden = true;
      location.reload();
    } catch (err) {
      toast('初始化失败：' + (err.message || err), 3500);
    } finally {
      btn.disabled = false;
    }
  });
  if ((DATA.meta || {}).version === '演示数据') {
    const bar = document.createElement('div');
    bar.style.cssText = 'margin:0 0 12px;padding:8px 14px;border:1px solid var(--border);border-radius:6px;font-size:13px;display:flex;align-items:center;justify-content:space-between;gap:12px;background:var(--surface,transparent)';
    bar.innerHTML = '<span>当前为虚构演示数据，点击右侧自定义你的资产、持仓与收支（不限标的）。</span><button type="button" class="primary" style="flex:none">开始初始化</button>';
    bar.querySelector('button').addEventListener('click', openSetup);
    const tabs = document.getElementById('viewTabs');
    if (tabs && tabs.parentNode) tabs.parentNode.insertBefore(bar, tabs);
  }
})();

/* ---- QDII radar selector modal ---- */
(() => {
  const modal = document.getElementById('radarModal');
  const openBtn = document.getElementById('radarCfgBtn');
  const optsBox = document.getElementById('radarOpts');
  if (!modal || !openBtn || !optsBox) return;
  const openModal = () => {
    const ov = ((DATA.rules || {}).overseas || {});
    const selected = new Set(Array.isArray(ov.radars) ? ov.radars : (ov.enable_sp500_radar ? ['sp500'] : []));
    const catalog = DATA.radar_catalog || [];
    optsBox.innerHTML = catalog.map(it => `
      <label class="radar-opt">
        <input type="checkbox" value="${esc(it.id)}"${selected.has(it.id) ? ' checked' : ''}>
        <span class="rd-meta"><b>${esc(it.name)}</b><small>${esc(it.desc || '')}</small></span>
      </label>
    `).join('');
    document.getElementById('rdMinDaily').value = ov.otc_min_daily_limit != null ? ov.otc_min_daily_limit : 300;
    document.getElementById('rdMaxPrem').value = ov.etf_max_premium_pct != null ? ov.etf_max_premium_pct : 1.0;
    modal.hidden = false;
  };
  openBtn.addEventListener('click', openModal);
  document.getElementById('radarCancel').addEventListener('click', () => { modal.hidden = true; });
  const radarCloseX = document.getElementById('radarCloseX');
  if (radarCloseX) radarCloseX.addEventListener('click', () => { modal.hidden = true; });
  modal.addEventListener('click', e => { if (e.target === modal) modal.hidden = true; });
  registerModalEsc(modal, 45);
  document.getElementById('radarSave').addEventListener('click', async () => {
    const radars = [...optsBox.querySelectorAll('input[type="checkbox"]:checked')].map(el => el.value);
    const minDaily = +document.getElementById('rdMinDaily').value || 0;
    const maxPrem = +document.getElementById('rdMaxPrem').value;
    const btn = document.getElementById('radarSave');
    const oldTxt = btn.textContent;
    btn.disabled = true;
    btn.textContent = radars.length ? '检测中...' : '保存中...';
    try {
      const res = await fetch('/api/radars', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ radars, min_daily: minDaily, max_premium_pct: isNaN(maxPrem) ? 1.0 : maxPrem }),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.err || '保存失败');
      modal.hidden = true;
      location.reload();
    } catch (err) {
      toast('保存失败：' + (err.message || err), 3500);
    } finally {
      btn.disabled = false;
      btn.textContent = oldTxt;
    }
  });
})();

/* ---- In-app update check & backup modals (shared via common.js) ---- */
initUpdateModal((DATA.app_info && DATA.app_info.version) || '1.0.0');
initBackupModal(() => location.reload());
