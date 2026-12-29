/* ---- 记账页流水表格、侧边抽屉与行内编辑 ---- */
function renderCategoryFilter(d) {
  const sel = $('#catFilter');
  const cur = sel.value;
  const cats = [...new Set([].concat(d.categories_allowed || [], d.categories.map(x => x.name)))];
  sel.innerHTML = '<option value="">全部分类</option>' + cats.map(c => `<option value="${esc(c)}"${c === cur ? ' selected' : ''}>${esc(c)}</option>`).join('');
}

function visibleTxns() {
  const d = state.data;
  if (!d) return [];
  const mode = $('#typeFilter').value;
  const cat = $('#catFilter').value;
  const plat = $('#platFilter').value;
  const q = $('#search').value.trim().toLowerCase();
  const rows = d.transactions.filter(t => {
    if (t.dup_of && !$('#showDup').checked) return false;
    if (state.dayFilter && t.date !== state.dayFilter) return false;
    if (mode === 'spend' && t.type !== 'expense' && t.type !== 'refund') return false;
    if (mode === 'income' && !['expense', 'refund', 'income'].includes(t.type)) return false;
    if (cat && t.cat !== cat) return false;
    if (plat && (plat === '银行卡' ? !isBankPlat(t.platform) : t.platform !== plat)) return false;
    if (q) {
      const hay = [t.merchant, t.desc, t.note, t.raw_cat].join(' ').toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  const bAmt = t => (t.base_amount != null ? Number(t.base_amount) : Number(t.amount || 0));
  const sort = $('#sortSel').value;
  const byTime = (a, b) => (b.time || '').localeCompare(a.time || '');
  if (sort === 'amount_desc') rows.sort((a, b) => (bAmt(b) - bAmt(a)) || byTime(a, b));
  else if (sort === 'amount_asc') rows.sort((a, b) => (bAmt(a) - bAmt(b)) || byTime(a, b));
  else rows.sort(byTime);
  return rows;
}

function catCellHtml(t) {
  if (t.dup_of) return `<span class="chip">${esc(t.cat)}</span>`;
  const baseCats = (state.data && state.data.categories_allowed) || [];
  const cats = baseCats.includes(t.cat) ? baseCats : [t.cat, ...baseCats];
  return `<select class="cat-sel" data-id="${esc(t.id)}" aria-label="修改分类">${cats.map(c => `<option value="${esc(c)}"${c === t.cat ? ' selected' : ''}>${esc(c)}</option>`).join('')}</select>`;
}

function badgeHtml(t) {
  if (t.dup_of) return '<span class="chip">已核对</span>';
  if (t.type === 'income') return '<span class="chip">收入</span>';
  if (t.type === 'refund') return '<span class="chip">退款</span>';
  if (t.manual) return '<span class="chip">已改</span>';
  return '';
}

function noteTagHtml(t) {
  if (t.dup_of) return '';
  const n = (t.note || '').trim();
  return n
    ? `<span class="note-tag" data-note-id="${esc(t.id)}" title="点击编辑备注">${esc(n)}</span>`
    : `<span class="note-tag is-empty" data-note-id="${esc(t.id)}" title="点击添加备注">+ 备注</span>`;
}

function amountSign(t) {
  if (t.type === 'expense' || t.type === 'repayment' || (t.type === 'transfer' && isBankPlat(t.platform) && t.raw_cat === '充值')) return '−';
  if (t.type === 'income' || t.type === 'refund') return '+';
  return '';
}

function txnRowHtml(t, idx) {
  const amount = amountSign(t);
  const cls = t.type === 'income' ? 'amt-in' : (t.type === 'refund' ? 'amt-refund' : 'amt-out');
  const statusText = t.status || (isBankPlat(t.platform) ? '银行流水' : '');
  const mKey = (t.date || '').slice(0, 7);
  const selKey = `${mKey}|${t.id}`;
  const baseVal = t.base_amount != null ? Number(t.base_amount) : Number(t.amount || 0);
  const bc = typeof curCode === 'function' ? curCode() : 'CNY';
  const origSub = (t.currency && t.currency !== bc && typeof fmtMoney2 === 'function')
    ? `<small class="orig-cur-sub">${esc(fmtMoney2(t.amount, t.currency))}</small>`
    : '';
  const chk = t.dup_of ? '' : `<input type="checkbox" class="row-chk" data-idx="${idx}" data-key="${esc(selKey)}" data-month="${esc(mKey)}" data-id="${esc(t.id)}" data-amt="${baseVal}" ${state.selected.has(selKey) ? 'checked' : ''} aria-label="选择">`;
  const delBtn = (!t.dup_of && t.platform === '手动记账')
    ? `<button type="button" class="del-man" data-del-month="${esc(mKey)}" data-del-id="${esc(t.id)}" title="删除此条手动记录">×</button>`
    : '';
  const unlinkBtn = t.dup_of
    ? `<button type="button" class="btn-mini unlink-dup" data-unlink-month="${esc(mKey)}" data-unlink-id="${esc(t.id)}" title="撤销自动核对（不再自动合并）" style="margin-left:4px;padding:1px 5px;font-size:10.5px">撤销</button>`
    : '';
  return `<tr class="${t.dup_of ? 'rowdup' : ''}">
    <td class="chk-col">${chk}</td>
    <td class="date">${esc(fmtDate(t.date))}</td>
    <td>${catCellHtml(t)}</td>
    <td class="merchant" title="${esc(t.merchant)}"><span class="m-txt">${esc(t.merchant)}</span></td>
    <td><div class="desc-line"><span class="desc-txt" title="${esc(t.desc)}">${esc(t.desc)}</span>${noteTagHtml(t)}</div></td>
    <td class="plat">${esc(t.platform)}</td>
    <td class="plat" title="${esc(t.pay)}">${esc(t.pay)}</td>
    <td class="num priv ${cls}">${amount}${money(baseVal)}${origSub}</td>
    <td>${badgeHtml(t) || (statusText ? '<span class="chip">' + esc(statusText) + '</span>' : '')}${unlinkBtn}${delBtn}</td>
  </tr>`;
}

const PAGE_SIZE = 120;
function appendTableChunk() {
  const body = $('#txnBody');
  const rows = state.tableRows || [];
  const start = state.renderedCount || 0;
  if (start >= rows.length) return;
  const end = Math.min(rows.length, start + PAGE_SIZE);
  const oldMore = $('#loadMoreRow');
  if (oldMore) oldMore.remove();
  let html = '';
  for (let i = start; i < end; i++) html += txnRowHtml(rows[i], i);
  state.renderedCount = end;
  if (end < rows.length) {
    html += `<tr class="load-more-row" id="loadMoreRow"><td colspan="9">已显示 ${end} / ${rows.length} 笔 · 向下滚动或点击加载更多</td></tr>`;
  }
  if (start === 0) body.innerHTML = html;
  else body.insertAdjacentHTML('beforeend', html);
}

function syncBulkCatOptions() {
  const bc = $('#bulkCat');
  if (!bc || !state.data || !Array.isArray(state.data.categories_allowed)) return;
  const prev = bc.value;
  bc.innerHTML = state.data.categories_allowed.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('');
  if (prev && state.data.categories_allowed.includes(prev)) bc.value = prev;
}

function syncBulkBar() {
  const bar = $('#bulkBar');
  if (!bar) return;
  const n = state.selected.size;
  bar.hidden = n === 0;
  if (!n) return;
  let sum = 0;
  state.selected.forEach(v => { sum += v.amount || 0; });
  $('#bulkInfo').textContent = `已选 ${n} 笔 · 合计 ${money(sum)}`;
  syncBulkCatOptions();
}

function exportFilteredCsv() {
  const rows = state.tableRows || [];
  if (!rows.length) { toast('当前无明细可导出'); return; }
  const q = v => {
    let s = String(v == null ? '' : v);
    if (/^[=+\-@\t\r]/.test(s) && !/^-?\d+(?:\.\d+)?$/.test(s)) s = "'" + s;
    return '"' + s.replace(/"/g, '""') + '"';
  };
  const bc = typeof curCode === 'function' ? curCode() : 'CNY';
  const en = typeof isEn === 'function' && isEn();
  const hasForeign = rows.some(t => t.currency && t.currency !== bc);
  const lines = [hasForeign
    ? (en
      ? `Date,Time,Type,Category,Merchant,Description,Platform,Account,Amount,Currency,Converted (${bc}),Status,Note`
      : `日期,时间,类型,分类,商家,商品/说明,平台,支付方式,原币金额,币种,折算金额(${bc}),状态,备注`)
    : (en
      ? 'Date,Time,Type,Category,Merchant,Description,Platform,Account,Amount,Status,Note'
      : '日期,时间,类型,分类,商家,商品/说明,平台,支付方式,金额,状态,备注')];
  for (const t of rows) {
    const cols = hasForeign
      ? [t.date, t.time, t.type, t.cat, t.merchant, t.desc, t.platform, t.pay, t.amount, t.currency || 'CNY', t.base_amount != null ? t.base_amount : t.amount, t.status, t.note]
      : [t.date, t.time, t.type, t.cat, t.merchant, t.desc, t.platform, t.pay, t.amount, t.status, t.note];
    lines.push(cols.map(q).join(','));
  }
  const blob = new Blob(['\uFEFF' + lines.join('\r\n')], {type: 'text/csv;charset=utf-8;'});
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  const periodSlug = isRangeMode() ? (state.rangeStart + '_' + state.rangeEnd) : (state.month || 'all');
  a.download = `${en ? 'Prisvest_Ledger' : 'Prisvest_账单'}_${periodSlug}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast(`已导出 ${rows.length} 笔 CSV`);
}

function renderTable() {
  const rows = visibleTxns();
  const body = $('#txnBody');
  state.tableRows = rows;
  state.renderedCount = 0;
  if (state.selected.size) {
    const visKeys = new Set();
    for (const t of rows) {
      if (!t.dup_of) visKeys.add(`${(t.date || '').slice(0, 7)}|${t.id}`);
    }
    for (const k of Array.from(state.selected.keys())) {
      if (!visKeys.has(k)) state.selected.delete(k);
    }
    const sa = $('#selAll');
    if (sa) {
      const selectableCount = visKeys.size;
      sa.checked = selectableCount > 0 && state.selected.size === selectableCount;
    }
    syncBulkBar();
  } else {
    const sa = $('#selAll');
    if (sa) sa.checked = false;
  }
  body.innerHTML = '';
  appendTableChunk();

  const catSel = $('#catFilter').value;
  let dupCount = 0, shownTotal = 0, shownInc = 0, shownReimb = 0, shownOffset = 0, crCount = 0, crNet = 0;
  for (const t of rows) {
    if (t.dup_of) { dupCount++; continue; }
    const bAmtVal = t.base_amount != null ? Number(t.base_amount) : Number(t.amount || 0);
    if (t.type === 'expense') shownTotal += bAmtVal;
    else if (t.type === 'refund') shownTotal -= bAmtVal;
    else if (t.type === 'income') {
      if (t.cat === '差旅报销') shownReimb += bAmtVal;
      else if (t.cat === '代付回款') shownOffset += bAmtVal;
      else shownInc += bAmtVal;
    }
    if (catSel && t.cat === catSel) {
      crCount++;
      if (t.type === 'expense') crNet += bAmtVal;
      else if (t.type === 'refund') crNet -= bAmtVal;
    }
  }
  const allowInReimb = (!$('#search').value.trim() && !catSel && !$('#platFilter').value && !state.dayFilter && state.data.totals && state.data.totals.reimb_allowance) || 0;
  const hiddenTransfers = (state.data.unconfirmed || []).length;
  let info = `${rows.length} 笔${dupCount ? `（含已核对 ${dupCount}）` : ''} · 净支出 ${money(shownTotal)}${shownInc > 0 ? ` · 收入 ${money(shownInc)}` : ''}${shownReimb > 0 ? ` · 差旅报销 ${money(shownReimb)}${allowInReimb > 0 ? `（含补贴 ${money0(allowInReimb)}）` : ''}` : ''}${shownOffset > 0 ? ` · 代付回款 ${money(shownOffset)}` : ''}`;
  if (catSel) info += ` · ${esc(catSel)} ${crCount} 笔 ${money(crNet)}`;
  $('#dayChip').hidden = !state.dayFilter;
  if (state.dayFilter) $('#dayChip').textContent = `${state.dayFilter.slice(5)} ×`;
  if (hiddenTransfers && $('#typeFilter').value !== 'all') {
    info += ` · <a href="#" id="hiddenTransfers" style="color:var(--warn);text-decoration:none">另有 ${hiddenTransfers} 笔银行转出未计入</a>`;
  }
  $('#listInfo').innerHTML = info;
  const hl = $('#hiddenTransfers');
  if (hl) hl.addEventListener('click', e => { e.preventDefault(); showTransfers(); });
  const sort = $('#sortSel').value;
  $('#amountArrow').textContent = sort === 'amount_desc' ? ' ↓' : (sort === 'amount_asc' ? ' ↑' : '');
}

function drawerRowHtml(t) {
  const amount = amountSign(t);
  const cls = t.type === 'income' ? 'amt-in' : (t.type === 'refund' ? 'amt-refund' : 'amt-out');
  const baseVal = t.base_amount != null ? Number(t.base_amount) : Number(t.amount || 0);
  const isFx = t.currency && t.currency !== curCode();
  const origSub = isFx ? `<small class="orig-cur-sub">${esc(t.currency)} ${fmtMoney2(t.amount, t.currency)}</small>` : '';
  return `<tr class="${t.dup_of ? 'rowdup' : ''}">
    <td class="date">${esc(fmtDate(t.date))}</td>
    <td>${catCellHtml(t)}</td>
    <td><div class="merchant">${esc(t.merchant)}</div><div class="desc-line"><span class="desc-txt" title="${esc(t.desc)}">${esc(t.desc)}</span>${noteTagHtml(t)}</div></td>
    <td class="num ${cls}" style="text-align:right">${amount}${money(baseVal)}${origSub}</td>
    <td>${badgeHtml(t) || (t.platform ? `<span class="chip">${esc(t.platform)}</span>` : '')}</td>
  </tr>`;
}

const DRAWER_PAGE_SIZE = 120;
function appendDrawerChunk() {
  const tbody = $('#drawerTbody');
  const rows = state.drawerRows || [];
  if (!tbody) return;
  const start = state.drawerRendered || 0;
  if (start >= rows.length) return;
  const end = Math.min(rows.length, start + DRAWER_PAGE_SIZE);
  const oldMore = $('#drawerMoreRow');
  if (oldMore) oldMore.remove();
  let html = '';
  for (let i = start; i < end; i++) html += drawerRowHtml(rows[i]);
  state.drawerRendered = end;
  if (end < rows.length) {
    html += `<tr class="load-more-row" id="drawerMoreRow"><td colspan="5">已显示 ${end} / ${rows.length} 笔 · 点击加载更多</td></tr>`;
  }
  tbody.insertAdjacentHTML('beforeend', html);
  const moreRow = $('#drawerMoreRow');
  if (moreRow) moreRow.addEventListener('click', appendDrawerChunk);
}

function openDrawer(opts) {
  const d = state.data;
  if (!d) return;
  state.drawerFilter = opts;
  const showDups = $('#showDup').checked;
  const rows = d.transactions.filter(t => {
    if (t.dup_of && !showDups) return false;
    if (opts.cat && t.cat !== opts.cat) return false;
    if (opts.date && t.date !== opts.date) return false;
    if (opts.merchant && t.merchant !== opts.merchant) return false;
    if (opts.platform && (opts.platform === '银行卡' ? !isBankPlat(t.platform) : t.platform !== opts.platform)) return false;
    if (opts.type && t.type !== opts.type) return false;
    if (opts.raw_cat && t.raw_cat !== opts.raw_cat) return false;
    if (opts.onlyUnreviewedReimb && !(d.unreviewed_reimb || []).some(u => u.id === t.id)) return false;
    return true;
  }).sort((a, b) => (b.time || '').localeCompare(a.time || ''));
  const bAmt = t => (t.base_amount != null ? Number(t.base_amount) : Number(t.amount || 0));
  const counted = rows.filter(t => !t.dup_of);
  const net = counted.filter(t => t.type === 'expense').reduce((s, t) => s + bAmt(t), 0)
    - counted.filter(t => t.type === 'refund').reduce((s, t) => s + bAmt(t), 0);
  const inc = counted.filter(t => t.type === 'income' && t.cat !== '差旅报销' && t.cat !== '代付回款').reduce((s, t) => s + bAmt(t), 0);
  const reimbAmt = counted.filter(t => t.type === 'income' && t.cat === '差旅报销').reduce((s, t) => s + bAmt(t), 0);
  const offsetAmt = counted.filter(t => t.type === 'income' && t.cat === '代付回款').reduce((s, t) => s + bAmt(t), 0);
  $('#drawerTitle').textContent = `${rangeText()} · ${opts.title || '明细'}`;
  if (opts.type === 'transfer') {
    const sumAmt = counted.reduce((s, t) => s + bAmt(t), 0);
    $('#drawerInfo').textContent = `${rows.length} 笔${rows.length !== counted.length ? `（含已核对 ${rows.length - counted.length}）` : ''} · 合计 ${money(sumAmt)}`;
  } else {
    $('#drawerInfo').textContent = `${rows.length} 笔${rows.length !== counted.length ? `（含已核对 ${rows.length - counted.length}）` : ''} · 净支出 ${money(net)}${inc > 0 ? ` · 收入 ${money(inc)}` : ''}${reimbAmt > 0 ? ` · 差旅报销 ${money(reimbAmt)}` : ''}${offsetAmt > 0 ? ` · 代付回款 ${money(offsetAmt)}` : ''}`;
  }
  state.drawerRows = rows;
  state.drawerRendered = 0;
  $('#drawerBody').innerHTML = rows.length
    ? `<table><thead><tr><th style="width:56px">日期</th><th style="width:100px">分类</th><th>商家 / 说明</th><th class="num" style="width:108px;text-align:right">金额</th><th style="width:94px">状态</th></tr></thead><tbody id="drawerTbody"></tbody></table>`
    : '<p class="note" style="margin-top:18px">没有匹配的流水。</p>';
  if (rows.length) appendDrawerChunk();
  $('#drawerMask').classList.add('open');
  $('#drawer').classList.add('open');
  $('#drawer').setAttribute('aria-hidden', 'false');
  document.body.style.overflow = 'hidden';
}

function closeDrawer() {
  const wasOpen = $('#drawer').classList.contains('open');
  $('#drawerMask').classList.remove('open');
  $('#drawer').classList.remove('open');
  $('#drawer').setAttribute('aria-hidden', 'true');
  document.body.style.overflow = '';
  state.drawerFilter = null;
  if (wasOpen && state.dayFilter) {
    state.dayFilter = null;
    if (state.data) { renderDailyCalendar(state.data); renderTable(); }
  }
}

function txnMonthById(id) {
  const t = (state.data && state.data.transactions || []).find(x => x.id === id);
  return (t && t.date) ? t.date.slice(0, 7) : state.month;
}

async function updateCat(id, cat) {
  const remember = $('#rememberMerchant').checked;
  const apply_same_merchant = $('#batchMerchant').checked;
  const month = txnMonthById(id);
  try {
    const res = await fetch('/api/books/txn', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({month, id, cat, remember, apply_same_merchant})
    });
    const out = await res.json();
    if (!out.ok) throw new Error(out.err || '保存失败');
    toast(out.updated > 1 ? `已更新分类（共 ${out.updated} 笔）` : '已更新分类');
    apiCache.clear();
    await reloadCurrent();
    if (state.drawerFilter) openDrawer(state.drawerFilter);
  } catch (e) {
    toast('保存失败：' + e.message);
  }
}

async function updateNote(id, note) {
  const month = txnMonthById(id);
  try {
    const res = await fetch('/api/books/txn', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({month, id, note})
    });
    const out = await res.json();
    if (!out.ok) throw new Error(out.err || '保存失败');
    toast('已保存备注');
    apiCache.clear();
    await reloadCurrent();
    if (state.drawerFilter) openDrawer(state.drawerFilter);
  } catch (e) {
    toast('保存失败：' + e.message);
  }
}

function startNoteEdit(span) {
  const id = span.dataset.noteId;
  const t = (state.data && state.data.transactions || []).find(x => x.id === id);
  const oldVal = (t && t.note) || '';
  const inp = document.createElement('input');
  inp.className = 'note-edit';
  inp.value = oldVal;
  inp.placeholder = '输入备注，回车保存';
  span.replaceWith(inp);
  inp.focus();
  let done = false;
  const cancelEdit = () => {
    if (inp.isConnected) inp.replaceWith(span);
  };
  const commit = () => {
    if (done) return;
    done = true;
    const val = inp.value.trim();
    if (val !== oldVal) updateNote(id, val);
    else cancelEdit();
  };
  inp.addEventListener('keydown', e => {
    if (e.key === 'Enter') commit();
    else if (e.key === 'Escape') { e.stopPropagation(); done = true; cancelEdit(); }
  });
  inp.addEventListener('blur', commit);
}
