/* ---- 记账页弹窗（账单导入、加密 ZIP 密码、手动记账、月度预算、应用内更新） ---- */
let activeZipPwdCancel = null;

function promptZipPasswords(files) {
  return new Promise(resolve => {
    const modal = $('#zipPwdModal');
    const list = $('#zipPwdList');
    const okBtn = $('#zipPwdOk');
    const cancelBtn = $('#zipPwdCancel');
    list.innerHTML = '';
    const inputs = [];
    const errs = [];
    files.forEach((f, idx) => {
      const item = document.createElement('div');
      item.className = 'pwd-item';
      const name = document.createElement('div');
      name.className = 'pwd-name';
      name.textContent = f.name || f.path;
      const row = document.createElement('div');
      row.className = 'pwd-row';
      const inp = document.createElement('input');
      inp.type = 'password';
      inp.placeholder = '请输入解压密码';
      inp.autocomplete = 'off';
      inp.dataset.path = f.path;
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'pwd-toggle';
      toggle.textContent = '显示';
      toggle.addEventListener('click', () => {
        const show = inp.type === 'password';
        inp.type = show ? 'text' : 'password';
        toggle.textContent = show ? '隐藏' : '显示';
        inp.focus();
      });
      const err = document.createElement('div');
      err.className = 'pwd-err';
      err.textContent = f.wrong_password ? (f.error || '密码错误，请重新输入') : '';
      row.appendChild(inp);
      row.appendChild(toggle);
      item.appendChild(name);
      item.appendChild(row);
      item.appendChild(err);
      list.appendChild(item);
      inputs.push(inp);
      errs.push(err);
      inp.addEventListener('keydown', e => {
        if (e.key === 'Enter') {
          e.preventDefault();
          submit();
        }
      });
      if (idx === 0) setTimeout(() => inp.focus(), 20);
    });

    function cleanup() {
      modal.hidden = true;
      okBtn.removeEventListener('click', submit);
      cancelBtn.removeEventListener('click', cancel);
      modal.removeEventListener('click', onBackdrop);
      if (activeZipPwdCancel === cancel) activeZipPwdCancel = null;
    }
    function cancel() {
      cleanup();
      resolve(null);
    }
    function onBackdrop(e) {
      if (e.target === modal) cancel();
    }
    function submit() {
      const map = {};
      let missing = false;
      inputs.forEach((inp, i) => {
        const val = inp.value;
        if (!val) {
          errs[i].textContent = '请输入密码';
          if (!missing) inp.focus();
          missing = true;
        } else {
          errs[i].textContent = '';
          map[inp.dataset.path] = val;
        }
      });
      if (missing) return;
      cleanup();
      resolve(map);
    }
    activeZipPwdCancel = cancel;
    okBtn.addEventListener('click', submit);
    cancelBtn.addEventListener('click', cancel);
    modal.addEventListener('click', onBackdrop);
    modal.hidden = false;
  });
}

function mergeImportReport(target, rep) {
  if (!rep) return;
  (rep.files || []).forEach(f => {
    if (f.need_password) return;
    target.files.push(f);
    if (!f.error) {
      target.added += f.added || 0;
      target.matched += f.matched || 0;
      target.dup += f.dup || 0;
    }
  });
  target.rematched = (target.rematched || 0) + (rep.rematched || 0);
  target.touched_months = target.touched_months || [];
  (rep.touched_months || []).forEach(m => {
    if (m && !target.touched_months.includes(m)) target.touched_months.push(m);
  });
  (rep.archived || []).forEach(a => target.archived.push(a));
  if (rep.batch_id) target.batch_id = rep.batch_id;
  (rep.archive_months || []).forEach(m => {
    if (!target.archive_months.includes(m)) target.archive_months.push(m);
  });
}

async function doImport() {
  if (busy) return;
  if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.pick_and_import) {
    toast('请在桌面应用中导入账单');
    return;
  }
  busy = true;
  $('#importBtn').disabled = true;
  $('#importBtn .btn-label').textContent = '导入中…';
  try {
    let rep = await window.pywebview.api.pick_and_import();
    if (rep && rep.canceled) return;
    if (!rep || rep.ok === false) {
      showReport(rep);
      return;
    }
    const merged = {ok: true, files: [], added: 0, matched: 0, rematched: 0, dup: 0, archived: [], archive_months: [], touched_months: [], batch_id: null};
    const hasChanges = () => merged.added > 0 || merged.matched > 0 || merged.rematched > 0 || merged.touched_months.length > 0;
    mergeImportReport(merged, rep);
    let pending = rep.need_password_files || [];
    while (pending.length && window.pywebview.api.import_paths) {
      const pwds = await promptZipPasswords(pending);
      if (!pwds) {
        pending.forEach(f => merged.files.push({name: f.name, error: '已跳过（未输入密码）'}));
        break;
      }
      const nextRep = await window.pywebview.api.import_paths(pending.map(f => f.path), pwds);
      if (!nextRep || nextRep.ok === false) {
        if (hasChanges()) await reloadAfterImport(merged.touched_months);
        showReport(nextRep);
        return;
      }
      mergeImportReport(merged, nextRep);
      pending = nextRep.need_password_files || [];
    }
    if (hasChanges()) await reloadAfterImport(merged.touched_months);
    if (merged.files.length) showReport(merged);
  } catch (e) {
    toast('导入失败：' + e.message);
  } finally {
    busy = false;
    $('#importBtn').disabled = false;
    $('#importBtn .btn-label').textContent = '导入账单';
  }
}

function showReport(rep) {
  const modal = $('#importModal');
  if (!rep || rep.ok === false && rep.canceled) return;
  if (rep.ok === false) {
    $('#importSummary').textContent = '导入失败：' + (rep.err || '未知错误');
    $('#importDetail').innerHTML = '';
    modal.hidden = false;
    return;
  }
  const arch = (rep.archived || []).length;
  const skipInv = (rep.files || []).reduce((s, f) => s + (f.skipped_invalid || 0), 0);
  const skipZip = (rep.files || []).reduce((s, f) => s + (f.skipped_zip_entries || 0), 0);
  $('#importSummary').textContent = `共新增 ${rep.added} 笔，银行与平台核对 ${rep.matched} 笔，重复跳过 ${rep.dup} 笔。`
    + (skipInv ? ` 跳过 ${skipInv} 行无效数据。` : '')
    + (skipZip ? ` 忽略压缩包内 ${skipZip} 个非账单文件。` : '')
    + (arch ? ` 原始文件已自动归档到 记账/原始账单/${(rep.archive_months || []).join('、')}/。` : '');
  $('#importDetail').innerHTML = `<table><thead><tr><th>文件</th><th>平台</th><th class="num">行数</th><th class="num">新增</th><th class="num">核对</th><th class="num">重复</th></tr></thead><tbody>${
    (rep.files || []).map(f => f.error
      ? `<tr><td>${esc(f.name)}</td><td colspan="5" style="color:var(--bad)">${esc(f.error)}</td></tr>`
      : `<tr><td>${esc(f.name)}</td><td>${esc(f.platform)}</td><td class="num">${f.rows}</td><td class="num">${f.added}</td><td class="num">${f.matched}</td><td class="num">${f.dup}</td></tr>`
    ).join('')}</tbody></table>`;
  const undoBtn = $('#importUndoBtn');
  if (undoBtn) {
    if (rep.batch_id) {
      undoBtn.hidden = false;
      undoBtn.dataset.batchId = rep.batch_id;
    } else {
      undoBtn.hidden = true;
      undoBtn.dataset.batchId = '';
    }
  }
  modal.hidden = false;
}

async function doUndoImport(batchId, labelText) {
  const ok = await uiConfirm(
    `确定撤销「${labelText || '最近一次导入'}」的全部流水？\n\n` +
    '• 将移除该批次导入的流水，并解除被引用银行流水的核对标记\n' +
    '• 不会影响其他批次或手动记账记录',
    { title: '撤销导入批次', okText: '确认撤销' }
  );
  if (!ok) return;
  try {
    const res = await fetch('/api/books/undo_import', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(batchId ? { batch_id: batchId } : {}),
    });
    const out = await res.json();
    if (!res.ok || !out.ok) throw new Error(out.err || '撤销失败');
    $('#importModal').hidden = true;
    apiCache.clear();
    toast(`已撤销 ${out.removed || 0} 笔导入流水`);
    await reloadCurrent();
  } catch (e) {
    toast('撤销失败：' + e.message);
  }
}

$('#importClose').addEventListener('click', () => { $('#importModal').hidden = true; });
if ($('#importCloseX')) $('#importCloseX').addEventListener('click', () => { $('#importModal').hidden = true; });
if ($('#importUndoBtn')) $('#importUndoBtn').addEventListener('click', () => {
  const bid = $('#importUndoBtn').dataset.batchId || '';
  doUndoImport(bid, '本次导入');
});
if ($('#undoImportBtn')) $('#undoImportBtn').addEventListener('click', () => {
  const b = state.lastBatch;
  const label = b ? `${b.at || ''}（共 ${b.count || 0} 笔）` : '最近一次导入';
  doUndoImport(b ? b.batch_id : '', label);
});
$('#importModal').addEventListener('click', e => { if (e.target === $('#importModal')) $('#importModal').hidden = true; });

/* ---------- 拖拽导入账单 ---------- */
(() => {
  const overlay = $('#dropOverlay');
  const localBox = $('#localDropZone');
  const ALLOWED = /\.(csv|xlsx|pdf|zip)$/i;
  let dragDepth = 0;

  const fileToBase64 = file => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || '');
      const idx = res.indexOf(',');
      resolve(idx >= 0 ? res.slice(idx + 1) : res);
    };
    reader.onerror = () => reject(new Error('读取文件失败：' + file.name));
    reader.readAsDataURL(file);
  });

  async function doDropImport(fileList) {
    if (busy) return;
    const files = Array.from(fileList || []).filter(f => ALLOWED.test(f.name || ''));
    if (!files.length) {
      toast('请拖入 CSV / XLSX / PDF / ZIP 格式账单文件');
      return;
    }
    busy = true;
    const btn = $('#importBtn');
    const lbl = btn && btn.querySelector('.btn-label');
    if (btn) btn.disabled = true;
    if (lbl) lbl.textContent = '导入中…';
    try {
      const encoded = [];
      for (const f of files) {
        encoded.push({ name: f.name, data_b64: await fileToBase64(f) });
      }
      const res = await fetch('/api/books/import_upload', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ files: encoded }),
      });
      const rep = await res.json();
      if (!res.ok || !rep || rep.ok === false) {
        showReport(rep || { ok: false, err: '导入失败' });
        return;
      }
      const mailModal = $('#mailModal');
      if (mailModal) mailModal.hidden = true;
      const merged = {ok: true, files: [], added: 0, matched: 0, rematched: 0, dup: 0, archived: [], archive_months: [], touched_months: [], batch_id: null};
      const hasChanges = () => merged.added > 0 || merged.matched > 0 || merged.rematched > 0 || merged.touched_months.length > 0;
      mergeImportReport(merged, rep);
      let pending = rep.need_password_files || [];
      let token = rep.upload_token || '';
      while (pending.length && token) {
        const pwds = await promptZipPasswords(pending);
        if (!pwds) {
          pending.forEach(f => merged.files.push({name: f.name, error: '已跳过（未输入密码）'}));
          break;
        }
        const nextRes = await fetch('/api/books/import_upload', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ upload_token: token, paths: pending.map(f => f.path), passwords: pwds }),
        });
        const nextRep = await nextRes.json();
        if (!nextRes.ok || !nextRep || nextRep.ok === false) {
          if (hasChanges()) await reloadAfterImport(merged.touched_months);
          showReport(nextRep || { ok: false, err: '解密导入失败' });
          return;
        }
        mergeImportReport(merged, nextRep);
        pending = nextRep.need_password_files || [];
        token = nextRep.upload_token || '';
      }
      if (hasChanges()) await reloadAfterImport(merged.touched_months);
      if (merged.files.length) showReport(merged);
    } catch (e) {
      toast('拖拽导入失败：' + e.message);
    } finally {
      busy = false;
      if (btn) btn.disabled = false;
      if (lbl) lbl.textContent = '导入账单';
    }
  }

  const hasFiles = e => e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files');
  window.addEventListener('dragenter', e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragDepth++;
    if (overlay) overlay.hidden = false;
    if (localBox) localBox.classList.add('drag-over');
  });
  window.addEventListener('dragover', e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
  });
  window.addEventListener('dragleave', e => {
    if (!hasFiles(e)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) {
      if (overlay) overlay.hidden = true;
      if (localBox) localBox.classList.remove('drag-over');
    }
  });
  window.addEventListener('drop', e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragDepth = 0;
    if (overlay) overlay.hidden = true;
    if (localBox) localBox.classList.remove('drag-over');
    doDropImport(e.dataTransfer.files);
  });
})();

/* ---------- 手动记账 ---------- */
const MAN_EXP_CATS = ['餐饮','交通','购物','日用','住房','水电燃气','通讯','娱乐','医疗','学习','旅行','订阅服务','人情往来','其他'];
const MAN_INC_CATS = ['工资','差旅报销','代付回款','其他收入'];
function syncManualCats() {
  const list = $('#mType').value === 'income' ? MAN_INC_CATS : MAN_EXP_CATS;
  $('#mCat').innerHTML = list.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('');
}
$('#mType').addEventListener('change', syncManualCats);
$('#manualBtn').addEventListener('click', () => {
  const now = new Date(Date.now() - new Date().getTimezoneOffset() * 60000);
  $('#mDate').value = now.toISOString().slice(0, 10);
  $('#mType').value = 'expense';
  syncManualCats();
  $('#mAmt').value = '';
  $('#mMerch').value = '';
  $('#mNote').value = '';
  $('#manualModal').hidden = false;
});
$('#mCancel').addEventListener('click', () => { $('#manualModal').hidden = true; });
if ($('#mCloseX')) $('#mCloseX').addEventListener('click', () => { $('#manualModal').hidden = true; });
$('#manualModal').addEventListener('click', e => { if (e.target === $('#manualModal')) $('#manualModal').hidden = true; });
$('#mSave').addEventListener('click', async () => {
  const payload = {
    date: $('#mDate').value,
    type: $('#mType').value,
    cat: $('#mCat').value,
    amount: $('#mAmt').value,
    merchant: $('#mMerch').value,
    note: $('#mNote').value,
  };
  try {
    const res = await fetch('/api/books/manual', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
    const out = await res.json();
    if (!out.ok) throw new Error(out.err || '保存失败');
    $('#manualModal').hidden = true;
    toast('已记入 ' + out.month);
    apiCache.clear();
    if (!state.allMonths.includes(out.month)) { state.preset = 'single'; await load(out.month); }
    else await reloadCurrent();
  } catch (err) {
    toast('保存失败：' + err.message);
  }
});

/* ---------- 月度预算 ---------- */
if ($('#budgetBtn')) $('#budgetBtn').addEventListener('click', () => {
  const grid = $('#budgetGrid');
  const cur = (state.data && state.data.budgets) || {};
  grid.innerHTML = MAN_EXP_CATS.map(c => `<label><span>${esc(c)}</span><input type="number" min="0" step="50" data-bcat="${esc(c)}" value="${cur[c] > 0 ? cur[c] : ''}" placeholder="不限"></label>`).join('');
  $('#budgetModal').hidden = false;
});
if ($('#budgetCancel')) $('#budgetCancel').addEventListener('click', () => { $('#budgetModal').hidden = true; });
if ($('#budgetCloseX')) $('#budgetCloseX').addEventListener('click', () => { $('#budgetModal').hidden = true; });
if ($('#budgetModal')) $('#budgetModal').addEventListener('click', e => { if (e.target === $('#budgetModal')) $('#budgetModal').hidden = true; });
if ($('#budgetSave')) $('#budgetSave').addEventListener('click', async () => {
  const budgets = {};
  document.querySelectorAll('#budgetGrid input[data-bcat]').forEach(inp => {
    const v = parseFloat(inp.value);
    if (v > 0) budgets[inp.dataset.bcat] = v;
  });
  try {
    const res = await fetch('/api/books/budgets', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({budgets}),
    });
    const out = await res.json();
    if (!out.ok) throw new Error(out.err || '保存失败');
    $('#budgetModal').hidden = true;
    apiCache.clear();
    if (state.data) { state.data.budgets = out.budgets; renderCategoryBars(state.data); }
    toast('已保存月度预算上限');
  } catch (e) { toast('保存失败：' + e.message); }
});

/* ---- In-app update check & backup modals (shared via common.js) ---- */
initUpdateModal('1.0.0');
initBackupModal(async () => { apiCache.clear(); await load(); });

/* ---------- 商家分类规则与自转钱包关键词管理弹窗 ---------- */
(function initRulesModal() {
  const btn = $('#rulesBtn');
  const modal = $('#rulesModal');
  if (!btn || !modal) return;
  const tabMerch = $('#rulesTabMerch');
  const tabWallet = $('#rulesTabWallet');
  const paneMerch = $('#rulesPaneMerch');
  const paneWallet = $('#rulesPaneWallet');
  const matchSel = $('#ruleMatchSel');
  const merchInput = $('#ruleMerchInput');
  const catSel = $('#ruleCatSel');
  const applyChk = $('#ruleApplyChk');
  const addBtn = $('#ruleAddBtn');
  const searchInput = $('#rulesSearch');
  const countEl = $('#rulesCount');
  const listEl = $('#rulesList');
  const swInput = $('#swKwInput');
  const swAddBtn = $('#swAddBtn');
  const swApplyChk = $('#swApplyChk');
  const swListEl = $('#swList');
  const closeBtn = $('#rulesClose');
  const closeX = $('#rulesCloseX');

  let rulesCache = [];
  let catsCache = [];
  let swCache = [];

  function switchRulesTab(name) {
    const isM = name === 'merch';
    if (tabMerch) tabMerch.classList.toggle('on', isM);
    if (tabWallet) tabWallet.classList.toggle('on', !isM);
    if (paneMerch) paneMerch.hidden = !isM;
    if (paneWallet) paneWallet.hidden = isM;
  }

  function fillCatSelect(el, selected) {
    el.innerHTML = catsCache.map(c => `<option value="${esc(c)}"${c === selected ? ' selected' : ''}>${esc(c)}</option>`).join('');
  }

  function renderWalletList() {
    if (!swListEl) return;
    if (!swCache.length) {
      swListEl.innerHTML = '<div class="rules-empty" style="width:100%;padding:12px">暂无自定义关键词（系统已内置支付宝小荷包、余额宝、零钱通等）</div>';
      return;
    }
    swListEl.innerHTML = swCache.map(kw =>
      `<span class="sw-chip" data-kw="${esc(kw)}">${esc(kw)}<button type="button" class="sw-del" aria-label="删除">×</button></span>`
    ).join('');
  }

  function renderList() {
    const q = (searchInput.value || '').trim().toLowerCase();
    const rows = q ? rulesCache.filter(r => r.merchant.toLowerCase().includes(q) || r.cat.toLowerCase().includes(q)) : rulesCache;
    countEl.textContent = q ? `${rows.length} / ${rulesCache.length} 条` : `共 ${rulesCache.length} 条`;
    if (!rows.length) {
      listEl.innerHTML = `<div class="rules-empty">${rulesCache.length ? '没有匹配的规则' : '暂无已保存的商家分类规则'}</div>`;
      return;
    }
    listEl.innerHTML = rows.map(r => {
      const mMode = r.match === 'contains' ? 'contains' : 'exact';
      const tag = mMode === 'contains'
        ? '<span class="rule-tag contains">包含</span>'
        : '<span class="rule-tag">精确</span>';
      return (
        `<div class="rules-row" data-merch="${esc(r.merchant)}" data-match="${mMode}">` +
        `<span class="rk" title="${esc(r.merchant)}">${tag}${esc(r.merchant)}</span>` +
        `<span class="rc"><select class="r-cat" aria-label="修改分类">${catsCache.map(c => `<option value="${esc(c)}"${c === r.cat ? ' selected' : ''}>${esc(c)}</option>`).join('')}</select>` +
        `<button type="button" class="r-del">删除</button></span></div>`
      );
    }).join('');
  }

  async function fetchRules() {
    listEl.innerHTML = '<div class="rules-empty">加载中…</div>';
    try {
      const res = await fetch('/api/books/rules');
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.err || '加载失败');
      rulesCache = out.rules || [];
      catsCache = out.categories || [];
      swCache = out.self_wallet_keywords || [];
      fillCatSelect(catSel, catsCache[0] || '');
      renderList();
      renderWalletList();
    } catch (e) {
      listEl.innerHTML = `<div class="rules-empty">加载失败：${esc(e.message)}</div>`;
    }
  }

  async function saveRule(merchant, cat, applyExisting, match) {
    const res = await fetch('/api/books/rules', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ merchant, cat, apply_existing: !!applyExisting, match: match || 'exact' }),
    });
    const out = await res.json();
    if (!res.ok || !out.ok) throw new Error(out.err || '保存失败');
    rulesCache = out.rules || [];
    renderList();
    if (out.updated_txns > 0) {
      apiCache.clear();
      await reloadCurrent();
      toast(`已保存规则并刷新 ${out.updated_txns} 笔历史流水`);
    } else {
      toast('已保存分类规则');
    }
  }

  async function saveWalletKeywords(nextList, applyExisting) {
    const res = await fetch('/api/books/self_wallet', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ keywords: nextList, apply_existing: !!applyExisting }),
    });
    const out = await res.json();
    if (!res.ok || !out.ok) throw new Error(out.err || '保存失败');
    swCache = out.self_wallet_keywords || [];
    renderWalletList();
    if (out.updated_txns > 0) {
      apiCache.clear();
      await reloadCurrent();
      toast(`已更新关键词并将 ${out.updated_txns} 笔历史流水转为内部划转`);
    } else {
      toast('已更新自转钱包关键词');
    }
  }

  btn.addEventListener('click', () => {
    modal.hidden = false;
    switchRulesTab('merch');
    searchInput.value = '';
    fetchRules();
    setTimeout(() => merchInput.focus(), 20);
  });
  if (tabMerch) tabMerch.addEventListener('click', () => switchRulesTab('merch'));
  if (tabWallet) tabWallet.addEventListener('click', () => switchRulesTab('wallet'));
  closeBtn.addEventListener('click', () => { modal.hidden = true; });
  if (closeX) closeX.addEventListener('click', () => { modal.hidden = true; });
  modal.addEventListener('click', e => { if (e.target === modal) modal.hidden = true; });
  searchInput.addEventListener('input', renderList);

  addBtn.addEventListener('click', async () => {
    const m = merchInput.value.trim();
    const c = catSel.value;
    const mode = matchSel ? matchSel.value : 'exact';
    if (!m) { toast('请输入商家名称或关键词'); merchInput.focus(); return; }
    addBtn.disabled = true;
    try {
      await saveRule(m, c, applyChk.checked, mode);
      merchInput.value = '';
    } catch (e) {
      toast('保存失败：' + e.message);
    } finally {
      addBtn.disabled = false;
    }
  });

  if (swAddBtn && swInput) {
    swAddBtn.addEventListener('click', async () => {
      const kw = swInput.value.trim();
      if (!kw) { toast('请输入自转钱包关键词'); swInput.focus(); return; }
      swAddBtn.disabled = true;
      try {
        await saveWalletKeywords([...swCache, kw], swApplyChk && swApplyChk.checked);
        swInput.value = '';
      } catch (e) {
        toast('保存失败：' + e.message);
      } finally {
        swAddBtn.disabled = false;
      }
    });
  }

  if (swListEl) {
    swListEl.addEventListener('click', async e => {
      const del = e.target.closest('.sw-del');
      if (!del) return;
      const chip = del.closest('.sw-chip');
      const kw = chip && chip.dataset.kw;
      if (!kw) return;
      del.disabled = true;
      try {
        await saveWalletKeywords(swCache.filter(x => x !== kw), false);
      } catch (err) {
        toast('删除失败：' + err.message);
        del.disabled = false;
      }
    });
  }

  listEl.addEventListener('change', async e => {
    const sel = e.target.closest('.r-cat');
    if (!sel) return;
    const row = sel.closest('.rules-row');
    const m = row && row.dataset.merch;
    const mode = (row && row.dataset.match) || 'exact';
    if (!m) return;
    sel.disabled = true;
    try {
      await saveRule(m, sel.value, applyChk.checked, mode);
    } catch (err) {
      toast('更新失败：' + err.message);
      fetchRules();
    } finally {
      sel.disabled = false;
    }
  });

  listEl.addEventListener('click', async e => {
    const del = e.target.closest('.r-del');
    if (!del) return;
    const row = del.closest('.rules-row');
    const m = row && row.dataset.merch;
    const mode = (row && row.dataset.match) || 'exact';
    if (!m) return;
    del.disabled = true;
    try {
      const res = await fetch('/api/books/rules/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ merchant: m, match: mode }),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.err || '删除失败');
      rulesCache = out.rules || [];
      renderList();
      toast('已删除该条规则');
    } catch (err) {
      toast('删除失败：' + err.message);
      del.disabled = false;
    }
  });
})();
