/* ---------- 导入账单（本地导入 + 邮箱同步） ---------- */
(function initMailSync() {
  const btn = $('#importBtn');
  const badge = $('#mailBadge');
  const tabBadge = $('#mailTabBadge');
  const modal = $('#mailModal');
  if (!btn || !modal) return;

  const tabLocal = $('#mailTabLocal');
  const paneLocal = $('#mailPaneLocal');
  const tabPending = $('#mailTabPending');
  const tabSettings = $('#mailTabSettings');
  const panePending = $('#mailPanePending');
  const paneSettings = $('#mailPaneSettings');
  const listEl = $('#mailPendingList');
  const syncMetaEl = $('#mailSyncMeta');
  const syncBannerEl = $('#mailSyncBanner');
  const editBannerEl = $('#mailEditBanner');
  const savedPwBoxEl = $('#mailSavedPwBox');
  const pullBtn = $('#mailPullBtn');
  const dismissedBox = $('#mailDismissedBox');
  const dismissedSummary = $('#mailDismissedSummary');
  const dismissedListEl = $('#mailDismissedList');
  const statusEl = $('#mailCfgStatus');
  const accSummaryEl = $('#mailAccSummary');
  const clearBtn = $('#mailClearBtn');
  const saveBtn = $('#mailSaveBtn');

  let cfgCache = null;
  let pendCache = null;
  let selectedAccId = '';
  let editingAccId = '';
  let accErrors = {};
  const pwdDrafts = new Map();
  const EYE_OPEN_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="square" stroke-linejoin="miter"><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  const EYE_OFF_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="square" stroke-linejoin="miter"><path d="M3 3l18 18"/><path d="M10.6 10.6A2 2 0 0 0 13.4 13.4"/><path d="M9.9 5.1A10.9 10.9 0 0 1 12 5c6 0 10 7 10 7a18.5 18.5 0 0 1-3.2 4.2M6.2 6.2A18.5 18.5 0 0 0 2 12s4 7 10 7a10.4 10.4 0 0 0 5.3-1.5"/></svg>';

  function capturePwdDrafts() {
    if (!listEl) return;
    listEl.querySelectorAll('.mail-item[data-id]').forEach(card => {
      const id = card.dataset.id;
      const inp = card.querySelector('.mi-pwd');
      if (!id || !inp) return;
      const rem = card.querySelector('.mi-remember');
      const value = inp.value || '';
      const shown = inp.type === 'text';
      const remember = !!(rem && rem.checked);
      if (value || shown || remember) pwdDrafts.set(id, { value, shown, remember });
      else pwdDrafts.delete(id);
    });
  }

  function getAccounts(cfg) {
    return (cfg && Array.isArray(cfg.accounts)) ? cfg.accounts : [];
  }

  function getSelectedAccount() {
    const list = getAccounts(cfgCache);
    if (!list.length) { selectedAccId = ''; return null; }
    const found = list.find(a => a.id === selectedAccId) || list[0];
    selectedAccId = found.id;
    return found;
  }

  function belongsToAccount(item, acc, isFirst) {
    if (!acc) return true;
    const itemId = item.account_id || '';
    const itemEmail = (item.account_email || '').trim().toLowerCase();
    const accEmail = (acc.email || '').trim().toLowerCase();
    if (itemId && itemId === acc.id) return true;
    if (itemEmail && accEmail && itemEmail === accEmail) return true;
    if (!itemId && !itemEmail && isFirst) return true;
    return false;
  }

  function setSyncBanner(text, kind) {
    if (!syncBannerEl) return;
    if (!text) {
      syncBannerEl.hidden = true;
      syncBannerEl.textContent = '';
      syncBannerEl.className = 'mail-sync-banner';
      return;
    }
    syncBannerEl.hidden = false;
    syncBannerEl.textContent = text;
    syncBannerEl.className = 'mail-sync-banner' + (kind ? ' ' + kind : '');
  }

  function setBadge(n) {
    const cnt = Number(n) || 0;
    const txt = cnt > 99 ? '99+' : String(cnt);
    badge.textContent = txt;
    badge.hidden = cnt <= 0;
    if (tabBadge) {
      tabBadge.textContent = txt;
      tabBadge.hidden = cnt <= 0;
    }
  }

  function renderSavedPasswords(list) {
    if (!savedPwBoxEl) return;
    const rows = Array.isArray(list) ? list : [];
    if (!rows.length) {
      savedPwBoxEl.hidden = true;
      savedPwBoxEl.innerHTML = '';
      return;
    }
    savedPwBoxEl.hidden = false;
    savedPwBoxEl.innerHTML =
      `<div class="mail-saved-pw-head">已记住的固定账单密码（本机 DPAPI 加密，拉取对应发件人加密账单时自动解密）</div>` +
      rows.map(r => `<div class="mail-saved-pw-row"><span><b>${esc(r.label || r.sender)}</b> <span style="color:var(--ink2);font-family:var(--font-mono);font-size:11.5px">${esc(r.sender)}</span></span><button type="button" class="mail-pw-del" data-forget-sender="${esc(r.sender)}">删除</button></div>`).join('');
  }

  function renderAccounts(accounts) {
    const list = Array.isArray(accounts) ? accounts : [];
    const sel = getSelectedAccount();
    const allPending = (pendCache && Array.isArray(pendCache.items)) ? pendCache.items : [];
    const titleText = list.length > 1 ? `已同步邮箱（${list.length}）· 点击切换要查看和操作的邮箱` : `已同步邮箱（${list.length}）`;
    const html = list.length
      ? `<div class="mail-acc-title">${titleText}</div><div class="mail-acc-list">${list.map((a, idx) => {
          const isOn = sel && a.id === sel.id;
          const errMsg = accErrors[a.id] || accErrors[(a.email || '').toLowerCase()] || '';
          const cnt = allPending.filter(it => belongsToAccount(it, a, idx === 0)).length;
          const cntHtml = cnt > 0 ? `<span class="mac-cnt" title="该邮箱待处理账单数">${cnt}</span>` : '';
          const noSecHtml = !a.has_secret ? `<span class="mac-prov" style="border-color:var(--warn);color:var(--warn)">待补授权码</span>` : '';
          const pullCls = isOn ? 'mail-acc-pull primary' : 'mail-acc-pull';
          const rowCls = `mail-acc-row${isOn ? ' on' : ''}${errMsg ? ' err' : ''}`;
          return `<div class="${rowCls}" data-sel-acc="${esc(a.id)}"${errMsg ? ` title="${esc(errMsg)}"` : ''}><div class="mac-info"><span class="mac-prov">${esc(a.provider_name || a.provider || '')}</span><span class="mac-email">${esc(a.email || '')}</span>${noSecHtml}${cntHtml}</div><div class="mac-ops"><button type="button" class="${pullCls}" data-pull-acc="${esc(a.id)}" data-pull-email="${esc(a.email || '')}">拉取账单</button><button type="button" class="mail-acc-edit" data-edit-acc="${esc(a.id)}">编辑</button><button type="button" class="mail-acc-del" data-del-acc="${esc(a.id)}" data-del-email="${esc(a.email || '')}">移除</button></div></div>`;
        }).join('')}</div>`
      : '';
    if (accSummaryEl) {
      accSummaryEl.innerHTML = html;
      accSummaryEl.hidden = !list.length;
    }
    if (pullBtn) {
      pullBtn.hidden = list.length <= 1;
      pullBtn.textContent = '全部拉取';
    }
    if (clearBtn) clearBtn.hidden = !list.length;
  }

  function switchTab(name) {
    const isL = name === 'local';
    const isP = name === 'pending';
    const isS = name === 'settings';
    tabLocal.classList.toggle('on', isL);
    tabPending.classList.toggle('on', isP);
    tabSettings.classList.toggle('on', isS);
    paneLocal.hidden = !isL;
    panePending.hidden = !isP;
    paneSettings.hidden = !isS;
  }

  const EMAIL_SUFFIX = { qq: '@qq.com', '163': '@163.com', '126': '@126.com', gmail: '@gmail.com', outlook: '@outlook.com', icloud: '@icloud.com', custom: '' };

  function getProviderSuffix(providerId) {
    const presets = (cfgCache && cfgCache.presets) || [];
    const p = presets.find(x => x.id === providerId);
    return (p && p.email_suffix !== undefined) ? p.email_suffix : (EMAIL_SUFFIX[providerId] || '');
  }

  function syncEmailSuffixUI(providerId) {
    const suf = getProviderSuffix(providerId);
    const inp = $('#mailEmail');
    const sufEl = $('#mailEmailSuffix');
    const wrap = $('#mailEmailWrap');
    const val = (inp.value || '').trim();
    const showSuf = !!suf && !val.includes('@');
    sufEl.textContent = suf;
    sufEl.hidden = !showSuf;
    wrap.classList.toggle('has-suf', showSuf);
    inp.placeholder = providerId === 'qq'
      ? '输入 QQ 号或邮箱前缀'
      : (suf ? '输入邮箱前缀（无需填后缀）' : '例如 bills@example.com');
  }

  function renderGuide(providerId) {
    const presets = (cfgCache && cfgCache.presets) || [];
    const p = presets.find(x => x.id === providerId);
    const box = $('#mailGuide');
    $('#mailCustomRow').hidden = providerId !== 'custom';
    const suf = getProviderSuffix(providerId);
    const inp = $('#mailEmail');
    const val = (inp.value || '').trim();
    if (suf && val.toLowerCase().endsWith(suf.toLowerCase())) {
      inp.value = val.slice(0, -suf.length);
    }
    syncEmailSuffixUI(providerId);
    if (!p || !p.guide) { box.innerHTML = ''; return; }
    box.innerHTML = `<b>${esc(p.name)} 3 步获取授权码：</b><ol>${p.guide.map(s => `<li>${esc(s)}</li>`).join('')}</ol>`;
  }

  function cancelEditAccount() {
    editingAccId = '';
    if (editBannerEl) {
      editBannerEl.hidden = true;
      editBannerEl.innerHTML = '';
    }
    if (saveBtn) saveBtn.textContent = '保存并启用';
    $('#mailSecret').placeholder = '粘贴 16 位授权码';
  }

  function startEditAccount(acc) {
    if (!acc) return;
    editingAccId = acc.id || '';
    const prov = acc.provider || 'qq';
    $('#mailProvider').value = prov;
    $('#mailEmail').value = acc.email || '';
    $('#mailDays').value = acc.lookback_days || 35;
    $('#mailHost').value = acc.imap_host || '';
    $('#mailPort').value = acc.imap_port || 993;
    $('#mailStartupChk').checked = !!acc.check_on_startup;
    $('#mailSecret').value = '';
    $('#mailSecret').placeholder = '留空保持原授权码不变，如需更换请填写新授权码';
    renderGuide(prov);
    statusEl.textContent = '';
    if (saveBtn) saveBtn.textContent = '保存修改';
    if (editBannerEl) {
      editBannerEl.hidden = false;
      editBannerEl.innerHTML = `<span>正在编辑邮箱：<b>${esc(acc.email || '')}</b></span><button type="button" id="mailCancelEditBtn">取消编辑</button>`;
      const cancelBtn = $('#mailCancelEditBtn');
      if (cancelBtn) cancelBtn.addEventListener('click', () => {
        cancelEditAccount();
        if (cfgCache) fillConfigForm(cfgCache, true);
      });
    }
    switchTab('settings');
  }

  function fillConfigForm(cfg, resetForm) {
    cfgCache = cfg;
    const accounts = getAccounts(cfg);
    renderAccounts(accounts);
    renderSavedPasswords(cfg.saved_passwords);
    if (resetForm) {
      cancelEditAccount();
      const prov = $('#mailProvider').value || 'qq';
      $('#mailEmail').value = '';
      $('#mailSecret').value = '';
      $('#mailSecret').placeholder = '粘贴 16 位授权码';
      renderGuide(prov);
      return;
    }
    if (editingAccId) return;
    const prov = (accounts.length ? 'qq' : (cfg.provider || 'qq'));
    $('#mailProvider').value = prov;
    $('#mailEmail').value = '';
    $('#mailDays').value = cfg.lookback_days || 35;
    $('#mailHost').value = '';
    $('#mailPort').value = 993;
    $('#mailStartupChk').checked = !!cfg.check_on_startup;
    $('#mailSecret').value = '';
    $('#mailSecret').placeholder = '粘贴 16 位授权码';
    renderGuide(prov);
  }

  function collectConfigForm() {
    const prov = $('#mailProvider').value;
    const suf = getProviderSuffix(prov);
    let em = $('#mailEmail').value.trim();
    if (em && !em.includes('@') && suf) em += suf;
    const out = {
      enabled: true,
      provider: prov,
      email: em,
      lookback_days: parseInt($('#mailDays').value, 10) || 35,
      check_on_startup: $('#mailStartupChk').checked,
    };
    if (editingAccId) out.id = editingAccId;
    const sec = $('#mailSecret').value.trim();
    if (sec) out.auth_code = sec;
    if (out.provider === 'custom') {
      out.imap_host = $('#mailHost').value.trim();
      out.imap_port = parseInt($('#mailPort').value, 10) || 993;
    }
    return out;
  }

  function isRandomPwdItem(it) {
    const hint = String((it && it.platform_hint) || '');
    if (hint === '微信支付' || hint === '支付宝') return true;
    const sender = String((it && it.sender) || '').toLowerCase();
    return /wechatpay|tenpay|alipay/.test(sender);
  }

  function renderPending(data) {
    capturePwdDrafts();
    pendCache = data || pendCache || { items: [], dismissed: [] };
    const allItems = ((pendCache && pendCache.items) || []).slice().sort((a, b) =>
      String(b.mail_date || '').localeCompare(String(a.mail_date || ''))
      || String(b.created_at || '').localeCompare(String(a.created_at || ''))
    );
    const liveIds = new Set(allItems.map(x => x.id));
    for (const k of Array.from(pwdDrafts.keys())) {
      if (!liveIds.has(k)) pwdDrafts.delete(k);
    }
    const allDismissed = (pendCache && Array.isArray(pendCache.dismissed)) ? pendCache.dismissed : [];
    setBadge(allItems.length);

    const accounts = getAccounts(cfgCache);
    const sel = getSelectedAccount();
    const isFirst = !sel || (accounts.length > 0 && accounts[0].id === sel.id);
    renderAccounts(accounts);

    const items = sel ? allItems.filter(it => belongsToAccount(it, sel, isFirst)) : allItems;
    const dismissed = sel ? allDismissed.filter(it => belongsToAccount(it, sel, isFirst)) : allDismissed;
    const legacyDismissed = isFirst ? (Number(pendCache && pendCache.legacy_dismissed_count) || 0) : 0;

    const accSyncMap = (pendCache && pendCache.account_sync_at) || {};
    const selSyncAt = (sel && accSyncMap[sel.id]) || (isFirst && pendCache && pendCache.last_sync_at) || '';
    const selPrefix = (sel && accounts.length > 1) ? `${sel.email} · ` : '';
    syncMetaEl.textContent = selSyncAt
      ? `${selPrefix}上次同步：${selSyncAt.replace('T', ' ')}`
      : `${selPrefix}尚未同步`;

    if (dismissedBox && dismissedSummary && dismissedListEl) {
      if (dismissed.length) {
        dismissedBox.hidden = false;
        dismissedSummary.textContent = `已忽略（${dismissed.length}）· 展开可单条恢复`;
        dismissedListEl.innerHTML = dismissed.map(it => {
          const title = it.filename || it.subject || '账单邮件';
          const sub = it.platform_hint ? esc(it.platform_hint) : '';
          const dBadge = it.mail_date ? `<span class="mi-date">${esc(it.mail_date)}</span>` : '';
          return `<div class="mail-dis-row"><div class="mail-dis-info"><span class="mail-dis-title" title="${esc(it.subject || title)}">${esc(title)}</span><span class="mail-dis-sub">${dBadge}${sub ? `<span>${sub}</span>` : ''}</span></div><button type="button" class="mi-restore" data-restore-id="${esc(it.id)}">恢复</button></div>`;
        }).join('');
      } else {
        dismissedBox.hidden = true;
        dismissedListEl.innerHTML = '';
      }
    }
    if (!items.length) {
      const legacyTip = legacyDismissed > 0
        ? `（检测到 ${legacyDismissed} 封旧版已忽略记录，<a href="#" id="mailLegacyRecoverLink" style="color:var(--ink);text-decoration:underline">点此找回</a>）`
        : '';
      listEl.innerHTML = `<p style="color:var(--ink2);font-size:12.5px">该邮箱暂无待处理账单，点击上方「拉取账单」检查新邮件。${legacyTip}</p>`;
      const legLink = $('#mailLegacyRecoverLink');
      if (legLink) legLink.addEventListener('click', e => { e.preventDefault(); runMailSync(sel ? sel.id : '', sel ? sel.email : '', null, true); });
      return;
    }
    listEl.innerHTML = items.map(it => {
      const tagHtml = it.platform_hint ? `<span class="mi-tag">${esc(it.platform_hint)}</span>` : '';
      const dateBadge = it.mail_date ? `<span class="mi-date">${esc(it.mail_date)}</span>` : '';
      if (it.status === 'need_password') {
        const remHtml = isRandomPwdItem(it)
          ? `<div class="mi-rem" style="cursor:default">提示：${esc(it.platform_hint || '该平台')}账单每次导出密码均随机生成，不支持记住密码</div>`
          : `<label class="mi-rem"><input type="checkbox" class="mi-remember"> 记住此发件人密码（适合银行固定密码，本机加密保存）</label>`;
        return `<div class="mail-item" data-id="${esc(it.id)}">
          <div class="mi-top"><span>${esc(it.filename || it.subject)}</span><span class="mi-right">${tagHtml}${dateBadge}</span></div>
          <div class="mi-meta">${esc(it.subject || '')}（${esc(it.reason || '已加密')}）</div>
          <div class="mi-act">
            <div class="mi-pwd-wrap">
              <input type="password" class="mi-pwd" placeholder="输入解压 / 打开密码" autocomplete="off">
              <button type="button" class="mi-pwd-toggle" aria-label="显示密码" title="显示密码">${EYE_OPEN_SVG}</button>
            </div>
            <button type="button" class="primary mi-unlock">解密入库</button>
            <button type="button" class="mi-dismiss">忽略</button>
          </div>
          ${remHtml}
        </div>`;
      }
      return `<div class="mail-item" data-id="${esc(it.id)}">
        <div class="mi-top"><span>${esc(it.subject || '账单邮件')}</span><span class="mi-right">${tagHtml}${dateBadge}</span></div>
        <div class="mi-meta">${esc(it.reason || '此邮件不含直接附件，请手动下载后导入')}</div>
        <div class="mi-act"><button type="button" class="mi-dismiss">知道了</button></div>
      </div>`;
    }).join('');
    listEl.querySelectorAll('.mail-item[data-id]').forEach(card => {
      const d = pwdDrafts.get(card.dataset.id);
      if (!d) return;
      const inp = card.querySelector('.mi-pwd');
      const tog = card.querySelector('.mi-pwd-toggle');
      const rem = card.querySelector('.mi-remember');
      if (inp) {
        inp.value = d.value || '';
        inp.type = d.shown ? 'text' : 'password';
      }
      if (tog) {
        tog.innerHTML = d.shown ? EYE_OFF_SVG : EYE_OPEN_SVG;
        tog.title = d.shown ? '隐藏密码' : '显示密码';
        tog.setAttribute('aria-label', tog.title);
      }
      if (rem) rem.checked = !!d.remember;
    });
  }

  async function refreshMailData(resetForm) {
    const [cfgRes, pendRes] = await Promise.all([
      fetch('/api/books/mail/config').then(r => r.json()),
      fetch('/api/books/mail/pending').then(r => r.json()),
    ]);
    if (!cfgRes || !cfgRes.ok) throw new Error((cfgRes && cfgRes.err) || '读取邮箱配置失败');
    if (!pendRes || !pendRes.ok) throw new Error((pendRes && pendRes.err) || '读取待处理账单失败');
    pendCache = pendRes;
    fillConfigForm(cfgRes, resetForm);
    renderPending(pendRes);
  }

  async function handleAccountSummaryClick(e) {
    const singlePullBtn = e.target.closest('.mail-acc-pull');
    if (singlePullBtn) {
      const accId = singlePullBtn.dataset.pullAcc || '';
      const accEmail = singlePullBtn.dataset.pullEmail || accId;
      if (accId) {
        const targetAcc = getAccounts(cfgCache).find(a => a.id === accId);
        if (targetAcc && !targetAcc.has_secret) {
          toast('请先补充该邮箱的授权码');
          startEditAccount(targetAcc);
          return;
        }
        selectedAccId = accId;
        renderPending(pendCache);
        await runMailSync(accId, accEmail, singlePullBtn, false);
      }
      return;
    }
    const editBtn = e.target.closest('.mail-acc-edit');
    if (editBtn) {
      const accId = editBtn.dataset.editAcc || '';
      const acc = getAccounts(cfgCache).find(a => a.id === accId);
      if (acc) startEditAccount(acc);
      return;
    }
    const delBtn = e.target.closest('.mail-acc-del');
    if (delBtn) {
      const accId = delBtn.dataset.delAcc || '';
      const accEmail = delBtn.dataset.delEmail || accId;
      if (!accId) return;
      if (!await uiConfirm(`确定移除邮箱 ${accEmail} 及其待处理暂存附件？`, { title: '移除同步邮箱', okText: '确认移除' })) return;
      try {
        const res = await fetch('/api/books/mail/clear', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ account_id: accId }),
        });
        const out = await res.json();
        if (!res.ok || !out.ok) throw new Error(out.err || '移除失败');
        delete accErrors[accId];
        delete accErrors[accEmail.toLowerCase()];
        setSyncBanner('');
        await refreshMailData(true);
        toast(`已移除邮箱：${accEmail}`);
        if (!getAccounts(cfgCache).length) switchTab('settings');
      } catch (err) {
        toast('移除失败：' + err.message);
      }
      return;
    }
    const row = e.target.closest('.mail-acc-row');
    if (row && row.dataset.selAcc) {
      selectedAccId = row.dataset.selAcc;
      if (dismissedBox) dismissedBox.open = false;
      renderPending(pendCache);
      const selAcc = getSelectedAccount();
      const selErr = selAcc ? (accErrors[selAcc.id] || accErrors[(selAcc.email || '').toLowerCase()] || '') : '';
      if (selErr) setSyncBanner(`${selAcc.email} 拉取失败：${selErr}`, 'err');
      else setSyncBanner('');
    }
  }

  if (accSummaryEl) accSummaryEl.addEventListener('click', handleAccountSummaryClick);

  if (savedPwBoxEl) {
    savedPwBoxEl.addEventListener('click', async e => {
      const delBtn = e.target.closest('.mail-pw-del');
      if (!delBtn) return;
      const sender = delBtn.dataset.forgetSender || '';
      if (!sender) return;
      try {
        const res = await fetch('/api/books/mail/forget_password', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ sender }),
        });
        const out = await res.json();
        if (!res.ok || !out.ok) throw new Error(out.err || '删除失败');
        cfgCache = out;
        renderSavedPasswords(out.saved_passwords);
        toast(`已删除 ${sender} 的记住密码`);
      } catch (err) {
        toast('删除失败：' + err.message);
      }
    });
  }

  btn.addEventListener('click', async () => {
    statusEl.textContent = '';
    setSyncBanner('');
    cancelEditAccount();
    const hasCachedAcc = !!(cfgCache && getAccounts(cfgCache).length);
    switchTab(hasCachedAcc ? 'pending' : 'local');
    let userSwitched = false;
    const markSwitched = () => { userSwitched = true; };
    tabLocal.addEventListener('click', markSwitched, { once: true });
    tabPending.addEventListener('click', markSwitched, { once: true });
    tabSettings.addEventListener('click', markSwitched, { once: true });
    modal.hidden = false;
    try {
      await refreshMailData();
      if (!userSwitched) {
        if (cfgCache && getAccounts(cfgCache).length) {
          switchTab('pending');
        } else {
          if (cfgCache) fillConfigForm(cfgCache, true);
          switchTab('local');
        }
      }
    } catch (e) {
      toast('读取邮箱配置失败：' + e.message);
    }
  });

  tabLocal.addEventListener('click', () => switchTab('local'));
  $('#localImportPickBtn').addEventListener('click', () => {
    modal.hidden = true;
    doImport();
  });
  tabPending.addEventListener('click', () => {
    cancelEditAccount();
    switchTab('pending');
  });
  tabSettings.addEventListener('click', () => {
    cancelEditAccount();
    if (cfgCache) fillConfigForm(cfgCache, true);
    switchTab('settings');
  });
  $('#mailProvider').addEventListener('change', e => renderGuide(e.target.value));
  $('#mailEmail').addEventListener('input', () => syncEmailSuffixUI($('#mailProvider').value));
  $('#mailCloseBtn').addEventListener('click', () => { modal.hidden = true; });
  registerModalEsc(modal, 45);

  $('#mailTestBtn').addEventListener('click', async () => {
    const b = $('#mailTestBtn');
    if (b.disabled) return;
    b.disabled = true;
    statusEl.textContent = '正在测试 IMAP 只读连接…';
    try {
      const res = await fetch('/api/books/mail/test', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(collectConfigForm()),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.err || '连接失败');
      statusEl.textContent = `连接成功！收件箱共 ${out.inbox_count} 封邮件（耗时 ${out.latency_ms}ms，只读模式）`;
    } catch (e) {
      statusEl.textContent = '测试失败：' + e.message;
    } finally {
      b.disabled = false;
    }
  });

  $('#mailSaveBtn').addEventListener('click', async () => {
    const b = $('#mailSaveBtn');
    if (b.disabled) return;
    b.disabled = true;
    const wasEditing = !!editingAccId;
    statusEl.textContent = '正在保存…';
    try {
      const res = await fetch('/api/books/mail/config', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(collectConfigForm()),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.err || '保存失败');
      const savedEmail = (out.saved_account && out.saved_account.email) || out.email || '';
      if (out.saved_account && out.saved_account.id) {
        selectedAccId = out.saved_account.id;
        delete accErrors[out.saved_account.id];
      }
      delete accErrors[savedEmail.toLowerCase()];
      cancelEditAccount();
      fillConfigForm(out, true);
      renderPending(pendCache);
      statusEl.textContent = '';
      toast(wasEditing ? `已更新邮箱设置：${savedEmail}` : `已保存同步邮箱：${savedEmail}`);
      switchTab('pending');
    } catch (e) {
      statusEl.textContent = '保存失败：' + e.message;
    } finally {
      b.disabled = false;
    }
  });

  $('#mailClearBtn').addEventListener('click', async () => {
    const b = $('#mailClearBtn');
    if (b.disabled) return;
    if (!await uiConfirm('确定清空全部已保存的邮箱配置、授权码和待处理暂存附件？', { title: '清空全部邮箱', okText: '确认清空' })) return;
    b.disabled = true;
    try {
      const res = await fetch('/api/books/mail/clear', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.err || '清除失败');
      accErrors = {};
      setSyncBanner('');
      cancelEditAccount();
      await refreshMailData(true);
      statusEl.textContent = '已清空全部邮箱配置与本地暂存';
      toast('已清空全部邮箱配置');
    } catch (e) {
      statusEl.textContent = '清除失败：' + e.message;
    } finally {
      b.disabled = false;
    }
  });

  async function runMailSync(accountId, accountEmail, triggerBtn, includeDismissed) {
    const allPullBtns = [pullBtn, ...document.querySelectorAll('.mail-acc-pull')];
    const origText = triggerBtn ? triggerBtn.textContent : '';
    allPullBtns.forEach(b => { if (b) b.disabled = true; });
    if (triggerBtn) triggerBtn.textContent = '拉取中…';
    const targetLabel = accountEmail || '全部已绑定邮箱';
    setSyncBanner(`正在连接 ${targetLabel} 并扫描账单邮件（只读模式）…`);
    try {
      const payload = { mode: 'full' };
      if (accountId) payload.account_id = accountId;
      if (includeDismissed) payload.include_dismissed = true;
      const res = await fetch('/api/books/mail/sync', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const out = await res.json();
      if (!res.ok || !out.ok) throw new Error(out.err || '拉取失败');
      if (accountId) {
        delete accErrors[accountId];
        if (accountEmail) delete accErrors[accountEmail.toLowerCase()];
      } else {
        accErrors = {};
      }
      const accErrs = out.account_errors || [];
      accErrs.forEach(ae => {
        if (ae && ae.email) accErrors[ae.email.toLowerCase()] = ae.error || '连接失败';
      });
      const imp = out.auto_imported || {};
      const errs = out.parse_errors || [];
      const unlockTip = (imp.auto_unlocked || 0) > 0 ? `（含自动解密 ${imp.auto_unlocked} 份）` : '';
      const errTip = errs.length ? `；${errs.length} 个附件解析失败（${errs[0].filename}：${errs[0].error}）` : '';
      const accTip = accErrs.length ? `；${accErrs.length} 个邮箱失败（${accErrs[0].email}：${accErrs[0].error}）` : '';
      const prefix = accountEmail ? `${accountEmail} 同步完成` : (includeDismissed ? '已找回旧忽略邮件' : '全部邮箱同步完成');
      const summaryMsg = `${prefix}：扫描 ${out.scanned || 0} 封，自动入库 ${imp.added || 0} 笔${unlockTip}，新增待处理 ${(out.new_pending || []).length} 项${errTip}${accTip}`;
      setSyncBanner(summaryMsg, (accErrs.length || errs.length) ? 'err' : 'ok');
      toast(`${prefix}：自动入库 ${imp.added || 0} 笔，待处理 ${(out.new_pending || []).length} 项`);
      await refreshMailData(true);
      if ((imp.added || 0) > 0) await reloadAfterImport(imp.touched_months || []);
    } catch (e) {
      if (accountId) accErrors[accountId] = e.message;
      if (accountEmail) accErrors[accountEmail.toLowerCase()] = e.message;
      setSyncBanner(`${targetLabel} 拉取失败：${e.message}`, 'err');
      renderAccounts(getAccounts(cfgCache));
      toast('拉取失败：' + e.message);
    } finally {
      allPullBtns.forEach(b => { if (b) b.disabled = false; });
      if (triggerBtn && triggerBtn.isConnected) triggerBtn.textContent = origText;
      if (pullBtn) {
        pullBtn.hidden = getAccounts(cfgCache).length <= 1;
        pullBtn.textContent = '全部拉取';
      }
    }
  }

  pullBtn.addEventListener('click', () => runMailSync('', '', pullBtn, false));

  if (dismissedListEl) {
    dismissedListEl.addEventListener('click', async e => {
      const rBtn = e.target.closest('.mi-restore');
      if (!rBtn) return;
      const id = rBtn.dataset.restoreId || '';
      if (!id) return;
      rBtn.disabled = true;
      rBtn.textContent = '恢复中…';
      try {
        const res = await fetch('/api/books/mail/restore', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id }),
        });
        const out = await res.json();
        if (!res.ok || !out.ok) throw new Error(out.err || '恢复失败');
        toast(out.restored > 0 ? '已恢复到待处理账单' : '未在邮箱中找到该邮件（可能已删除或超出回溯范围）');
        await refreshMailData(true);
        if ((out.auto_imported && out.auto_imported.added) > 0) await reloadAfterImport(out.auto_imported.touched_months || []);
      } catch (err) {
        toast('恢复失败：' + err.message);
      } finally {
        if (rBtn.isConnected) { rBtn.disabled = false; rBtn.textContent = '恢复'; }
      }
    });
  }

  listEl.addEventListener('keydown', e => {
    if (e.key === 'Enter' && e.target.classList.contains('mi-pwd')) {
      const card = e.target.closest('.mail-item');
      const unlockBtn = card && card.querySelector('.mi-unlock');
      if (unlockBtn && !unlockBtn.disabled) unlockBtn.click();
    }
  });

  listEl.addEventListener('input', e => {
    if (!e.target.classList.contains('mi-pwd')) return;
    const card = e.target.closest('.mail-item[data-id]');
    if (!card) return;
    const rem = card.querySelector('.mi-remember');
    const id = card.dataset.id;
    const value = e.target.value || '';
    const shown = e.target.type === 'text';
    const remember = !!(rem && rem.checked);
    if (value || shown || remember) pwdDrafts.set(id, { value, shown, remember });
    else pwdDrafts.delete(id);
  });

  listEl.addEventListener('change', e => {
    if (!e.target.classList.contains('mi-remember')) return;
    const card = e.target.closest('.mail-item[data-id]');
    if (!card) return;
    const inp = card.querySelector('.mi-pwd');
    const id = card.dataset.id;
    const value = inp ? (inp.value || '') : '';
    const shown = !!(inp && inp.type === 'text');
    const remember = !!e.target.checked;
    if (value || shown || remember) pwdDrafts.set(id, { value, shown, remember });
    else pwdDrafts.delete(id);
  });

  listEl.addEventListener('click', async e => {
    const card = e.target.closest('.mail-item');
    if (!card) return;
    const id = card.dataset.id;
    const tog = e.target.closest('.mi-pwd-toggle');
    if (tog) {
      const inp = card.querySelector('.mi-pwd');
      if (!inp) return;
      const show = inp.type === 'password';
      inp.type = show ? 'text' : 'password';
      tog.innerHTML = show ? EYE_OFF_SVG : EYE_OPEN_SVG;
      tog.title = show ? '隐藏密码' : '显示密码';
      tog.setAttribute('aria-label', tog.title);
      const rem = card.querySelector('.mi-remember');
      pwdDrafts.set(id, { value: inp.value || '', shown: show, remember: !!(rem && rem.checked) });
      inp.focus();
      return;
    }
    if (e.target.classList.contains('mi-dismiss')) {
      if (e.target.disabled) return;
      e.target.disabled = true;
      try {
        const res = await fetch('/api/books/mail/dismiss', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id }),
        });
        const out = await res.json();
        if (!res.ok || !out || !out.ok) throw new Error((out && out.err) || '忽略失败');
        pwdDrafts.delete(id);
        await refreshMailData();
      } catch (err) {
        toast('忽略失败：' + err.message);
      } finally {
        e.target.disabled = false;
      }
      return;
    }
    if (e.target.classList.contains('mi-unlock')) {
      const pwdInp = card.querySelector('.mi-pwd');
      const remChk = card.querySelector('.mi-remember');
      const pwd = (pwdInp && pwdInp.value || '').trim();
      const rememberPassword = !!(remChk && remChk.checked);
      if (!pwd) { toast('请先输入密码'); return; }
      e.target.disabled = true;
      e.target.textContent = '解密中…';
      try {
        const res = await fetch('/api/books/mail/unlock', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id, password: pwd, remember_password: rememberPassword }),
        });
        const out = await res.json();
        if (!res.ok || !out.ok) throw new Error(out.err || '解密失败');
        pwdDrafts.delete(id);
        const rep = out.import_report || {};
        const savedTip = out.password_saved ? '，已记住该发件人密码' : '';
        toast(`解密入库成功：新增 ${rep.added || 0} 笔，重复 ${rep.dup || 0} 笔${savedTip}`);
        await refreshMailData();
        await reloadAfterImport(rep.touched_months || []);
      } catch (err) {
        toast(err.message);
        e.target.disabled = false;
        e.target.textContent = '解密入库';
      }
    }
  });

  (async () => {
    try {
      const [cfgRes, pendRes] = await Promise.all([
        fetch('/api/books/mail/config').then(r => r.json()),
        fetch('/api/books/mail/pending').then(r => r.json()),
      ]);
      const basePending = (pendRes && pendRes.pending_count) || 0;
      setBadge(basePending);
      if (cfgRes && cfgRes.ok && cfgRes.enabled && cfgRes.check_on_startup) {
        const chk = await fetch('/api/books/mail/sync', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ mode: 'check_only' }),
        }).then(r => r.json());
        if (chk && chk.ok) setBadge(chk.badge_count || basePending);
      }
    } catch (_) {}
  })();
})();
