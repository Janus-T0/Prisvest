/* ---- 全站公共前端工具：转义、多币种、隐私模式、Toast、主题切换、无边框窗口与自定义 Tooltip ---- */
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
}[c]));

/* ---------- 多币种注册表与格式化 ---------- */
const _uiTr = s => (typeof tr === 'function' ? tr(s) : s);
const _uiEn = () => (typeof isEn === 'function' && isEn());
const CURRENCIES = {
  CNY: { code: 'CNY', symbol: '¥', name: '人民币', name_en: 'Chinese Yuan', unit: '元', decimals: 2 },
  USD: { code: 'USD', symbol: '$', name: '美元', name_en: 'US Dollar', unit: 'USD', decimals: 2 },
  HKD: { code: 'HKD', symbol: 'HK$', name: '港币', name_en: 'Hong Kong Dollar', unit: 'HKD', decimals: 2 },
  EUR: { code: 'EUR', symbol: '€', name: '欧元', name_en: 'Euro', unit: 'EUR', decimals: 2 },
  GBP: { code: 'GBP', symbol: '£', name: '英镑', name_en: 'British Pound', unit: 'GBP', decimals: 2 },
  JPY: { code: 'JPY', symbol: '¥', name: '日元', name_en: 'Japanese Yen', unit: 'JPY', decimals: 0 },
  SGD: { code: 'SGD', symbol: 'S$', name: '新加坡元', name_en: 'Singapore Dollar', unit: 'SGD', decimals: 2 },
  AUD: { code: 'AUD', symbol: 'A$', name: '澳元', name_en: 'Australian Dollar', unit: 'AUD', decimals: 2 },
  CAD: { code: 'CAD', symbol: 'C$', name: '加元', name_en: 'Canadian Dollar', unit: 'CAD', decimals: 2 },
  TWD: { code: 'TWD', symbol: 'NT$', name: '新台币', name_en: 'New Taiwan Dollar', unit: 'TWD', decimals: 0 },
};
const CURRENCY_ORDER = ['CNY', 'USD', 'HKD', 'EUR', 'GBP', 'JPY', 'SGD', 'AUD', 'CAD', 'TWD'];
const curCode = () => {
  const attr = (document.documentElement && document.documentElement.getAttribute)
    ? (document.documentElement.getAttribute('data-currency') || '')
    : '';
  const up = String(attr).toUpperCase();
  return CURRENCIES[up] ? up : 'CNY';
};
const curMeta = code => CURRENCIES[String(code || curCode()).toUpperCase()] || CURRENCIES.CNY;
const curSym = code => curMeta(code).symbol;
const curUnit = code => {
  const m = curMeta(code);
  return (_uiEn() && m.code === 'CNY') ? 'CNY' : m.unit;
};
const fmtMoney0 = (n, code) => {
  const m = curMeta(code);
  const v = Math.round(Number(n) || 0);
  return (v < 0 ? '-' : '') + m.symbol + Math.abs(v).toLocaleString(_uiEn() ? 'en-US' : 'zh-CN');
};
const fmtMoney2 = (n, code) => {
  const m = curMeta(code);
  const d = m.decimals;
  const f = d === 0 ? 1 : 100;
  const v = Math.round((Number(n) || 0) * f) / f;
  return (v < 0 ? '-' : '') + m.symbol + Math.abs(v).toLocaleString(_uiEn() ? 'en-US' : 'zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
};
const fmtMoneyCompact = (n, code) => {
  const c = curMeta(code).code;
  const v = Math.abs(Number(n) || 0);
  const num = Number(n) || 0;
  if (c === 'CNY' && !_uiEn()) {
    if (v >= 10000) return (num / 10000).toFixed(1).replace(/\.0$/, '') + '万';
    if (v >= 1000) return Math.round(num).toLocaleString('zh-CN');
    return String(Math.round(num * 100) / 100);
  }
  if (v >= 1000000) return (num / 1000000).toFixed(1).replace(/\.0$/, '') + 'M';
  if (v >= 1000) return (num / 1000).toFixed(1).replace(/\.0$/, '') + 'K';
  return String(Math.round(num * 100) / 100);
};
const currencyOptionsHtml = sel => {
  const s = curMeta(sel).code;
  const en = _uiEn();
  return CURRENCY_ORDER.map(c => {
    const m = CURRENCIES[c];
    return `<option value="${c}"${c === s ? ' selected' : ''}>${c} ${esc(en ? m.name_en : m.name)} (${esc(m.symbol)})</option>`;
  }).join('');
};
const currencyShortOptionsHtml = sel => {
  const s = curMeta(sel).code;
  return CURRENCY_ORDER.map(c => `<option value="${c}"${c === s ? ' selected' : ''}>${c}</option>`).join('');
};
const applyCurrencyUnits = (root) => {
  const scope = root || document;
  const u = curUnit();
  const s = curSym();
  if (scope.querySelectorAll) {
    scope.querySelectorAll('.cur-unit').forEach(el => { el.textContent = u; });
    scope.querySelectorAll('.cur-sym').forEach(el => { el.textContent = s; });
  }
};
const normalizeAssetCode = code => {
  const s = String(code == null ? '' : code).trim();
  return /^\d{6}$/.test(s) ? s : s.toUpperCase();
};
const isValidAssetCode = code => {
  const c = normalizeAssetCode(code);
  if (/^\d{6}$/.test(c)) return true;
  if (!/^(?=.*[A-Z])[A-Z0-9][A-Z0-9.\-]{0,14}$/.test(c)) return false;
  if (c.includes('..') || c.startsWith('.') || c.startsWith('-') || c.endsWith('.') || c.endsWith('-')) return false;
  return true;
};
window.normalizeAssetCode = normalizeAssetCode;
window.isValidAssetCode = isValidAssetCode;

window.CURRENCIES = CURRENCIES;
window.CURRENCY_ORDER = CURRENCY_ORDER;
window.curCode = curCode;
window.curMeta = curMeta;
window.curSym = curSym;
window.curUnit = curUnit;
window.fmtMoney0 = fmtMoney0;
window.fmtMoney2 = fmtMoney2;
window.fmtMoneyCompact = fmtMoneyCompact;
window.currencyOptionsHtml = currencyOptionsHtml;
window.currencyShortOptionsHtml = currencyShortOptionsHtml;
window.applyCurrencyUnits = applyCurrencyUnits;

/* ---------- 隐私模式 ---------- */
const PRIV_KEY = 'prisvest-privacy';
function setPrivacy(on) {
  document.documentElement.classList.toggle('privacy-mode', !!on);
  try { localStorage.setItem(PRIV_KEY, on ? '1' : '0'); } catch (e) {}
  const btn = document.getElementById('privacyBtn');
  if (!btn) return;
  const lbl = btn.querySelector('.btn-label');
  if (lbl) lbl.textContent = _uiTr(on ? '显示' : '隐私');
  const ico = btn.querySelector('.ico-priv');
  if (ico) ico.innerHTML = on
    ? '<path d="M3 3l18 18"/><path d="M10.6 10.6A2 2 0 0 0 13.4 13.4"/><path d="M9.9 5.1A10.9 10.9 0 0 1 12 5c6 0 10 7 10 7a18.5 18.5 0 0 1-3.2 4.2M6.2 6.2A18.5 18.5 0 0 0 2 12s4 7 10 7a10.4 10.4 0 0 0 5.3-1.5"/>'
    : '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>';
}
try { if (localStorage.getItem(PRIV_KEY) === '1') setPrivacy(true); } catch (e) {}

/* ---------- Toast ---------- */
function toast(msg, ms = 2200) {
  const t = document.getElementById('toast');
  if (!t) return;
  t.textContent = _uiTr(msg);
  t.classList.add('on');
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove('on'), ms);
}

/* ---------- 侧边栏投资待办徽标文案 ---------- */
function formatInvestBadge(sb, spOpen) {
  const todos = (sb && sb.invest_todos) || 0;
  const alertOn = !!(sb && sb.invest_alert);
  const radarOn = spOpen !== undefined ? !!spOpen : !!(sb && sb.sp500_open);
  const extras = (alertOn ? 1 : 0) + (radarOn ? 1 : 0);
  const n = todos + extras;
  if (n <= 0) return { n: 0, text: '', title: '', alert: false };
  const text = todos > 0
    ? `本月待办 ${todos}${extras > 0 ? '+' : ''}`
    : (alertOn ? (extras > 1 ? `提醒 ${extras}` : '提醒') : '雷达');
  const title = [
    todos ? `${todos} 项本月待办` : '',
    alertOn ? '触发行情/止盈提醒' : '',
    radarOn ? 'QDII 雷达出现买入窗口' : '',
  ].filter(Boolean).join(' · ');
  return { n, text, title, alert: alertOn };
}

/* ---------- 统一 Escape 顶层浮层关闭 ---------- */
const _escHandlers = [];
function registerEscHandler(fn, priority = 0) {
  _escHandlers.push({ fn, priority });
  _escHandlers.sort((a, b) => b.priority - a.priority);
}
function registerModalEsc(elOrId, priority = 30, onClose = null) {
  registerEscHandler(() => {
    const el = typeof elOrId === 'string' ? document.getElementById(elOrId) : elOrId;
    if (!el || el.hidden) return false;
    if (onClose) onClose(el);
    else el.hidden = true;
    return true;
  }, priority);
}
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape' || e.defaultPrevented) return;
  for (const h of _escHandlers) {
    if (h.fn(e) === true) {
      e.preventDefault();
      return;
    }
  }
});

/* ---------- 公共深色切角确认弹窗（替代原生 confirm） ---------- */
let _uiConfirmState = null;
function _ensureUiConfirm() {
  let m = document.getElementById('uiConfirmModal');
  if (m) return m;
  m = document.createElement('div');
  m.id = 'uiConfirmModal';
  m.className = 'modal';
  m.hidden = true;
  m.style.zIndex = '240';
  m.innerHTML =
    '<div class="box" style="width:min(440px,92vw)">' +
    '<div class="modal-head"><h3 id="uiConfirmTitle">确认操作</h3><button type="button" class="modal-x" id="uiConfirmX" aria-label="关闭">×</button></div>' +
    '<p class="confirm-msg" id="uiConfirmMsg"></p>' +
    '<div class="foot"><button type="button" id="uiConfirmCancel">取消</button><button type="button" id="uiConfirmOk" class="primary">确认</button></div>' +
    '</div>';
  document.body.appendChild(m);
  if (typeof window._observeModalScroll === 'function') window._observeModalScroll(m);
  const done = val => {
    if (!_uiConfirmState) { m.hidden = true; return; }
    const resolve = _uiConfirmState.resolve;
    _uiConfirmState = null;
    m.hidden = true;
    resolve(val);
  };
  m.querySelector('#uiConfirmCancel').addEventListener('click', () => done(false));
  m.querySelector('#uiConfirmX').addEventListener('click', () => done(false));
  m.querySelector('#uiConfirmOk').addEventListener('click', () => done(true));
  registerEscHandler(() => {
    if (!m.hidden && _uiConfirmState) { done(false); return true; }
    return false;
  }, 70);
  return m;
}
function uiConfirm(message, opts = {}) {
  return new Promise(resolve => {
    const m = _ensureUiConfirm();
    if (_uiConfirmState) _uiConfirmState.resolve(false);
    _uiConfirmState = { resolve };
    m.querySelector('#uiConfirmTitle').textContent = _uiTr(opts.title || '确认操作');
    m.querySelector('#uiConfirmMsg').textContent = _uiTr(String(message || ''));
    m.querySelector('#uiConfirmCancel').textContent = _uiTr(opts.cancelText || '取消');
    const okBtn = m.querySelector('#uiConfirmOk');
    okBtn.textContent = _uiTr(opts.okText || '确认');
    m.hidden = false;
    setTimeout(() => { try { okBtn.focus(); } catch (e) {} }, 20);
  });
}

/* ---------- 公共滑动分段控件 ---------- */
const _segUpdaters = [];
function initSegmented(sel) {
  const el = document.querySelector(sel);
  if (!el) return;
  el.classList.add('seg-sliding');
  const thumb = document.createElement('i');
  thumb.className = 'seg-thumb';
  thumb.setAttribute('aria-hidden', 'true');
  el.insertBefore(thumb, el.firstChild);
  const update = () => {
    const on = el.querySelector('button.on');
    const ready = !!(on && on.offsetWidth > 0);
    el.classList.toggle('seg-ready', ready);
    if (!ready) { thumb.style.opacity = '0'; return; }
    thumb.style.opacity = '1';
    thumb.style.width = on.offsetWidth + 'px';
    thumb.style.transform = `translateX(${on.offsetLeft}px)`;
  };
  _segUpdaters.push(update);
  if (typeof MutationObserver !== 'undefined') {
    new MutationObserver(update).observe(el, { subtree: true, attributes: true, attributeFilter: ['class'] });
  }
  if (typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(update).observe(el);
  }
  requestAnimationFrame(update);
}
window._syncSegmented = () => _segUpdaters.forEach(fn => fn());
if (typeof window !== 'undefined') {
  window.addEventListener('resize', window._syncSegmented);
}

/* ---------- 公共应用内更新检查弹窗 ---------- */
function renderReleaseNotes(md) {
  const raw = String(md || '').replace(/\r\n?/g, '\n').trim();
  if (!raw) return `<p class="upd-empty">${esc(_uiTr('无更新说明'))}</p>`;
  const fmtInline = s => esc(s)
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>');
  const out = [];
  let inList = false;
  const closeList = () => { if (inList) { out.push('</ul>'); inList = false; } };
  for (const line of raw.split('\n')) {
    const t = line.trim();
    if (!t) { closeList(); continue; }
    const h = t.match(/^#{2,4}\s+(.+)$/);
    if (h) { closeList(); out.push(`<h4>${fmtInline(h[1])}</h4>`); continue; }
    const li = t.match(/^[-*]\s+(.+)$/);
    if (li) {
      if (!inList) { out.push('<ul>'); inList = true; }
      out.push(`<li>${fmtInline(li[1])}</li>`);
      continue;
    }
    closeList();
    out.push(`<p>${fmtInline(t)}</p>`);
  }
  closeList();
  return out.join('');
}

function formatBytes(bytes) {
  const n = Math.max(0, Number(bytes) || 0);
  if (n < 1024) return `${Math.round(n)} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function initUpdateModal(defaultVersion = '1.1.0') {
  const btn = document.getElementById('updateBtn');
  const modal = document.getElementById('updateModal');
  if (!btn || !modal) return;
  const lbl = document.getElementById('updLbl');
  const dot = document.getElementById('updDot');
  const metaEl = document.getElementById('updMeta');
  const notesEl = document.getElementById('updNotes');
  const progEl = document.getElementById('updProg');
  const progStage = document.getElementById('updProgStage');
  const progPct = document.getElementById('updProgPct');
  const progTrack = document.getElementById('updProgTrack');
  const progFill = document.getElementById('updProgFill');
  const progBytes = document.getElementById('updProgBytes');
  const progSpeed = document.getElementById('updProgSpeed');
  const recheckBtn = document.getElementById('updRecheck');
  const linkEl = document.getElementById('updReleaseLink');
  const cancelBtn = document.getElementById('updCancel');
  const applyBtn = document.getElementById('updApply');
  const closeBtn = document.getElementById('updClose');
  const closeX = document.getElementById('updCloseX');
  const CACHE_KEY = 'prisvest-upd-check';
  const SEEN_KEY = 'prisvest-upd-seen';
  const ACTIVE_KEY = 'prisvest-upd-active';
  let lastInfo = null;
  let isChecking = false;
  let isApplying = false;
  let isRestarting = false;
  let pollTimer = null;
  if (lbl) lbl.textContent = `v${defaultVersion}`;

  const stopPolling = () => {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  };

  const restoreLbl = () => {
    if (!lbl) return;
    if (lastInfo && lastInfo.has_update && lastInfo.latest) lbl.textContent = `新版 v${lastInfo.latest}`;
    else lbl.textContent = `v${(lastInfo && lastInfo.current) || defaultVersion}`;
  };

  const markSeen = () => {
    if (lastInfo && lastInfo.has_update && lastInfo.latest) {
      try { localStorage.setItem(SEEN_KEY, String(lastInfo.latest)); } catch (e) {}
    }
  };

  const closeUpdateModal = () => {
    if (isRestarting) return;
    modal.hidden = true;
    markSeen();
  };

  const renderProgressUI = (st) => {
    const state = (st && st.state) || 'idle';
    const pct = Math.max(0, Math.min(100, Math.round(Number(st && st.percent) || 0)));
    const downloaded = Math.max(0, Number(st && st.downloaded) || 0);
    const total = Math.max(0, Number(st && st.total) || 0);
    const speed = Math.max(0, Number(st && st.speed) || 0);
    const ver = (st && st.version) || (lastInfo && lastInfo.latest) || '';

    if (progEl) progEl.hidden = false;
    if (progStage) progStage.textContent = (st && st.message) || '准备更新…';
    if (progPct) progPct.textContent = `${pct}%`;
    if (progTrack) progTrack.setAttribute('aria-valuenow', String(pct));
    if (progFill) {
      const indeterminate = (state === 'checking') || (state === 'downloading' && total <= 0);
      progFill.classList.toggle('is-indeterminate', indeterminate);
      progFill.style.width = indeterminate ? '' : `${pct}%`;
    }
    if (progBytes) {
      if (state === 'downloading') {
        progBytes.textContent = total > 0 ? `${formatBytes(downloaded)} / ${formatBytes(total)}` : formatBytes(downloaded);
      } else if (state === 'verifying' || state === 'extracting') {
        progBytes.textContent = '校验通过后自动安装';
      } else if (state === 'restarting') {
        progBytes.textContent = '请稍候，无需任何操作';
      } else {
        progBytes.textContent = '';
      }
    }
    if (progSpeed) {
      if (state === 'downloading' && speed > 0) progSpeed.textContent = `${formatBytes(speed)}/s`;
      else if (state === 'downloading' && !modal.hidden) progSpeed.textContent = '';
      else progSpeed.textContent = '';
    }
    if (lbl) lbl.textContent = `更新中 ${pct}%`;
    if (state === 'restarting') {
      isRestarting = true;
      if (cancelBtn) cancelBtn.hidden = true;
      if (closeBtn) closeBtn.disabled = true;
      if (closeX) closeX.disabled = true;
      if (recheckBtn) recheckBtn.disabled = true;
      if (applyBtn) {
        applyBtn.hidden = false;
        applyBtn.disabled = true;
        applyBtn.textContent = '正在重启…';
      }
      metaEl.innerHTML = `更新已就绪，正在自动重启并应用 <b>v${esc(ver)}</b>…`;
    } else {
      if (cancelBtn) {
        cancelBtn.hidden = false;
        if (st && st.message === '正在取消更新…') {
          cancelBtn.disabled = true;
          cancelBtn.textContent = '正在取消…';
        }
      }
      if (recheckBtn) recheckBtn.disabled = true;
      if (applyBtn) {
        applyBtn.hidden = false;
        applyBtn.disabled = true;
        applyBtn.textContent = `更新中 ${pct}%`;
      }
    }
  };

  const resetActiveUI = () => {
    isApplying = false;
    isRestarting = false;
    stopPolling();
    try { sessionStorage.removeItem(ACTIVE_KEY); } catch (e) {}
    if (progEl) progEl.hidden = true;
    if (cancelBtn) {
      cancelBtn.hidden = true;
      cancelBtn.disabled = false;
      cancelBtn.textContent = '取消更新';
    }
    if (closeBtn) closeBtn.disabled = false;
    if (closeX) closeX.disabled = false;
    if (recheckBtn) recheckBtn.disabled = false;
    restoreLbl();
  };

  const pollProgress = async () => {
    stopPolling();
    try {
      const res = await fetch('/api/update/progress');
      const st = await res.json();
      const state = (st && st.state) || 'idle';
      if (state === 'restarting') {
        try { sessionStorage.removeItem(ACTIVE_KEY); } catch (e) {}
        renderProgressUI(st);
        return;
      }
      if (state === 'canceled') {
        resetActiveUI();
        if (lastInfo) renderInfo(lastInfo);
        if (applyBtn) {
          applyBtn.disabled = false;
          applyBtn.textContent = '立即更新并重启';
        }
        if (typeof toast === 'function') toast('已取消更新');
        return;
      }
      if (state === 'error') {
        resetActiveUI();
        metaEl.innerHTML = `更新失败：${esc((st && st.err) || '网络异常')}`;
        if (applyBtn && (!lastInfo || (lastInfo.frozen && lastInfo.download_url && lastInfo.sha_url))) {
          applyBtn.hidden = false;
          applyBtn.disabled = false;
          applyBtn.textContent = '重试更新';
        }
        return;
      }
      if (st && st.active) {
        isApplying = true;
        renderProgressUI(st);
        pollTimer = setTimeout(pollProgress, 350);
      } else {
        resetActiveUI();
        if (lastInfo) renderInfo(lastInfo);
      }
    } catch (err) {
      if (isApplying && !isRestarting) {
        pollTimer = setTimeout(pollProgress, 800);
      }
    }
  };

  const renderInfo = (info, { allowAutoOpen = false } = {}) => {
    lastInfo = info;
    if (dot) dot.hidden = !(info && info.has_update);
    if (!isApplying) restoreLbl();
    if (!info) return;
    if (linkEl && info.release_url && /^https:\/\//i.test(String(info.release_url))) linkEl.href = info.release_url;
    else if (linkEl) linkEl.href = 'https://github.com/Janus-T0/Prisvest/releases';
    if (linkEl) linkEl.hidden = !!(info && (info.no_release || info.status === 'no_release'));
    if (!info.ok) {
      metaEl.innerHTML = `当前版本：<b>v${esc(info.current || defaultVersion)}</b><br>检查失败：${esc(info.err || info.message || '网络异常')}`;
      notesEl.hidden = true;
      notesEl.removeAttribute('data-no-i18n');
      applyBtn.hidden = true;
      closeBtn.textContent = '关闭';
      return;
    }
    if (info.has_update) {
      const tip = info.frozen ? '点击「立即更新并重启」将下载安装包、校验 SHA256 并原地升级（保留全部个人数据）。' : '当前为源码模式，请使用 git pull 更新。';
      metaEl.innerHTML = `当前版本：<b>v${esc(info.current)}</b> → 最新版本：<b>v${esc(info.latest)}</b><br>${esc(tip)}`;
      const hasNotes = !!(info.notes && String(info.notes).trim());
      if (hasNotes) notesEl.setAttribute('data-no-i18n', '');
      else notesEl.removeAttribute('data-no-i18n');
      notesEl.innerHTML = renderReleaseNotes(info.notes);
      notesEl.hidden = false;
      applyBtn.hidden = !(info.frozen && info.download_url && info.sha_url);
      if (!isApplying) {
        applyBtn.disabled = false;
        applyBtn.textContent = '立即更新并重启';
      }
      closeBtn.textContent = '暂不更新';
      if (allowAutoOpen && info.latest && modal.hidden && !isApplying) {
        let seen = '';
        try { seen = localStorage.getItem(SEEN_KEY) || ''; } catch (e) {}
        const anyOpen = document.querySelectorAll && [...document.querySelectorAll('.modal')].some(m => !m.hidden);
        if (seen !== String(info.latest) && !anyOpen) {
          modal.hidden = false;
          markSeen();
        }
      }
    } else {
      metaEl.innerHTML = `当前版本：<b>v${esc(info.current || defaultVersion)}</b><br>${esc(info.message || '当前已是最新版本')}`;
      notesEl.hidden = true;
      notesEl.removeAttribute('data-no-i18n');
      applyBtn.hidden = true;
      closeBtn.textContent = '关闭';
    }
  };

  const runCheck = async (force = false) => {
    if (isChecking || isApplying) return;
    isChecking = true;
    if (recheckBtn) recheckBtn.disabled = true;
    if (force) metaEl.textContent = '正在检查 GitHub Releases…';
    try {
      const res = await fetch('/api/update/check' + (force ? '?force=1' : ''));
      const info = await res.json();
      if (info && info.ok) {
        try { sessionStorage.setItem(CACHE_KEY, JSON.stringify(info)); } catch (e) {}
      }
      if (!isApplying) renderInfo(info, { allowAutoOpen: !force });
    } catch (err) {
      if (!isApplying) renderInfo({ ok: false, current: defaultVersion, err: err.message || String(err) });
    } finally {
      isChecking = false;
      if (recheckBtn && !isApplying) recheckBtn.disabled = false;
    }
  };

  btn.addEventListener('click', () => {
    modal.hidden = false;
    if (isApplying) {
      pollProgress();
      return;
    }
    if (lastInfo) renderInfo(lastInfo);
    else runCheck(false);
  });
  recheckBtn.addEventListener('click', () => runCheck(true));
  if (cancelBtn) {
    cancelBtn.addEventListener('click', async () => {
      if (!isApplying || isRestarting) return;
      cancelBtn.disabled = true;
      cancelBtn.textContent = '正在取消…';
      try {
        await fetch('/api/update/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      } catch (e) {
        cancelBtn.disabled = false;
        cancelBtn.textContent = '取消更新';
      }
    });
  }
  closeBtn.addEventListener('click', closeUpdateModal);
  if (closeX) closeX.addEventListener('click', closeUpdateModal);
  registerEscHandler(() => {
    if (!modal.hidden) {
      if (isRestarting) return true;
      closeUpdateModal();
      return true;
    }
    return false;
  }, 45);

  applyBtn.addEventListener('click', async () => {
    if (isApplying) return;
    isApplying = true;
    isRestarting = false;
    try { sessionStorage.setItem(ACTIVE_KEY, '1'); } catch (e) {}
    if (cancelBtn) {
      cancelBtn.hidden = false;
      cancelBtn.disabled = false;
      cancelBtn.textContent = '取消更新';
    }
    renderProgressUI({
      state: 'checking',
      percent: 2,
      message: '正在获取版本与校验信息…',
      version: (lastInfo && lastInfo.latest) || '',
    });
    try {
      const res = await fetch('/api/update/apply', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.err || '更新失败');
      if (out.status) renderProgressUI(out.status);
      pollTimer = setTimeout(pollProgress, 200);
    } catch (err) {
      resetActiveUI();
      metaEl.innerHTML = `更新失败：${esc(err.message || err)}`;
      applyBtn.disabled = false;
      applyBtn.textContent = '重试更新';
    }
  });

  try {
    const wasActive = sessionStorage.getItem(ACTIVE_KEY) === '1';
    const cached = sessionStorage.getItem(CACHE_KEY);
    if (cached) renderInfo(JSON.parse(cached), { allowAutoOpen: !wasActive });
    else if (!wasActive) setTimeout(() => runCheck(false), 2500);
    if (wasActive) pollProgress();
  } catch (e) {
    setTimeout(() => runCheck(false), 2500);
  }
}

/* ---------- 公共全应用数据备份 / 恢复弹窗 ---------- */
function initBackupModal(onRestored) {
  const openBtn = document.getElementById('backupModalBtn');
  const modal = document.getElementById('backupModal');
  const closeBtn = document.getElementById('backupModalClose');
  const exportBtn = document.getElementById('backupBtn');
  const restoreBtn = document.getElementById('restoreBtn');
  const fileInput = document.getElementById('restoreFileInput');
  const resultBox = document.getElementById('backupResult');
  const showBackupResult = (title, pathText, canReveal) => {
    if (!resultBox) return;
    resultBox.hidden = false;
    resultBox.innerHTML =
      `<div>${esc(title)}</div>` +
      (pathText ? `<div class="br-path">${esc(pathText)}</div>` : '') +
      (canReveal ? `<div class="br-act"><button type="button" id="backupRevealBtn">打开所在文件夹</button></div>` : '');
    const rev = document.getElementById('backupRevealBtn');
    if (rev) {
      rev.addEventListener('click', async () => {
        try {
          const r = await window.pywebview.api.reveal_backup();
          if (r && !r.ok) toast(r.err || '无法打开文件夹');
        } catch (e) {
          toast('打开文件夹失败：' + e.message);
        }
      });
    }
  };
  if (openBtn && modal) {
    openBtn.addEventListener('click', () => { modal.hidden = false; });
    if (closeBtn) closeBtn.addEventListener('click', () => { modal.hidden = true; });
    registerModalEsc(modal, 45);
  }
  if (exportBtn) {
    exportBtn.addEventListener('click', async () => {
      exportBtn.disabled = true;
      try {
        const api = window.pywebview && window.pywebview.api;
        if (api && typeof api.export_backup === 'function') {
          const out = await api.export_backup();
          if (out && out.canceled) return;
          if (!out || !out.ok) throw new Error((out && out.err) || '导出失败');
          showBackupResult('已保存本地备份（已排除授权码与账单密码）：', out.path, typeof api.reveal_backup === 'function');
          toast('已导出本地备份 ZIP');
          return;
        }
        const res = await fetch('/api/backup/export');
        if (!res.ok) {
          let msg = '导出失败';
          try { const j = await res.json(); if (j.err) msg = j.err; } catch (e) {}
          throw new Error(msg);
        }
        const blob = await res.blob();
        const disp = res.headers.get('Content-Disposition') || '';
        const m = disp.match(/filename="([^"]+)"/);
        const fname = m ? m[1] : `prisvest_backup_${new Date().toISOString().slice(0, 10)}.zip`;
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = fname;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        showBackupResult('已通过浏览器下载（请到默认「下载」文件夹查看）：', fname, false);
        toast('已导出本地备份 ZIP（已排除授权码与账单密码）');
      } catch (e) {
        toast('备份导出失败：' + e.message);
      } finally {
        exportBtn.disabled = false;
      }
    });
  }
  if (restoreBtn && fileInput) {
    restoreBtn.addEventListener('click', () => {
      fileInput.value = '';
      fileInput.click();
    });
    fileInput.addEventListener('change', async () => {
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;
      const ok = await uiConfirm(
        `确定从「${file.name}」恢复本地数据？\n\n` +
        '• 按文件覆盖投资配置、分类规则与备份内包含的月份账单\n' +
        '• 若备份包含账单数据，本机多余的旧月份账单会被移出以保持精确一致\n' +
        '• 覆盖前会自动备份现有文件到 %LOCALAPPDATA%\\FinanceModel\\backups\n' +
        '• 本机邮箱授权码与账单密码会完整保留（新机无邮箱配置时自动还原账号外壳）',
        { title: '恢复本地备份', okText: '确认恢复' }
      );
      if (!ok) {
        fileInput.value = '';
        return;
      }
      restoreBtn.disabled = true;
      try {
        const res = await fetch('/api/backup/restore', {
          method: 'POST',
          headers: { 'Content-Type': 'application/zip' },
          body: file,
        });
        const out = await res.json();
        if (!res.ok || !out.ok) throw new Error(out.err || '恢复失败');
        const count = (out.restored || []).length;
        const shellTip = out.mail_shells_restored > 0
          ? `，已还原 ${out.mail_shells_restored} 个邮箱账号（请补充授权码）`
          : '';
        if (modal) modal.hidden = true;
        toast(`已恢复 ${count} 个数据文件${shellTip}`, 3200);
        if (typeof onRestored === 'function') await onRestored(out);
      } catch (e) {
        toast('恢复备份失败：' + e.message, 3200);
      } finally {
        restoreBtn.disabled = false;
        fileInput.value = '';
      }
    });
  }
}

/* ---------- 主题切换（含 View Transition 径向过渡） ---------- */
const THEME_KEY = 'fplan-theme';
function isDark() {
  const el = document.documentElement;
  return el.getAttribute('data-theme') === 'dark'
    || (!el.getAttribute('data-theme') && typeof matchMedia === 'function' && matchMedia('(prefers-color-scheme: dark)').matches);
}
function syncThemeBtn() {
  const btn = document.getElementById('themeBtn');
  if (!btn) return;
  const dark = isDark();
  const lbl = btn.querySelector('.btn-label');
  if (lbl) lbl.textContent = _uiTr(dark ? '浅色' : '深色');
  const ico = btn.querySelector('.ico-theme');
  if (ico) ico.innerHTML = dark
    ? '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>'
    : '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>';
}
let _activeThemeVt = null;
function runThemeSwitch(applyFn, originEl) {
  const el = document.documentElement;
  const reduced = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  if (reduced || typeof document.startViewTransition !== 'function') {
    if (!reduced) {
      el.classList.add('theme-switching');
      setTimeout(() => el.classList.remove('theme-switching'), 260);
    }
    applyFn();
    return;
  }
  const r = originEl && originEl.getBoundingClientRect ? originEl.getBoundingClientRect() : null;
  const x = r ? r.left + r.width / 2 : 116;
  const y = r ? r.top + r.height / 2 : window.innerHeight - 36;
  const endR = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
  const finalS = Math.ceil(endR / 0.34) + 16;
  if (_activeThemeVt) { try { _activeThemeVt.skipTransition(); } catch (e) {} }
  const vt = document.startViewTransition(applyFn);
  _activeThemeVt = vt;
  let downHit = null, downX = 0, downY = 0, nativeClicked = false;
  const onClick = () => { nativeClicked = true; };
  const onPointerDown = (e) => {
    if (_activeThemeVt !== vt) return;
    if (originEl && originEl.contains && originEl.contains(e.target)) return;
    downX = e.clientX; downY = e.clientY; nativeClicked = false;
    const rawEl = document.elementFromPoint ? document.elementFromPoint(e.clientX, e.clientY) : e.target;
    downHit = rawEl && rawEl.closest
      ? rawEl.closest('button,a,label,input,select,textarea,summary,[role="button"],[data-fund],[data-id],[data-v],[data-p]')
      : null;
    try { vt.skipTransition(); } catch (err) {}
  };
  const onPointerUp = (e) => {
    if (!downHit) return;
    const target = downHit;
    const moved = Math.hypot(e.clientX - downX, e.clientY - downY) > 8;
    downHit = null;
    if (moved) return;
    setTimeout(() => {
      if (nativeClicked || !target.isConnected) return;
      const tag = (target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'select' || tag === 'textarea') {
        try { target.focus(); } catch (err) {}
      } else {
        try { target.click(); } catch (err) {}
      }
    }, 0);
  };
  const onWheel = () => {
    if (_activeThemeVt === vt) { try { vt.skipTransition(); } catch (err) {} }
  };
  const onKeyDown = (e) => {
    if (_activeThemeVt === vt && e.key !== 'd' && e.key !== 'D') {
      try { vt.skipTransition(); } catch (err) {}
    }
  };
  const cleanup = () => {
    window.removeEventListener('pointerdown', onPointerDown, true);
    window.removeEventListener('pointerup', onPointerUp, true);
    window.removeEventListener('click', onClick, true);
    window.removeEventListener('wheel', onWheel, true);
    window.removeEventListener('keydown', onKeyDown, true);
    if (_activeThemeVt === vt) _activeThemeVt = null;
  };
  window.addEventListener('pointerdown', onPointerDown, true);
  window.addEventListener('pointerup', onPointerUp, true);
  window.addEventListener('click', onClick, true);
  window.addEventListener('wheel', onWheel, { capture: true, passive: true });
  window.addEventListener('keydown', onKeyDown, true);
  if (vt.finished) vt.finished.finally(cleanup);
  vt.ready.then(() => {
    el.animate(
      [
        { maskSize: '0px 0px', maskPosition: `${x}px ${y}px`, opacity: 0.35, offset: 0 },
        { opacity: 1, offset: 0.22 },
        { maskSize: `${finalS}px ${finalS}px`, maskPosition: `${x - finalS / 2}px ${y - finalS / 2}px`, opacity: 1, offset: 1 }
      ],
      { duration: 460, easing: 'cubic-bezier(0.38, 0.0, 0.72, 1.0)', fill: 'both', pseudoElement: '::view-transition-new(root)' }
    );
  }).catch(cleanup);
}
function applyThemeBtn() {
  runThemeSwitch(() => {
    const next = isDark() ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem(THEME_KEY, next); } catch (e) {}
    syncThemeBtn();
  }, document.getElementById('themeBtn'));
}
function getAppThemeMode() {
  try {
    const v = localStorage.getItem(THEME_KEY);
    if (v === 'light' || v === 'dark') return v;
  } catch (e) {}
  return 'system';
}
window.getAppThemeMode = getAppThemeMode;
window.setAppTheme = (mode, originEl) => {
  const m = (mode === 'light' || mode === 'dark') ? mode : 'system';
  runThemeSwitch(() => {
    if (m === 'system') {
      document.documentElement.removeAttribute('data-theme');
      try { localStorage.removeItem(THEME_KEY); } catch (e) {}
    } else {
      document.documentElement.setAttribute('data-theme', m);
      try { localStorage.setItem(THEME_KEY, m); } catch (e) {}
    }
    syncThemeBtn();
  }, originEl || document.getElementById('themeBtn'));
};
try {
  const _savedTheme = localStorage.getItem(THEME_KEY);
  if (_savedTheme) document.documentElement.setAttribute('data-theme', _savedTheme);
} catch (e) {}
syncThemeBtn();

/* ---------- 公共基础 UI 交互（主题/隐私/无边框窗口/自定义 Tooltip） ---------- */
(() => {
  const tBtn = document.getElementById('themeBtn');
  if (tBtn) tBtn.addEventListener('click', applyThemeBtn);
  const pBtn = document.getElementById('privacyBtn');
  if (pBtn) pBtn.addEventListener('click', () => setPrivacy(!document.documentElement.classList.contains('privacy-mode')));
  const kClose = document.getElementById('kbdClose');
  if (kClose) kClose.addEventListener('click', () => {
    const m = document.getElementById('kbdModal');
    if (m) m.hidden = true;
  });
  const kCloseX = document.getElementById('kbdCloseX');
  if (kCloseX) kCloseX.addEventListener('click', () => {
    const m = document.getElementById('kbdModal');
    if (m) m.hidden = true;
  });
  registerModalEsc('kbdModal', 20);

  if (typeof window === 'undefined' || typeof document === 'undefined') return;

  // Background scroll lock while any modal or drawer is open
  const syncScrollLock = () => {
    const anyModal = [...document.querySelectorAll('.modal')].some(m => !m.hidden);
    const anyDrawer = [...document.querySelectorAll('.drawer')].some(d => d.classList.contains('open'));
    document.documentElement.classList.toggle('modal-open', anyModal || anyDrawer);
  };
  let _scrollMo = null;
  if (typeof MutationObserver !== 'undefined') {
    _scrollMo = new MutationObserver(syncScrollLock);
    document.querySelectorAll('.modal').forEach(m => _scrollMo.observe(m, { attributes: true, attributeFilter: ['hidden'] }));
    document.querySelectorAll('.drawer').forEach(d => _scrollMo.observe(d, { attributes: true, attributeFilter: ['class'] }));
  }
  window._observeModalScroll = el => {
    if (_scrollMo && el) _scrollMo.observe(el, { attributes: true, attributeFilter: ['hidden'] });
    syncScrollLock();
  };
  syncScrollLock();

  // Frameless desktop window chrome (pywebview only)
  let winChromeInited = false;
  function initWinChrome() {
    if (winChromeInited) return;
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.win_close) return;
    winChromeInited = true;
    document.documentElement.classList.add('is-desktop');

    const drag = document.createElement('div');
    drag.className = 'win-drag';
    document.body.appendChild(drag);

    const ctrls = document.createElement('div');
    ctrls.className = 'win-ctrls';
    ctrls.innerHTML =
      '<button type="button" data-wc="min" aria-label="最小化"><svg viewBox="0 0 12 12"><path d="M2 6h8" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg></button>' +
      '<button type="button" data-wc="max" aria-label="最大化"><svg viewBox="0 0 12 12"><rect x="2.2" y="2.2" width="7.6" height="7.6" rx="1.4" fill="none" stroke="currentColor" stroke-width="1.3"/></svg></button>' +
      '<button type="button" class="win-close" data-wc="close" aria-label="关闭"><svg viewBox="0 0 12 12"><path d="M2.5 2.5l7 7M9.5 2.5l-7 7" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg></button>';
    document.body.appendChild(ctrls);

    const maxBtn = ctrls.querySelector('[data-wc="max"]');
    const syncMaxIcon = isMax => {
      document.documentElement.classList.toggle('is-max', !!isMax);
      maxBtn.innerHTML = isMax
        ? '<svg viewBox="0 0 12 12"><rect x="2" y="3.5" width="6.5" height="6.5" rx="1.1" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M4 3.5V2.5A1 1 0 0 1 5 1.5h4.5a1 1 0 0 1 1 1V7a1 1 0 0 1-1 1H8.5" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>'
        : '<svg viewBox="0 0 12 12"><rect x="2.2" y="2.2" width="7.6" height="7.6" rx="1.4" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>';
    };
    window._syncWinMax = syncMaxIcon;
    const toggleMax = () => Promise.resolve(api.win_toggle_max()).then(r => { if (r && typeof r.maximized === 'boolean') syncMaxIcon(r.maximized); });
    ctrls.querySelector('[data-wc="min"]').addEventListener('click', () => api.win_minimize());
    maxBtn.addEventListener('click', toggleMax);
    ctrls.querySelector('[data-wc="close"]').addEventListener('click', () => api.win_close());

    [drag, document.querySelector('.sidebar .brand')].forEach(el => {
      if (!el) return;
      el.addEventListener('mousedown', e => {
        if (e.button !== 0 || e.target.closest('button,a,input,select')) return;
        if (e.detail === 2) { toggleMax(); return; }
        Promise.resolve(api.win_drag()).then(r => { if (r && typeof r.maximized === 'boolean') syncMaxIcon(r.maximized); });
      });
    });

    ['n', 's', 'w', 'e', 'nw', 'ne', 'sw', 'se'].forEach(edge => {
      const h = document.createElement('div');
      h.className = 'win-edge ' + edge;
      let resizing = false, raf = 0;
      h.addEventListener('pointerdown', e => {
        if (e.button !== 0) return;
        resizing = true;
        try { h.setPointerCapture(e.pointerId); } catch (err) {}
        api.win_resize_begin(edge);
      });
      h.addEventListener('pointermove', () => {
        if (!resizing || raf) return;
        raf = requestAnimationFrame(() => { raf = 0; if (resizing) api.win_resize_move(); });
      });
      const stop = () => { resizing = false; };
      h.addEventListener('pointerup', stop);
      h.addEventListener('pointercancel', stop);
      document.body.appendChild(h);
    });
  }
  initWinChrome();
  window.addEventListener('pywebviewready', initWinChrome);

  // Sidebar nav ordering (drag-and-drop or swap button; persisted via /api/preferences)
  window.isInvestEnabled = () => document.documentElement.getAttribute('data-invest-off') !== '1';
  window.getNavOrder = () => (document.documentElement.getAttribute('data-nav-order') === 'books-first') ? ['books', 'invest'] : ['invest', 'books'];
  window.navigateByNavSlot = (idx) => {
    if (!window.isInvestEnabled()) { location.href = '/books'; return; }
    const order = window.getNavOrder();
    const target = order[idx] || (idx === 0 ? 'invest' : 'books');
    location.href = target === 'books' ? '/books' : '/invest';
  };
  window.applyNavOrderAttr = (order) => {
    if (Array.isArray(order) && order[0] === 'books') document.documentElement.setAttribute('data-nav-order', 'books-first');
    else document.documentElement.removeAttribute('data-nav-order');
  };
  window.saveNavOrder = async (nextOrder) => {
    const prev = window.getNavOrder();
    const norm = (Array.isArray(nextOrder) && nextOrder[0] === 'books') ? ['books', 'invest'] : ['invest', 'books'];
    window.applyNavOrderAttr(norm);
    try {
      const res = await fetch('/api/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nav_order: norm }),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error((out && out.err) || '保存失败');
      if (typeof DATA === 'object' && DATA && DATA.rules && DATA.rules.preferences) DATA.rules.preferences.nav_order = norm;
      if (typeof toast === 'function') toast(norm[0] === 'books' ? '已改为「记账 → 投资」（启动默认打开记账）' : '已改为「投资 → 记账」（启动默认打开投资）');
    } catch (err) {
      window.applyNavOrderAttr(prev);
      if (typeof toast === 'function') toast('调换顺序失败：' + (err.message || err));
    }
  };
  (function initSidebarNavOrder() {
    const navList = document.getElementById('navList');
    if (navList) {
      let activeItem = null, otherItem = null, startY = 0, pointerId = null;
      let dragged = false, suppressClick = false, willSwap = false;

      navList.addEventListener('click', e => {
        if (suppressClick) {
          e.preventDefault();
          e.stopPropagation();
          suppressClick = false;
        }
      }, true);

      navList.addEventListener('pointerdown', e => {
        if (e.button !== 0) return;
        const a = e.target.closest && e.target.closest('a[data-nav]');
        if (!a) return;
        const items = [...navList.querySelectorAll('a[data-nav]')].filter(x => !(x.dataset.nav === 'invest' && !window.isInvestEnabled()));
        if (items.length < 2) return;
        activeItem = a;
        otherItem = items.find(x => x !== a) || null;
        startY = e.clientY;
        pointerId = e.pointerId;
        dragged = false;
        willSwap = false;
      });

      const onMove = e => {
        if (!activeItem || e.pointerId !== pointerId) return;
        const dy = e.clientY - startY;
        if (!dragged && Math.abs(dy) < 6) return;
        if (!dragged) {
          dragged = true;
          activeItem.classList.add('dragging');
          try { if (activeItem.setPointerCapture) activeItem.setPointerCapture(pointerId); } catch (err) {}
        }
        e.preventDefault();
        const clamped = Math.max(-56, Math.min(56, dy));
        activeItem.style.transform = `translateY(${clamped}px)`;
        if (otherItem && activeItem.getBoundingClientRect && otherItem.getBoundingClientRect) {
          const cur = window.getNavOrder();
          const activeIsFirst = activeItem.dataset.nav === cur[0];
          const otherRect = otherItem.getBoundingClientRect();
          const otherMid = otherRect.top + otherRect.height / 2;
          willSwap = activeIsFirst ? (e.clientY > otherMid) : (e.clientY < otherMid);
          otherItem.classList.toggle('drag-over', willSwap);
        }
      };

      const finish = e => {
        if (!activeItem || (e && e.pointerId !== undefined && e.pointerId !== pointerId)) return;
        const didDrag = dragged;
        const doSwap = didDrag && willSwap;
        try { if (activeItem.releasePointerCapture && pointerId != null) activeItem.releasePointerCapture(pointerId); } catch (err) {}
        activeItem.classList.remove('dragging');
        activeItem.style.transform = '';
        if (otherItem) otherItem.classList.remove('drag-over');
        activeItem = null;
        otherItem = null;
        pointerId = null;
        dragged = false;
        willSwap = false;
        if (didDrag) {
          suppressClick = true;
          setTimeout(() => { suppressClick = false; }, 120);
        }
        if (doSwap) {
          const cur = window.getNavOrder();
          window.saveNavOrder([cur[1], cur[0]]);
        }
      };

      window.addEventListener('pointermove', onMove, { passive: false });
      window.addEventListener('pointerup', finish);
      window.addEventListener('pointercancel', finish);
    }
  })();

  // Global App Settings modal (dynamically mounted so dashboard & books share one source of truth)
  (function initAppSettings() {
    const openBtn = document.getElementById('appSettingsBtn');
    if (!openBtn) return;
    let modal = null;
    const ensureModal = () => {
      if (modal) return modal;
      modal = document.createElement('div');
      modal.id = 'appSettingsModal';
      modal.className = 'modal';
      modal.hidden = true;
      modal.innerHTML =
        '<div class="box" style="width:min(460px,92vw)">' +
        '<div class="modal-head"><h3>应用设置</h3><button type="button" class="modal-x" id="asCloseX" aria-label="关闭">×</button></div>' +
        '<div class="as-list">' +
          '<div class="as-row">' +
            '<div class="as-row-main"><b>启用投资模块</b><span class="as-hint">关闭后隐藏左侧「投资」入口，已有持仓数据不会删除。</span></div>' +
            '<label class="as-switch" aria-label="启用投资模块"><input type="checkbox" id="asInvestToggle"><i></i></label>' +
          '</div>' +
          '<div class="as-row" id="asNavRow">' +
            '<div class="as-row-main"><b>默认首页顺序</b><span class="as-hint">与左侧栏拖拽排序保持同步</span></div>' +
            '<div class="as-seg" id="asNavSeg"><button type="button" data-order="invest">投资优先</button><button type="button" data-order="books">记账优先</button></div>' +
          '</div>' +
          '<div class="as-row">' +
            '<div class="as-row-main"><b>外观主题</b><span class="as-hint">跟随系统或固定浅色/深色</span></div>' +
            '<div class="as-seg" id="asThemeSeg"><button type="button" data-theme-opt="system">跟随系统</button><button type="button" data-theme-opt="light">浅色</button><button type="button" data-theme-opt="dark">深色</button></div>' +
          '</div>' +
          '<div class="as-row">' +
            '<div class="as-row-main"><b>界面语言</b><span class="as-hint">切换界面显示语言（中文 / English）</span></div>' +
            '<div class="as-seg" id="asLangSeg" data-no-i18n><button type="button" data-lang-opt="en">English</button><button type="button" data-lang-opt="zh-CN">简体中文</button></div>' +
          '</div>' +
          '<div class="as-row">' +
            '<div class="as-row-main"><b>主显示币种</b><span class="as-hint">切换后自动按汇率折算外币持仓与账单</span></div>' +
            '<select id="asCurrencySel" class="as-sel" aria-label="主显示币种">' + currencyOptionsHtml(curCode()) + '</select>' +
          '</div>' +
          '<details class="as-fx-details" id="asFxDetails">' +
            '<summary><span>汇率设置</span><small id="asFxMeta">点击查看 / 自定义汇率</small></summary>' +
            '<div class="as-fx-body">' +
              '<div class="as-fx-bar">' +
                '<span class="as-hint" id="asFxStatus">加载中…</span>' +
                '<button type="button" id="asFxRefreshBtn">刷新汇率</button>' +
              '</div>' +
              '<div class="as-fx-grid" id="asFxGrid"></div>' +
              '<div class="as-fx-foot">' +
                '<button type="button" id="asFxResetBtn">恢复自动</button>' +
                '<button type="button" id="asFxSaveBtn" class="primary">保存汇率</button>' +
              '</div>' +
            '</div>' +
          '</details>' +
          '<div class="as-fb">' +
            '<img class="as-fb-qr as-fb-qq" src="/static/img/qq_group.jpg" alt="Prisvest QQ 交流群二维码">' +
            '<div class="as-fb-body">' +
              '<b>问题反馈与交流群</b>' +
              '<span class="as-fb-num as-fb-qq">QQ 群：1137523521</span>' +
              '<div class="as-fb-acts">' +
                '<button type="button" class="as-fb-qq" id="asCopyQqBtn">复制群号</button>' +
                '<a class="as-fb-link" href="https://github.com/Janus-T0/Prisvest/issues" target="_blank" rel="noopener noreferrer">GitHub Issues</a>' +
              '</div>' +
              '<span class="as-hint as-fb-qq">请勿在群内发送真实账单原件或个人金额截图。</span>' +
            '</div>' +
          '</div>' +
        '</div>' +
        '<button type="button" id="asGoInvestBtn" class="as-go" hidden>前往投资页配置持仓</button>' +
        '<div class="foot"><button type="button" id="asCloseBtn" class="primary">完成</button></div>' +
        '</div>';
      document.body.appendChild(modal);
      if (typeof window._observeModalScroll === 'function') window._observeModalScroll(modal);

      const invChk = modal.querySelector('#asInvestToggle');
      const navRow = modal.querySelector('#asNavRow');
      const goBtn = modal.querySelector('#asGoInvestBtn');
      const navBtns = [...modal.querySelectorAll('#asNavSeg button[data-order]')];
      const themeBtns = [...modal.querySelectorAll('#asThemeSeg button[data-theme-opt]')];
      const langBtns = [...modal.querySelectorAll('#asLangSeg button[data-lang-opt]')];

      const curSel = modal.querySelector('#asCurrencySel');
      const fxDetails = modal.querySelector('#asFxDetails');
      const fxMeta = modal.querySelector('#asFxMeta');
      const fxStatus = modal.querySelector('#asFxStatus');
      const fxGrid = modal.querySelector('#asFxGrid');
      const fxRefreshBtn = modal.querySelector('#asFxRefreshBtn');
      const fxResetBtn = modal.querySelector('#asFxResetBtn');
      const fxSaveBtn = modal.querySelector('#asFxSaveBtn');

      const renderFxState = (st) => {
        if (!st || !st.ok) return;
        const base = st.currency || curCode();
        const upd = (st.fx && st.fx.updated) || '内置参考';
        const src = (st.fx && st.fx.source) || 'default';
        const ovCount = base === 'CNY'
          ? Object.keys((st.fx && st.fx.overrides) || {}).length
          : Object.keys(((st.fx && st.fx.overrides_to_base) || {})[base] || {}).length;
        if (fxMeta) fxMeta.textContent = ovCount ? `含 ${ovCount} 项手动覆盖` : `更新于 ${upd}`;
        if (fxStatus) fxStatus.textContent = `1 单位外币折合 ${base} · ${upd}（${src}${ovCount ? `，含 ${ovCount} 项手动` : ''}）`;
        const rates = st.rates_to_base || {};
        if (fxGrid) {
          fxGrid.innerHTML = CURRENCY_ORDER.filter(c => c !== base).map(c => {
            const val = rates[c] != null ? rates[c] : '';
            return `<label class="as-fx-item"><span>1 ${esc(c)} =</span><input type="number" step="0.0001" min="0.000001" data-fx-code="${esc(c)}" value="${esc(String(val))}"><span>${esc(base)}</span></label>`;
          }).join('');
        }
      };

      const loadFxState = async () => {
        if (fxStatus) fxStatus.textContent = '正在加载汇率…';
        try {
          const res = await fetch('/api/fx');
          const out = await res.json();
          if (res.ok && out && out.ok) renderFxState(out);
          else if (fxStatus) fxStatus.textContent = '读取汇率失败';
        } catch (err) {
          if (fxStatus) fxStatus.textContent = '读取汇率失败';
        }
      };

      const syncUI = () => {
        const invOn = window.isInvestEnabled();
        if (invChk) invChk.checked = invOn;
        if (navRow) navRow.hidden = !invOn;
        const first = window.getNavOrder()[0];
        navBtns.forEach(b => b.classList.toggle('on', b.dataset.order === first));
        const curT = getAppThemeMode();
        themeBtns.forEach(b => b.classList.toggle('on', b.dataset.themeOpt === curT));
        const curL = typeof getLang === 'function' ? getLang() : 'en';
        langBtns.forEach(b => b.classList.toggle('on', b.dataset.langOpt === curL));
        if (curSel) curSel.value = curCode();
      };
      modal._syncUI = syncUI;

      if (curSel) curSel.addEventListener('change', async () => {
        const nextCur = curSel.value;
        const prevCur = curCode();
        if (nextCur === prevCur) return;
        curSel.disabled = true;
        try {
          const res = await fetch('/api/preferences', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ currency: nextCur }),
          });
          const out = await res.json();
          if (!res.ok || !out.ok) throw new Error((out && out.err) || '保存失败');
          document.documentElement.setAttribute('data-currency', nextCur);
          toast(`已切换主币种为 ${nextCur}，正在刷新…`, 1400);
          setTimeout(() => { location.reload(); }, 250);
        } catch (err) {
          curSel.value = prevCur;
          toast('切换币种失败：' + (err.message || err));
          curSel.disabled = false;
        }
      });

      if (fxDetails) fxDetails.addEventListener('toggle', () => {
        if (fxDetails.open) loadFxState();
      });

      if (fxRefreshBtn) fxRefreshBtn.addEventListener('click', async () => {
        fxRefreshBtn.disabled = true;
        const oldTxt = fxRefreshBtn.textContent;
        fxRefreshBtn.textContent = '刷新中…';
        try {
          const res = await fetch('/api/fx/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
          const out = await res.json();
          if (!res.ok || !out.ok) throw new Error((out && out.err) || '刷新失败');
          renderFxState(out);
          toast('汇率已更新并重新折算');
        } catch (err) {
          toast('刷新汇率失败：' + (err.message || err));
        } finally {
          fxRefreshBtn.disabled = false;
          fxRefreshBtn.textContent = oldTxt;
        }
      });

      if (fxResetBtn) fxResetBtn.addEventListener('click', async () => {
        fxResetBtn.disabled = true;
        try {
          const res = await fetch('/api/fx/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ clear: true }),
          });
          const out = await res.json();
          if (!res.ok || !out.ok) throw new Error((out && out.err) || '操作失败');
          renderFxState(out);
          toast('已恢复自动汇率');
        } catch (err) {
          toast('恢复失败：' + (err.message || err));
        } finally {
          fxResetBtn.disabled = false;
        }
      });

      if (fxSaveBtn) fxSaveBtn.addEventListener('click', async () => {
        const overrides = {};
        if (fxGrid) fxGrid.querySelectorAll('input[data-fx-code]').forEach(inp => {
          const v = inp.value.trim();
          const orig = (inp.defaultValue || '').trim();
          if (v === orig) return;
          if (v === '') overrides[inp.dataset.fxCode] = '';
          else overrides[inp.dataset.fxCode] = Number(v);
        });
        if (!Object.keys(overrides).length) { toast('未修改任何汇率'); return; }
        fxSaveBtn.disabled = true;
        try {
          const res = await fetch('/api/fx/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ overrides }),
          });
          const out = await res.json();
          if (!res.ok || !out.ok) throw new Error((out && out.err) || '保存失败');
          renderFxState(out);
          toast('已保存自定义汇率并重算');
        } catch (err) {
          toast('保存失败：' + (err.message || err));
        } finally {
          fxSaveBtn.disabled = false;
        }
      });

      invChk.addEventListener('change', async () => {
        const nextVal = !!invChk.checked;
        invChk.disabled = true;
        try {
          const res = await fetch('/api/preferences', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ enable_invest: nextVal }),
          });
          const out = await res.json();
          if (!res.ok || !out.ok) throw new Error((out && out.err) || '保存失败');
          if (nextVal) {
            document.documentElement.removeAttribute('data-invest-off');
            if (goBtn) goBtn.hidden = location.pathname === '/invest';
            toast('已启用投资模块');
          } else {
            document.documentElement.setAttribute('data-invest-off', '1');
            if (goBtn) goBtn.hidden = true;
            toast('已切换为纯记账模式（已有持仓数据已保留）');
            if (location.pathname === '/invest' || location.pathname === '/') {
              setTimeout(() => { location.href = '/books'; }, 280);
            }
          }
          if (typeof DATA === 'object' && DATA && DATA.rules && DATA.rules.preferences) DATA.rules.preferences.enable_invest = nextVal;
          syncUI();
        } catch (err) {
          invChk.checked = !nextVal;
          toast('保存失败：' + (err.message || err));
        } finally {
          invChk.disabled = false;
        }
      });

      navBtns.forEach(b => b.addEventListener('click', async () => {
        const first = b.dataset.order === 'books' ? 'books' : 'invest';
        const next = first === 'books' ? ['books', 'invest'] : ['invest', 'books'];
        await window.saveNavOrder(next);
        syncUI();
      }));

      themeBtns.forEach(b => b.addEventListener('click', () => {
        window.setAppTheme(b.dataset.themeOpt, b);
        themeBtns.forEach(x => x.classList.toggle('on', x === b));
      }));

      langBtns.forEach(b => b.addEventListener('click', async () => {
        const nextL = b.dataset.langOpt === 'en' ? 'en' : 'zh-CN';
        const curL = typeof getLang === 'function' ? getLang() : 'en';
        if (nextL === curL) return;
        langBtns.forEach(x => { x.disabled = true; });
        try {
          const res = await fetch('/api/preferences', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ language: nextL }),
          });
          const out = await res.json();
          if (!res.ok || !out.ok) throw new Error((out && out.err) || '保存失败');
          if (typeof setLang === 'function') setLang(nextL);
          location.reload();
        } catch (err) {
          langBtns.forEach(x => { x.disabled = false; });
          toast('保存失败：' + (err.message || err));
        }
      }));

      const copyQqBtn = modal.querySelector('#asCopyQqBtn');
      if (copyQqBtn) copyQqBtn.addEventListener('click', async () => {
        const qq = '1137523521';
        let copied = false;
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(qq);
            copied = true;
          }
        } catch (_) {}
        if (!copied) {
          try {
            const ta = document.createElement('textarea');
            ta.value = qq;
            ta.setAttribute('readonly', '');
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.select();
            copied = document.execCommand('copy');
            ta.remove();
          } catch (_) {}
        }
        toast(copied ? '已复制 QQ 群号 1137523521' : '请手动复制群号：1137523521');
      });
      if (goBtn) goBtn.addEventListener('click', () => { location.href = '/invest'; });
      const close = () => { modal.hidden = true; };
      modal.querySelector('#asCloseX').addEventListener('click', close);
      modal.querySelector('#asCloseBtn').addEventListener('click', close);
      registerModalEsc(modal, 45);
      return modal;
    };

    openBtn.addEventListener('click', () => {
      const m = ensureModal();
      const goBtn = m.querySelector('#asGoInvestBtn');
      if (goBtn) goBtn.hidden = true;
      m._syncUI();
      m.hidden = false;
    });
  })();

  // Unified architectural tooltip (replaces native browser title popups)
  const tipEl = document.getElementById('uiTip');
  if (tipEl) {
    let tipTimer = 0, activeTipTarget = null, tipX = 0, tipY = 0;
    const hideTip = () => {
      clearTimeout(tipTimer); tipTimer = 0; activeTipTarget = null;
      tipEl.classList.remove('on', 'has-money');
    };
    const placeTip = (cx, cy) => {
      const tw = tipEl.offsetWidth || 120, th = tipEl.offsetHeight || 28;
      let left = cx + 12;
      let top = cy + 16;
      if (left + tw > window.innerWidth - 8) left = cx - tw - 12;
      if (top + th > window.innerHeight - 8) top = cy - th - 12;
      left = Math.max(8, Math.min(window.innerWidth - tw - 8, left));
      top = Math.max(8, Math.min(window.innerHeight - th - 8, top));
      tipEl.style.left = Math.round(left) + 'px';
      tipEl.style.top = Math.round(top) + 'px';
    };
    const promoteTitles = (node) => {
      let cur = node && node.nodeType === 1 ? node : null;
      while (cur && cur.nodeType === 1) {
        if (cur.hasAttribute && cur.hasAttribute('title')) {
          const v = cur.getAttribute('title');
          if (v) cur.setAttribute('data-tip', v);
          cur.removeAttribute('title');
        }
        cur = cur.parentElement;
      }
    };
    document.addEventListener('mouseover', e => {
      tipX = e.clientX; tipY = e.clientY;
      promoteTitles(e.target);
      const t = e.target && e.target.closest ? e.target.closest('[data-tip]') : null;
      if (!t) { hideTip(); return; }
      if (t === activeTipTarget) return;
      hideTip();
      activeTipTarget = t;
      const txt = _uiTr(t.getAttribute('data-tip') || '');
      if (!txt) return;
      const delay = t.classList && t.classList.contains('help-q') ? 60 : 180;
      tipTimer = setTimeout(() => {
        if (activeTipTarget !== t) return;
        tipEl.textContent = txt;
        tipEl.classList.toggle('has-money', !(t.classList && t.classList.contains('help-q')) && /[¥￥€£元]|(?:HK|NT|US|S|A|C)\$|\$\d|(?:USD|HKD|EUR|GBP|JPY|SGD|AUD|CAD|TWD|CNY)\b/.test(txt));
        tipEl.style.left = '-9999px';
        tipEl.style.top = '-9999px';
        tipEl.classList.add('on');
        placeTip(tipX, tipY);
      }, delay);
    }, true);
    document.addEventListener('focusin', e => {
      const t = e.target && e.target.closest ? e.target.closest('.help-q[data-tip]') : null;
      if (!t || !t.getBoundingClientRect) return;
      hideTip();
      activeTipTarget = t;
      const txt = _uiTr(t.getAttribute('data-tip') || '');
      if (!txt) return;
      const r = t.getBoundingClientRect();
      tipEl.textContent = txt;
      tipEl.classList.remove('has-money');
      tipEl.style.left = '-9999px';
      tipEl.style.top = '-9999px';
      tipEl.classList.add('on');
      placeTip(r.left + r.width / 2, r.bottom);
    }, true);
    document.addEventListener('focusout', e => {
      if (e.target && e.target.closest && e.target.closest('.help-q[data-tip]')) hideTip();
    }, true);
    document.addEventListener('mousemove', e => {
      if (!activeTipTarget) return;
      tipX = e.clientX; tipY = e.clientY;
      if (tipEl.classList.contains('on')) placeTip(tipX, tipY);
    }, true);
    document.addEventListener('mouseout', e => {
      if (!activeTipTarget) return;
      const rel = e.relatedTarget;
      if (rel && activeTipTarget.contains && activeTipTarget.contains(rel)) return;
      hideTip();
    }, true);
    document.addEventListener('pointerdown', hideTip, true);
    document.addEventListener('keydown', hideTip, true);
    window.addEventListener('scroll', hideTip, true);
    window.addEventListener('blur', hideTip);
    document.addEventListener('focusin', e => {
      const el = e.target;
      if (el && el.tagName === 'INPUT' && el.type === 'number' && el.value === '0') {
        try { el.select(); } catch (_) {}
      }
    }, true);
  }
})();
