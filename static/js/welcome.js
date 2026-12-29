/* ---- Prisvest 冷启动欢迎页与分步初始化向导 ---- */
(() => {
  const heroEl = document.getElementById('wlHero');
  const wizEl = document.getElementById('wlWizard');
  const stepperEl = document.getElementById('wlStepper');
  const prevBtn = document.getElementById('wlPrevBtn');
  const skipStepBtn = document.getElementById('wlStepSkipBtn');
  const nextBtn = document.getElementById('wlNextBtn');
  const holdRowsEl = document.getElementById('wlHoldRows');
  if (!heroEl || !wizEl) return;

  const STEP_META = {
    1: '基础配置',
    2: '记账配置',
    3: '目标与持仓',
    4: '配比确认',
  };
  const state = {
    scene: 'full',      // 'books_only' | 'full'
    navFirst: 'invest', // 'invest' | 'books'
    goalMode: 'none',   // 'none' | 'custom' | 'fire'
    currency: typeof curCode === 'function' ? curCode() : 'CNY',
    step: 1,
    statusLoaded: false,
    uploadToken: '',
    pendingPwFiles: [],
    submitting: false,
    skippedHoldings: false,
  };

  const getSteps = () => (state.scene === 'books_only' ? [1, 2] : [1, 2, 3, 4]);
  const fmtYen = v => (typeof fmtMoney0 === 'function' ? fmtMoney0(v, state.currency) : ('¥' + Math.round(Number(v) || 0).toLocaleString('zh-CN')));

  const wlCurSel = document.getElementById('wlCurrency');
  if (wlCurSel && typeof currencyOptionsHtml === 'function') {
    wlCurSel.innerHTML = currencyOptionsHtml(state.currency);
    wlCurSel.addEventListener('change', () => {
      state.currency = wlCurSel.value || 'CNY';
      document.documentElement.setAttribute('data-currency', state.currency);
      if (typeof applyCurrencyUnits === 'function') applyCurrencyUnits();
    });
  }

  /* ---- 主题选择（直接复用 common.js 的 THEME_KEY 与 setAppTheme） ---- */
  const themeBtns = [...document.querySelectorAll('#wlThemeSeg button[data-theme-opt]')];
  const syncThemeSeg = () => {
    const cur = typeof getAppThemeMode === 'function' ? getAppThemeMode() : 'system';
    themeBtns.forEach(b => b.classList.toggle('on', b.dataset.themeOpt === cur));
  };
  themeBtns.forEach(b => b.addEventListener('click', () => {
    if (typeof window.setAppTheme === 'function') window.setAppTheme(b.dataset.themeOpt, b);
    themeBtns.forEach(x => x.classList.toggle('on', x === b));
  }));
  syncThemeSeg();

  const wlLangWrap = document.getElementById('wlLangWrap');
  const wlLangMenu = document.getElementById('wlLangMenu');
  const wlLangBtn = document.getElementById('wlLangBtn');
  const wlLangLbl = document.getElementById('wlLangLbl');
  const wlLangOpts = wlLangMenu ? [...wlLangMenu.querySelectorAll('.wl-lang-opt[data-lang-opt]')] : [];
  const syncLangMenu = () => {
    const cur = (typeof getLang === 'function') ? getLang() : 'en';
    if (wlLangLbl) wlLangLbl.textContent = cur === 'zh-CN' ? '语言' : 'Language';
    if (wlLangBtn) wlLangBtn.setAttribute('aria-label', cur === 'zh-CN' ? '语言' : 'Language');
    wlLangOpts.forEach(opt => {
      const on = opt.dataset.langOpt === cur;
      opt.classList.toggle('on', on);
      opt.setAttribute('aria-checked', on ? 'true' : 'false');
    });
  };
  const setLangMenuOpen = open => {
    if (!wlLangMenu || !wlLangBtn) return;
    wlLangMenu.hidden = !open;
    wlLangBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  };
  if (wlLangBtn && wlLangMenu) {
    syncLangMenu();
    wlLangBtn.addEventListener('click', e => {
      if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
      setLangMenuOpen(wlLangMenu.hidden);
    });
    wlLangOpts.forEach(opt => opt.addEventListener('click', e => {
      if (e && typeof e.stopPropagation === 'function') e.stopPropagation();
      const next = opt.dataset.langOpt === 'zh-CN' ? 'zh-CN' : 'en';
      const cur = (typeof getLang === 'function') ? getLang() : 'en';
      if (next !== cur && typeof setLang === 'function') {
        setLang(next);
        syncLangMenu();
        const curSel = document.getElementById('wlCurrency');
        if (curSel && typeof currencyOptionsHtml === 'function') {
          const prev = curSel.value || state.currency || 'CNY';
          curSel.innerHTML = currencyOptionsHtml(prev);
          curSel.value = prev;
        }
        if (typeof applyCurrencyUnits === 'function') applyCurrencyUnits();
        if (!wizEl.hidden) renderStep();
      } else {
        syncLangMenu();
      }
      setLangMenuOpen(false);
    }));
    document.addEventListener('click', e => {
      if (wlLangMenu.hidden) return;
      if (wlLangWrap && typeof wlLangWrap.contains === 'function' && e && e.target && wlLangWrap.contains(e.target)) return;
      setLangMenuOpen(false);
    });
    if (typeof registerEscHandler === 'function') {
      registerEscHandler(() => {
        if (wlLangMenu.hidden) return false;
        setLangMenuOpen(false);
        return true;
      });
    }
  }

  /* ---- 画面 0 按钮 ---- */
  document.getElementById('wlStartBtn').addEventListener('click', () => {
    heroEl.hidden = true;
    wizEl.hidden = false;
    state.step = 1;
    renderStep();
  });
  document.getElementById('wlBackHomeBtn').addEventListener('click', () => {
    cancelPendingUpload();
    wizEl.hidden = true;
    heroEl.hidden = false;
  });

  // 跳过配置，直接进入（生成不含示例假持仓的空白初始档）
  const skipAllBtn = document.getElementById('wlSkipBtn');
  skipAllBtn.addEventListener('click', async () => {
    if (state.submitting) return;
    state.submitting = true;
    skipAllBtn.disabled = true;
    try {
      const res = await fetch('/api/welcome/complete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: 'skip', language: typeof getLang === 'function' ? getLang() : 'en' }),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error((out && out.err) || '初始化失败');
      location.href = out.redirect || '/invest';
    } catch (err) {
      toast('跳过失败：' + (err.message || err), 3200);
      state.submitting = false;
      skipAllBtn.disabled = false;
    }
  });

  // 从备份 ZIP 恢复
  const restoreBtn = document.getElementById('wlRestoreBtn');
  const restoreFile = document.getElementById('wlRestoreFile');
  restoreBtn.addEventListener('click', () => restoreFile.click());
  restoreFile.addEventListener('change', async () => {
    const file = restoreFile.files && restoreFile.files[0];
    if (!file) return;
    const ok = await uiConfirm(
      `确认从「${file.name}」恢复数据？\n\n恢复完成后将直接进入主界面。`,
      { title: '从备份恢复', okText: '确认恢复' }
    );
    if (!ok) {
      restoreFile.value = '';
      return;
    }
    restoreBtn.disabled = true;
    try {
      const buf = await file.arrayBuffer();
      const res = await fetch('/api/backup/restore', {
        method: 'POST',
        headers: { 'Content-Type': 'application/zip' },
        body: buf,
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error((out && out.err) || '恢复失败');
      toast(`已恢复 ${(out.restored || []).length} 个数据文件，正在进入…`, 1800);
      setTimeout(() => { location.href = '/'; }, 350);
    } catch (err) {
      toast('恢复备份失败：' + (err.message || err), 3500);
      restoreBtn.disabled = false;
      restoreFile.value = '';
    }
  });

  /* ---- Step 1：场景与首页 ---- */
  const sceneBtns = [...document.querySelectorAll('#wlSceneGrid button[data-scene]')];
  const fullOnlyS1 = document.getElementById('wlFullOnlyS1');
  const navBtns = [...document.querySelectorAll('#wlNavSeg button[data-nav-first]')];
  const syncSceneUI = () => {
    sceneBtns.forEach(b => b.classList.toggle('on', b.dataset.scene === state.scene));
    if (fullOnlyS1) fullOnlyS1.hidden = state.scene !== 'full';
    renderStepper();
    renderFooter();
  };
  sceneBtns.forEach(b => b.addEventListener('click', () => {
    state.scene = b.dataset.scene === 'books_only' ? 'books_only' : 'full';
    syncSceneUI();
  }));
  navBtns.forEach(b => b.addEventListener('click', () => {
    state.navFirst = b.dataset.navFirst === 'books' ? 'books' : 'invest';
    navBtns.forEach(x => x.classList.toggle('on', x === b));
  }));

  /* ---- Step 2：记账状态查询与拖拽/加密账单导入 ---- */
  const loadWelcomeStatus = async () => {
    if (state.statusLoaded) return;
    state.statusLoaded = true;
    try {
      const res = await fetch('/api/welcome/status');
      const out = await res.json();
      if (!res.ok || !out.ok) return;
      const alertEl = document.getElementById('wlCoreAlert');
      if (alertEl && !alertEl.value && out.default_core_alert != null) {
        alertEl.value = out.default_core_alert;
      }
      const statEl = document.getElementById('wlBooksStat');
      if (statEl && out.books_months > 0) {
        statEl.textContent = `检测到本地已导入 ${out.books_months} 个月账单，完成向导后将自动关联收支统计。`;
        statEl.hidden = false;
      }
    } catch (e) {}
  };

  const billDrop = document.getElementById('wlBillDrop');
  const billFile = document.getElementById('wlBillFile');
  const billPwBox = document.getElementById('wlBillPwBox');
  const billResEl = document.getElementById('wlBillResult');

  const fileToB64 = file => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const s = String(reader.result || '');
      const idx = s.indexOf(',');
      resolve(idx >= 0 ? s.slice(idx + 1) : s);
    };
    reader.onerror = () => reject(new Error(`读取文件失败：${file.name}`));
    reader.readAsDataURL(file);
  });

  const cancelPendingUpload = () => {
    if (state.uploadToken) {
      fetch('/api/books/import_upload', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ upload_token: state.uploadToken, cancel: true }),
      }).catch(() => {});
    }
    state.uploadToken = '';
    state.pendingPwFiles = [];
    if (billPwBox) {
      billPwBox.hidden = true;
      billPwBox.innerHTML = '';
    }
  };

  const renderImportReport = rep => {
    const added = rep.added || 0;
    const matched = rep.matched || 0;
    const dup = rep.dup != null ? rep.dup : (rep.skipped_dup || 0);
    const fileErrs = (rep.files || []).filter(f => f && f.error && !f.need_password);
    const extraErrs = Array.isArray(rep.errors) ? rep.errors : [];
    const errCount = fileErrs.length + extraErrs.length;
    const parts = [`新增 ${added} 笔`];
    if (matched) parts.push(`核对 ${matched} 笔`);
    if (dup) parts.push(`重复跳过 ${dup} 笔`);
    if (errCount) parts.push(`异常 ${errCount} 项`);
    let msg = '导入结果：' + parts.join(' · ');
    if (fileErrs.length) {
      msg += '（' + fileErrs.slice(0, 3).map(f => `${f.name || '文件'}：${f.error}`).join('；') + '）';
    }
    billResEl.textContent = msg;
    billResEl.hidden = false;
    if (added > 0) {
      const statEl = document.getElementById('wlBooksStat');
      if (statEl) {
        statEl.textContent = `已导入账单数据，完成向导后将自动同步至记账与投资收支。`;
        statEl.hidden = false;
      }
    }
  };

  const renderPasswordPrompt = (token, files) => {
    state.uploadToken = token;
    state.pendingPwFiles = files;
    billPwBox.innerHTML =
      '<div class="wl-pw-title">以下压缩包或 PDF 受密码保护，请输入解压密码后重试：</div>' +
      files.map((f, i) => {
        const hint = f.wrong_password ? (f.error || '密码错误，请重试') : (f.error || f.reason || '需解密');
        return `
        <div class="wl-pw-row">
          <span class="wl-pw-name" title="${esc(f.name || '')}">${esc(f.name || f.display_name || '加密文件')}</span>
          <input type="password" data-pw-idx="${i}" placeholder="输入密码（${esc(hint)}）" autocomplete="off">
        </div>
      `;
      }).join('') +
      '<div class="wl-pw-actions"><button type="button" id="wlPwCancelBtn">取消</button><button type="button" class="primary" id="wlPwRetryBtn">解密并导入</button></div>';
    billPwBox.hidden = false;
    billPwBox.querySelector('#wlPwCancelBtn').addEventListener('click', cancelPendingUpload);
    billPwBox.querySelector('#wlPwRetryBtn').addEventListener('click', async () => {
      const retryBtn = billPwBox.querySelector('#wlPwRetryBtn');
      if (retryBtn && retryBtn.disabled) return;
      if (retryBtn) retryBtn.disabled = true;
      const passwords = {};
      const paths = [];
      state.pendingPwFiles.forEach((f, i) => {
        const inp = billPwBox.querySelector(`input[data-pw-idx="${i}"]`);
        const pw = inp ? inp.value : '';
        if (f.path) paths.push(f.path);
        if (pw) {
          passwords[f.path] = pw;
          if (f.name) passwords[f.name] = pw;
        }
      });
      try {
        await submitImportPayload({ upload_token: state.uploadToken, paths, passwords });
      } finally {
        if (retryBtn) retryBtn.disabled = false;
      }
    });
  };

  const submitImportPayload = async payload => {
    billResEl.textContent = '正在解析导入…';
    billResEl.hidden = false;
    try {
      const res = await fetch('/api/books/import_upload', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error((out && out.err) || '导入失败');
      renderImportReport(out);
      if (out.need_password_files && out.need_password_files.length) {
        renderPasswordPrompt(out.upload_token || '', out.need_password_files);
      } else {
        state.uploadToken = '';
        state.pendingPwFiles = [];
        billPwBox.hidden = true;
        billPwBox.innerHTML = '';
      }
    } catch (err) {
      billResEl.textContent = '导入失败：' + (err.message || err);
      billResEl.hidden = false;
    }
  };

  const handleBillFiles = async fileList => {
    const files = [...(fileList || [])];
    if (!files.length) return;
    try {
      const encoded = [];
      for (const f of files) {
        encoded.push({ name: f.name, data_b64: await fileToB64(f) });
      }
      await submitImportPayload({ files: encoded });
    } catch (err) {
      toast(err.message || String(err), 3200);
    } finally {
      billFile.value = '';
    }
  };

  billDrop.addEventListener('click', () => billFile.click());
  billDrop.addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); billFile.click(); }
  });
  billFile.addEventListener('change', () => handleBillFiles(billFile.files));
  ['dragenter', 'dragover'].forEach(ev => billDrop.addEventListener(ev, e => {
    e.preventDefault();
    billDrop.classList.add('over');
  }));
  ['dragleave', 'drop'].forEach(ev => billDrop.addEventListener(ev, e => {
    e.preventDefault();
    billDrop.classList.remove('over');
  }));
  billDrop.addEventListener('drop', e => {
    if (e.dataTransfer && e.dataTransfer.files) handleBillFiles(e.dataTransfer.files);
  });

  /* ---- Step 3：目标模式与持仓明细 ---- */
  const goalBtns = [...document.querySelectorAll('#wlGoalGrid button[data-goal]')];
  const customGoalRow = document.getElementById('wlCustomGoalRow');
  const fireRow = document.getElementById('wlFireRow');
  const syncGoalUI = () => {
    goalBtns.forEach(b => b.classList.toggle('on', b.dataset.goal === state.goalMode));
    customGoalRow.hidden = state.goalMode !== 'custom';
    fireRow.hidden = state.goalMode !== 'fire';
  };
  goalBtns.forEach(b => b.addEventListener('click', () => {
    state.goalMode = b.dataset.goal || 'none';
    syncGoalUI();
  }));

  const refreshEmptyHoldHint = () => {
    const rows = holdRowsEl.querySelectorAll('.wl-hold-row');
    const empty = holdRowsEl.querySelector('.wl-hold-empty');
    if (!rows.length && !empty) {
      holdRowsEl.innerHTML = '<div class="wl-hold-empty">暂无持仓，点击右上角「+ 添加持仓」或直接跳过此步。</div>';
    } else if (rows.length && empty) {
      empty.remove();
    }
  };

  const addHoldRow = (preset = {}) => {
    const empty = holdRowsEl.querySelector('.wl-hold-empty');
    if (empty) empty.remove();
    const row = document.createElement('div');
    row.className = 'wl-hold-grid wl-hold-row';
    const cat = preset.category || 'equity';
    const rowCur = preset.currency || state.currency || 'CNY';
    const curOpts = typeof currencyShortOptionsHtml === 'function' ? currencyShortOptionsHtml(rowCur) : '<option value="CNY">CNY</option>';
    row.innerHTML = `
      <button type="button" class="wl-del-btn" aria-label="删除行" title="删除">×</button>
      <input type="text" class="h-code" maxlength="16" placeholder="000311 / VOO" value="${esc(preset.fund_code || '')}">
      <input type="text" class="h-name" maxlength="60" placeholder="基金/资产名称" value="${esc(preset.name || '')}">
      <select class="h-cat" aria-label="资产类别">
        <option value="equity"${cat === 'equity' ? ' selected' : ''}>权益</option>
        <option value="bond"${cat === 'bond' ? ' selected' : ''}>债券</option>
        <option value="gold"${cat === 'gold' ? ' selected' : ''}>黄金</option>
        <option value="cash"${cat === 'cash' ? ' selected' : ''}>现金</option>
        <option value="other"${cat === 'other' ? ' selected' : ''}>其他</option>
      </select>
      <select class="h-cur" aria-label="资产币种">${curOpts}</select>
      <input type="number" class="h-val r" min="0" step="0.01" placeholder="0" value="${preset.value != null ? esc(preset.value) : ''}">
      <input type="number" class="h-cost r" min="0" step="0.01" placeholder="同当前" value="${preset.cost != null ? esc(preset.cost) : ''}">
      <input type="number" class="h-dca r" min="0" step="10" placeholder="0" value="${preset.monthly_dca != null ? esc(preset.monthly_dca) : ''}">
      <input type="number" class="h-fee r" min="0" max="9.99" step="0.01" placeholder="0.10" value="${(preset.fee_rate == null || preset.fee_rate === '' || isNaN(Number(preset.fee_rate))) ? '' : esc(String(+(Number(preset.fee_rate) * 100).toFixed(4)))}">
    `;
    row.querySelector('.wl-del-btn').addEventListener('click', () => {
      row.remove();
      refreshEmptyHoldHint();
    });
    const codeInp = row.querySelector('.h-code');
    const nameInp = row.querySelector('.h-name');
    const catSel = row.querySelector('.h-cat');
    const curSel = row.querySelector('.h-cur');
    const feeInp = row.querySelector('.h-fee');
    const basePh = nameInp.placeholder;
    let lookupTimer = 0;
    let reqSeq = 0;
    let curManual = false;
    if (curSel) curSel.addEventListener('change', () => { curManual = true; });
    const normCode = v => (typeof normalizeAssetCode === 'function' ? normalizeAssetCode(v) : String(v || '').trim().toUpperCase());
    const validCode = v => (typeof isValidAssetCode === 'function' ? isValidAssetCode(v) : /^\d{6}$/.test(v));
    let lastCode = normCode(preset.fund_code || '');
    let autoName = lastCode ? String(preset.name || '').trim() : '';
    let autoFee = feeInp ? feeInp.value.trim() : '';
    const lookupFund = () => {
      const code = normCode(codeInp.value);
      if (!validCode(code) || code === lastCode) return;
      lastCode = code;
      const seq = ++reqSeq;
      if (!nameInp.value.trim()) nameInp.placeholder = typeof tr === 'function' ? tr('查询中…') : '查询中…';
      fetch('/api/fund_info?code=' + encodeURIComponent(code))
        .then(r => r.json())
        .then(out => {
          if (seq !== reqSeq) return;
          nameInp.placeholder = basePh;
          if (!out || !out.ok || !out.info) return;
          if ((!nameInp.value.trim() || nameInp.value.trim() === autoName) && out.info.name) {
            nameInp.value = out.info.name;
            autoName = out.info.name;
          }
          if (out.info.category && ['equity', 'bond', 'gold', 'cash', 'other'].includes(out.info.category)) {
            catSel.value = out.info.category;
          }
          if (curSel && !curManual && out.info.currency) {
            curSel.value = out.info.currency;
          }
          if (feeInp && out.info.fee_rate_pct != null) {
            const curF = feeInp.value.trim();
            if (!curF || curF === autoFee) {
              feeInp.value = String(out.info.fee_rate_pct);
              autoFee = String(out.info.fee_rate_pct);
            }
          }
        })
        .catch(() => {
          if (seq === reqSeq) nameInp.placeholder = basePh;
        });
    };
    codeInp.addEventListener('input', () => {
      clearTimeout(lookupTimer);
      const code = normCode(codeInp.value);
      if (code !== lastCode) {
        reqSeq++;
        nameInp.placeholder = basePh;
        if (autoName && nameInp.value.trim() === autoName) {
          nameInp.value = '';
          autoName = '';
        }
        if (feeInp && autoFee && feeInp.value.trim() === autoFee) {
          feeInp.value = '';
          autoFee = '';
        }
        lastCode = '';
      }
      if (validCode(code)) {
        lookupTimer = setTimeout(lookupFund, /^\d{6}$/.test(code) ? 250 : 500);
      }
    });
    codeInp.addEventListener('blur', lookupFund);
    holdRowsEl.appendChild(row);
  };
  document.getElementById('wlAddHoldBtn').addEventListener('click', () => addHoldRow());
  refreshEmptyHoldHint();

  const readHoldings = (validate = true) => {
    const out = [];
    const seenNames = new Set();
    const seenCodes = new Set();
    const rows = [...holdRowsEl.querySelectorAll('.wl-hold-row')];
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      const code = typeof normalizeAssetCode === 'function' ? normalizeAssetCode(r.querySelector('.h-code').value) : (r.querySelector('.h-code').value || '').trim().toUpperCase();
      const name = (r.querySelector('.h-name').value || '').trim();
      const cat = r.querySelector('.h-cat').value || 'equity';
      const valRaw = r.querySelector('.h-val').value;
      const costRaw = r.querySelector('.h-cost').value;
      const dcaRaw = r.querySelector('.h-dca').value;
      const feeRaw = (r.querySelector('.h-fee') || {}).value;
      if (!code && !name && !valRaw && !costRaw && !dcaRaw && !feeRaw) continue;
      if (validate) {
        if (!name) throw new Error(`第 ${i + 1} 行持仓名称不能为空`);
        if (seenNames.has(name)) throw new Error(`持仓名称重复：${name}`);
        seenNames.add(name);
        if (code) {
          const valid = typeof isValidAssetCode === 'function' ? isValidAssetCode(code) : /^\d{6}$/.test(code);
          if (!valid) throw new Error(`代码格式无效：${code}（需 6 位基金代码或股票/ETF 代码）`);
          if (seenCodes.has(code)) throw new Error(`代码重复：${code}`);
          seenCodes.add(code);
        }
      }
      const val = valRaw === '' ? 0 : Number(valRaw);
      const cost = costRaw === '' ? null : Number(costRaw);
      const dca = dcaRaw === '' ? 0 : Number(dcaRaw);
      const feePct = (feeRaw === undefined || String(feeRaw).trim() === '') ? null : Number(feeRaw);
      if (validate && (val < 0 || (cost !== null && cost < 0) || dca < 0)) {
        throw new Error(`${name} 的金额、成本或定投不能为负数`);
      }
      if (validate && feePct !== null && (!Number.isFinite(feePct) || feePct < 0 || feePct >= 10)) {
        throw new Error(`${name} 的申购费率须在 0%–10% 之间`);
      }
      const curSel = r.querySelector('.h-cur');
      const item = {
        fund_code: code,
        name,
        category: cat,
        currency: (curSel && curSel.value) || state.currency || 'CNY',
        value: Number.isFinite(val) ? val : 0,
        cost: cost !== null && Number.isFinite(cost) ? cost : '',
        monthly_dca: Number.isFinite(dca) ? dca : 0,
      };
      if (feePct !== null && Number.isFinite(feePct)) item.fee_rate = +(feePct / 100).toFixed(6);
      out.push(item);
    }
    return out;
  };

  /* ---- Step 4：配比与汇总 ---- */
  const allocIds = ['wlAllocEq', 'wlAllocBond', 'wlAllocGold', 'wlAllocCash', 'wlAllocOther'];
  const allocSumEl = document.getElementById('wlAllocSum');
  const getAlloc = () => ({
    equity: Number(document.getElementById('wlAllocEq').value || 0),
    bond: Number(document.getElementById('wlAllocBond').value || 0),
    gold: Number(document.getElementById('wlAllocGold').value || 0),
    cash: Number(document.getElementById('wlAllocCash').value || 0),
    other: Number(document.getElementById('wlAllocOther').value || 0),
  });
  const syncAllocSum = () => {
    const al = getAlloc();
    const sum = al.equity + al.bond + al.gold + al.cash + al.other;
    const ok = sum >= 99.5 && sum <= 100.5;
    allocSumEl.textContent = `合计 ${sum.toFixed(sum % 1 === 0 ? 0 : 1)}%${ok ? '' : '（须为 100%）'}`;
    allocSumEl.className = ok ? 'ok' : 'bad';
    return ok;
  };
  allocIds.forEach(id => document.getElementById(id).addEventListener('input', syncAllocSum));
  document.getElementById('wlAllocDefaultBtn').addEventListener('click', () => {
    document.getElementById('wlAllocEq').value = 60;
    document.getElementById('wlAllocBond').value = 20;
    document.getElementById('wlAllocGold').value = 10;
    document.getElementById('wlAllocCash').value = 10;
    document.getElementById('wlAllocOther').value = 0;
    syncAllocSum();
  });

  const renderSummary = () => {
    const cash = Number(document.getElementById('wlCash').value || 0) || 0;
    const debt = Number(document.getElementById('wlDebt').value || 0) || 0;
    const holds = readHoldings(false);
    const dcaByCur = new Map();
    holds.forEach(a => {
      const amt = Number(a.monthly_dca) || 0;
      if (amt <= 0) return;
      const cur = String(a.currency || state.currency || 'CNY').toUpperCase();
      dcaByCur.set(cur, (dcaByCur.get(cur) || 0) + amt);
    });
    let dcaTxt;
    if (dcaByCur.size === 0) {
      dcaTxt = fmtYen(0);
    } else if (dcaByCur.size === 1) {
      const [[cur, amt]] = [...dcaByCur.entries()];
      const loc = (typeof isEn === 'function' && isEn()) ? 'en-US' : 'zh-CN';
      dcaTxt = cur === (state.currency || 'CNY').toUpperCase()
        ? fmtYen(amt)
        : `${cur} ${Math.round(amt).toLocaleString(loc)}`;
    } else {
      const loc = (typeof isEn === 'function' && isEn()) ? 'en-US' : 'zh-CN';
      dcaTxt = [...dcaByCur.entries()].map(([cur, amt]) => `${cur} ${Math.round(amt).toLocaleString(loc)}`).join(' + ');
    }
    const gTxt = state.goalMode === 'fire'
      ? 'FIRE 自由'
      : (state.goalMode === 'custom' ? (document.getElementById('wlGoalName').value.trim() || '自定义目标') : '关闭（极简）');
    const homeTxt = state.navFirst === 'books' ? '记账优先' : '投资优先';
    document.getElementById('wlSummary').innerHTML = [
      ['初始现金 / 应急金', fmtYen(cash)],
      ['当前负债', fmtYen(debt)],
      ['持仓数量', `${holds.length} 项`],
      ['月定投合计', dcaTxt],
      ['目标模式', gTxt],
      ['默认首页', homeTxt],
    ].map(([k, v]) => `<div class="wl-sum-item"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join('');
  };

  /* ---- 步骤切换与提交 ---- */
  const renderStepper = () => {
    const steps = getSteps();
    stepperEl.innerHTML = steps.map((s, idx) => {
      const cls = s === state.step ? 'on' : (s < state.step ? 'done' : '');
      return `<span class="wl-st-item ${cls}"><i class="wl-st-num">${idx + 1}</i>${esc(STEP_META[s] || '')}</span>`;
    }).join('');
  };

  const renderFooter = () => {
    const steps = getSteps();
    const pos = steps.indexOf(state.step);
    const isLast = pos === steps.length - 1;
    prevBtn.style.visibility = pos > 0 ? 'visible' : 'hidden';
    if (state.step === 1) {
      skipStepBtn.hidden = true;
      nextBtn.textContent = '下一步';
    } else if (isLast) {
      skipStepBtn.hidden = false;
      skipStepBtn.textContent = '跳过并进入';
      nextBtn.textContent = '完成并进入 Prisvest';
    } else {
      skipStepBtn.hidden = false;
      skipStepBtn.textContent = '跳过此步';
      nextBtn.textContent = '下一步';
    }
  };

  const renderStep = () => {
    [1, 2, 3, 4].forEach(s => {
      const el = document.getElementById('wlStep' + s);
      if (el) el.hidden = s !== state.step;
    });
    if (state.step === 2) loadWelcomeStatus();
    if (state.step === 4) {
      syncAllocSum();
      renderSummary();
    }
    renderStepper();
    renderFooter();
  };

  const submitWizard = async (opts = {}) => {
    if (state.submitting) return;
    const isBooksOnly = state.scene === 'books_only';
    const payload = { mode: isBooksOnly ? 'books_only' : 'full', currency: state.currency || 'CNY', language: typeof getLang === 'function' ? getLang() : 'en' };
    if (!opts.skipBooksFields) {
      const caVal = document.getElementById('wlCoreAlert').value;
      if (caVal !== '') payload.core_spend_alert_monthly = Number(caVal);
      const sw = (document.getElementById('wlSelfWallet').value || '').trim();
      if (sw) payload.self_wallet_keywords = sw;
    }
    if (!isBooksOnly) {
      payload.nav_first = state.navFirst;
      payload.cash = Number(document.getElementById('wlCash').value || 0) || 0;
      payload.debt = Number(document.getElementById('wlDebt').value || 0) || 0;
      payload.goal_mode = state.goalMode;
      if (state.goalMode === 'custom') {
        payload.custom_goal_name = (document.getElementById('wlGoalName').value || '').trim() || '储蓄目标';
        payload.custom_goal_amount = Number(document.getElementById('wlGoalAmt').value || 0) || 0;
      } else if (state.goalMode === 'fire') {
        payload.start_age = Number(document.getElementById('wlStartAge').value || 25);
        payload.annual_income = Number(document.getElementById('wlAnnualInc').value || 120000);
        payload.base_spend = Math.max(1, Number(document.getElementById('wlBaseSpend').value || 60000));
      }
      try {
        payload.assets = state.skippedHoldings ? [] : readHoldings(true);
      } catch (err) {
        state.step = 3;
        renderStep();
        toast(err.message || String(err), 3200);
        return;
      }
      if (opts.skipAlloc) {
        payload.allocation = { equity: 60, bond: 20, gold: 10, cash: 10, other: 0 };
        payload.dca_day = 1;
      } else {
        if (!syncAllocSum()) {
          toast('各类别目标配比之和必须为 100%');
          return;
        }
        payload.allocation = getAlloc();
        payload.dca_day = Number(document.getElementById('wlDcaDay').value || 1);
      }
    }

    state.submitting = true;
    nextBtn.disabled = true;
    skipStepBtn.disabled = true;
    const oldNext = nextBtn.textContent;
    nextBtn.textContent = '正在初始化…';
    try {
      const res = await fetch('/api/welcome/complete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error((out && out.err) || '初始化失败');
      location.href = out.redirect || (isBooksOnly ? '/books' : '/invest');
    } catch (err) {
      toast('保存失败：' + (err.message || err), 3500);
      state.submitting = false;
      nextBtn.disabled = false;
      skipStepBtn.disabled = false;
      nextBtn.textContent = oldNext;
    }
  };

  prevBtn.addEventListener('click', () => {
    const steps = getSteps();
    const pos = steps.indexOf(state.step);
    if (pos > 0) {
      if (state.step === 2) cancelPendingUpload();
      state.step = steps[pos - 1];
      renderStep();
    }
  });

  skipStepBtn.addEventListener('click', () => {
    if (state.step === 2) cancelPendingUpload();
    if (state.step === 3) state.skippedHoldings = true;
    const steps = getSteps();
    const pos = steps.indexOf(state.step);
    const isLast = pos === steps.length - 1;
    if (isLast) {
      if (state.scene === 'books_only') submitWizard({ skipBooksFields: true });
      else submitWizard({ skipAlloc: true });
      return;
    }
    state.step = steps[pos + 1];
    renderStep();
  });

  nextBtn.addEventListener('click', () => {
    if (state.step === 2) cancelPendingUpload();
    if (state.step === 3) {
      state.skippedHoldings = false;
      try {
        readHoldings(true);
      } catch (err) {
        toast(err.message || String(err), 3200);
        return;
      }
    }
    const steps = getSteps();
    const pos = steps.indexOf(state.step);
    if (pos < steps.length - 1) {
      state.step = steps[pos + 1];
      renderStep();
    } else {
      submitWizard();
    }
  });

  syncSceneUI();
  syncGoalUI();
})();
