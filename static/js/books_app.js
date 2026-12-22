/* ---- 记账页全局事件绑定、微交互动效与页面启动 ---- */

/* ---------- 页面事件 ---------- */
$('#monthSel').addEventListener('change', e => {
  state.preset = 'single';
  state.dups = $('#showDup').checked;
  load(e.target.value);
});
$('#rangeSeg').addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b || !state.allMonths.length) return;
  const p = b.dataset.p;
  state.preset = p;
  state.dups = $('#showDup').checked;
  const ms = state.allMonths;
  if (p === 'single') {
    load(state.month || ms[ms.length - 1]);
  } else if (p === 'all') {
    loadRange(ms[0], ms[ms.length - 1]);
  } else if (p === 'custom') {
    const s = (!isRangeMode() && ms.length >= 3) ? ms[ms.length - 3] : (state.rangeStart || ms[0]);
    const end = state.rangeEnd || ms[ms.length - 1];
    loadRange(s, end);
  } else {
    const n = Number(p);
    loadRange(ms[Math.max(0, ms.length - n)], ms[ms.length - 1]);
  }
});
const onCustomRangeChange = () => {
  state.preset = 'custom';
  state.dups = $('#showDup').checked;
  loadRange($('#startMonthSel').value, $('#endMonthSel').value);
};
$('#startMonthSel').addEventListener('change', onCustomRangeChange);
$('#endMonthSel').addEventListener('change', onCustomRangeChange);

if ($('#sideStatus')) $('#sideStatus').addEventListener('click', openKbdModal);
if ($('#exportCsvBtn')) $('#exportCsvBtn').addEventListener('click', exportFilteredCsv);

if ($('#selAll')) $('#selAll').addEventListener('change', e => {
  const checked = e.target.checked;
  state.selected.clear();
  if (checked && state.tableRows) {
    state.tableRows.forEach(t => {
      if (t.dup_of) return;
      const m = (t.date || '').slice(0, 7);
      state.selected.set(`${m}|${t.id}`, {month: m, id: t.id, amount: Number(t.amount || 0)});
    });
  }
  document.querySelectorAll('#txnBody .row-chk').forEach(c => { c.checked = checked; });
  syncBulkBar();
});
if ($('#bulkClear')) $('#bulkClear').addEventListener('click', () => {
  state.selected.clear();
  const sa = $('#selAll'); if (sa) sa.checked = false;
  document.querySelectorAll('#txnBody .row-chk').forEach(c => { c.checked = false; });
  syncBulkBar();
});
if ($('#bulkApply')) $('#bulkApply').addEventListener('click', async () => {
  const cat = $('#bulkCat').value;
  if (!cat || !state.selected.size) return;
  const items = Array.from(state.selected.values()).map(v => ({month: v.month, id: v.id}));
  try {
    const res = await fetch('/api/books/bulk', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({items, cat}),
    });
    const out = await res.json();
    if (!out.ok) throw new Error(out.err || '批量修改失败');
    state.selected.clear();
    const sa = $('#selAll'); if (sa) sa.checked = false;
    syncBulkBar();
    apiCache.clear();
    toast(`已批量更新 ${out.updated} 笔`);
    await reloadCurrent();
  } catch (e) { toast('批量修改失败：' + e.message); }
});

registerEscHandler(() => { if (activeZipPwdCancel) { activeZipPwdCancel(); return true; } return false; }, 60);
registerModalEsc('importModal', 50);
registerModalEsc('manualModal', 40);
registerModalEsc('budgetModal', 40);
registerModalEsc('rulesModal', 40);
registerEscHandler(() => {
  const d = $('#drawer');
  if (d && d.classList.contains('open')) { closeDrawer(); return true; }
  return false;
}, 10);
{
  let searchTimer;
  $('#search').addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(renderTable, 120); });
}
['#typeFilter', '#catFilter', '#platFilter'].forEach(sel => {
  $(sel).addEventListener('input', renderTable);
});
const tableWrapEl = document.querySelector('.tablewrap');
if (tableWrapEl) {
  tableWrapEl.addEventListener('scroll', () => {
    if (state.tableRows && state.renderedCount < state.tableRows.length &&
        tableWrapEl.scrollTop + tableWrapEl.clientHeight >= tableWrapEl.scrollHeight - 260) {
      appendTableChunk();
    }
  }, { passive: true });
}
$('#showDup').addEventListener('change', () => { state.dups = $('#showDup').checked; reloadCurrent(); });
$('#sortSel').addEventListener('change', renderTable);
$('#amountTh').addEventListener('click', () => {
  $('#sortSel').value = $('#sortSel').value === 'amount_desc' ? 'amount_asc' : 'amount_desc';
  renderTable();
});
$('#dailyToggle').addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b) return;
  state.dailyView = b.dataset.view;
  document.querySelectorAll('#dailyToggle button').forEach(x => x.classList.toggle('on', x === b));
  if (state.data) renderDaily(state.data);
});
$('#dayChip').addEventListener('click', () => {
  state.dayFilter = null;
  renderTable();
  if (state.data) renderDaily(state.data);
});
document.addEventListener('click', async e => {
  const rc = e.target.closest('.row-chk');
  if (rc) {
    const idx = +rc.dataset.idx;
    const applyRow = (rowIdx, chk) => {
      const t = state.tableRows && state.tableRows[rowIdx];
      if (!t || t.dup_of) return;
      const m = (t.date || '').slice(0, 7);
      const key = `${m}|${t.id}`;
      if (chk) state.selected.set(key, {month: m, id: t.id, amount: Number(t.amount || 0)});
      else state.selected.delete(key);
    };
    if (e.shiftKey && state.lastChkIdx >= 0 && state.tableRows) {
      const a = Math.min(state.lastChkIdx, idx), b = Math.max(state.lastChkIdx, idx);
      for (let i = a; i <= b; i++) applyRow(i, rc.checked);
      document.querySelectorAll('#txnBody .row-chk').forEach(el => {
        el.checked = state.selected.has(el.dataset.key);
      });
    } else {
      applyRow(idx, rc.checked);
    }
    state.lastChkIdx = idx;
    syncBulkBar();
    return;
  }
  const ul = e.target.closest('.unlink-dup[data-unlink-id]');
  if (ul) {
    if (!await uiConfirm('确认这不是同一笔？撤销后将恢复计入支出，且后续不再自动核对。', { title: '撤销核对', okText: '确认撤销' })) return;
    try {
      const res = await fetch('/api/books/unlink_dup', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({month: ul.dataset.unlinkMonth, id: ul.dataset.unlinkId}),
      });
      const out = await res.json();
      if (!out.ok) throw new Error(out.err || '撤销失败');
      apiCache.clear();
      toast('已撤销核对');
      await reloadCurrent();
    } catch (err) { toast('撤销失败：' + err.message); }
    return;
  }
  const dm = e.target.closest('.del-man[data-del-id]');
  if (dm) {
    if (!await uiConfirm('确认删除这条手动录入的记录？', { title: '删除记录', okText: '确认删除' })) return;
    try {
      const res = await fetch('/api/books/delete_manual', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({month: dm.dataset.delMonth, id: dm.dataset.delId}),
      });
      const out = await res.json();
      if (!out.ok) throw new Error(out.err || '删除失败');
      apiCache.clear();
      toast('已删除手动记录');
      await reloadCurrent();
    } catch (err) { toast('删除失败：' + err.message); }
    return;
  }
  const lm = e.target.closest('#loadMoreRow');
  if (lm) { appendTableChunk(); return; }
  const cb = e.target.closest('.cat-btn[data-id]');
  if (cb) {
    const id = cb.dataset.id, cur = cb.dataset.cat;
    const cats = (state.data && state.data.categories_allowed) || [];
    const sel = document.createElement('select');
    sel.dataset.id = id;
    sel.innerHTML = cats.map(c => `<option ${c === cur ? 'selected' : ''}>${esc(c)}</option>`).join('');
    cb.replaceWith(sel);
    sel.focus();
    const restore = () => {
      if (!sel.parentNode) return;
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'cat-btn'; b.dataset.id = id; b.dataset.cat = sel.value || cur;
      b.textContent = (sel.value || cur) + ' ▾';
      sel.replaceWith(b);
    };
    sel.addEventListener('change', () => { updateCat(id, sel.value); restore(); });
    sel.addEventListener('blur', restore);
    return;
  }
  const sp = e.target.closest('.note-tag[data-note-id]');
  if (sp) startNoteEdit(sp);
});
$('#drawerClose').addEventListener('click', closeDrawer);
$('#drawerMask').addEventListener('click', closeDrawer);
document.addEventListener('keydown', e => {
  if (e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
  if (/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
  if (e.key === '1') location.href = '/invest';
  else if (e.key === '2') location.href = '/books';
  else if (e.key === 'd' || e.key === 'D') applyThemeBtn();
  else if (e.key === 'p' || e.key === 'P') setPrivacy(!document.documentElement.classList.contains('privacy-mode'));
  else if (e.key === '/') { e.preventDefault(); $('#search').focus(); }
  else if (e.key === '?') openKbdModal();
});
window.addEventListener('resize', (() => {
  let h;
  return () => { clearTimeout(h); h = setTimeout(redrawCharts, 150); };
})());

load();

/* ---- UI Motion & Micro-interactions ---- */
(() => {
  if (typeof window === 'undefined' || typeof performance === 'undefined' || typeof requestAnimationFrame !== 'function') return;

  // 1. Sliding segmented controls (shared via common.js)
  initSegmented('#rangeSeg');
  initSegmented('#dailyToggle');

  // 3. Staggered card entrance
  document.querySelectorAll('.grid > .card, .kpis .card, .grid2 .card, #investCard, #listCard').forEach((c, i) => {
    c.style.setProperty('--stagger', Math.min(i, 5));
  });
})();
