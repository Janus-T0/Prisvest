/* ---- 记账页图表渲染（分类、商家、每日热力/折线、12个月趋势） ---- */
function makeTooltip(container) {
  let tip = container.querySelector('.tooltip');
  if (!tip) {
    tip = document.createElement('div');
    tip.className = 'tooltip';
    container.appendChild(tip);
  }
  return tip;
}

function positionChartTip(tip, container, prefX, rowY) {
  const cw = container.clientWidth || 300;
  const tw = tip.offsetWidth || 200;
  const th = tip.offsetHeight || 32;
  const maxLeft = Math.max(4, cw - tw - 8);
  tip.style.left = clamp(prefX, 4, maxLeft) + 'px';
  const scrollTop = container.scrollTop || 0;
  const ch = container.clientHeight || 0;
  let topPos = rowY - 4;
  if (ch > 0 && topPos + th > scrollTop + ch - 4) {
    topPos = Math.max(scrollTop + 4, rowY - th - 4);
  }
  tip.style.top = topPos + 'px';
}

function barColor(i) {
  return i === 0 ? 'var(--bar-1)' : 'var(--bar-rest)';
}

function renderCategoryBars(d) {
  const el = $('#catChart');
  el.innerHTML = '';
  const items = d.categories.filter(x => x.amount > 0);
  const subEl = $('#catSub');
  if (subEl) {
    subEl.textContent = items.length > 10
      ? `净额，退款已冲减 · 共 ${items.length} 类，滚轮查看更多`
      : '净额，退款已冲减 · 点分类筛选明细';
  }
  if (!items.length) { el.innerHTML = '<p class="note">本月没有消费记录</p>'; return; }
  const W = Math.max(280, el.clientWidth - (items.length > 10 ? 10 : 0));
  const budgets = (!isRangeMode() && d.budgets) || {};
  const anomalies = (!isRangeMode() && d.compare && d.compare.cat_anomalies) || {};
  const hasBudget = Object.values(budgets).some(v => v > 0);
  const isEnMode = typeof isEn === 'function' && isEn();
  const labelW = isEnMode ? 96 : 76, valueW = hasBudget ? 176 : 138, rowH = 27, barH = 18, top = 6;
  const max = Math.max(...items.map(x => x.amount));
  const totalCat = items.reduce((s, x) => s + x.amount, 0) || 1;
  const plotW = Math.max(60, W - labelW - valueW);
  const H = top + items.length * rowH;
  const svg = svgEl('svg', {
    width: W, height: H, viewBox: `0 0 ${W} ${H}`,
    style: `width:100%;max-width:${W}px;height:auto`,
    role: 'img', 'aria-label': '支出分类横向条形图',
  });
  const tip = makeTooltip(el);

  items.forEach((it, i) => {
    const y = top + i * rowH;
    const bw = Math.max(2, plotW * (it.amount / max));
    const share = (it.amount / totalCat * 100).toFixed(1);
    const cap = budgets[it.name] > 0 ? budgets[it.name] : 0;
    const anom = anomalies[it.name];
    let valFill = 'var(--ink)';
    let valTxt = `${money0(it.amount)} · ${share}%`;
    if (cap) {
      valTxt = `${money0(it.amount)} / ${money0(cap)}`;
      if (it.amount > cap) valFill = 'var(--bad)';
      else if (it.amount >= cap * 0.9) valFill = 'var(--warn)';
    }
    if (anom) valTxt += ' 异常';
    const dispCat = (isEnMode && typeof tr === 'function') ? tr(it.name) : it.name;
    const maxCatLen = isEnMode ? 14 : 6;
    const shortName = dispCat.length > maxCatLen ? dispCat.slice(0, maxCatLen) + '…' : dispCat;
    svg.appendChild(svgEl('text', {
      x: labelW - 8, y: y + barH / 2 + 4, 'text-anchor': 'end', fill: 'var(--ink2)', 'font-size': '12'
    })).textContent = shortName;
    svg.appendChild(svgEl('path', {
      d: barPath(labelW, y, bw, barH, 3), fill: cap && it.amount > cap ? 'var(--bad)' : (cap && it.amount >= cap * 0.9 ? 'var(--warn)' : barColor(i))
    }));
    svg.appendChild(svgEl('text', {
      class: 'pv-svg', x: labelW + bw + 8, y: y + barH / 2 + 4, fill: valFill, 'font-size': '12', 'font-variant-numeric': 'tabular-nums'
    })).textContent = valTxt;
    const hit = svgEl('rect', {x: 0, y: y - 2, width: W, height: rowH, fill: 'transparent', style: 'cursor:pointer'});
    hit.addEventListener('mouseenter', () => {
      tip.className = 'tooltip on';
      tip.textContent = `${it.name} · ${money(it.amount)} (${share}%) · ${it.count} 笔`
        + (cap ? ` · 预算 ${money0(cap)}` : '')
        + (anom ? ` · 高于均额 ${money0(anom.avg)} (${anom.ratio}×)` : '');
      positionChartTip(tip, el, labelW + bw + 8, y);
    });
    hit.addEventListener('mouseleave', () => tip.classList.remove('on'));
    hit.addEventListener('click', () => openDrawer({title: it.name, cat: it.name}));
    svg.appendChild(hit);
  });
  el.appendChild(svg);
}

function renderMerchants(d) {
  const el = $('#merchantChart');
  el.innerHTML = '';
  const items = d.top_merchants.filter(x => x.amount > 0);
  if (!items.length) { el.innerHTML = '<p class="note">暂无数据</p>'; return; }
  const W = Math.max(300, el.clientWidth);
  const labelW = 124, valueW = 76, rowH = 27, barH = 18, top = 6;
  const max = Math.max(...items.map(x => x.amount));
  const plotW = W - labelW - valueW;
  const H = top + items.length * rowH;
  const svg = svgEl('svg', {width: W, height: H, role: 'img', 'aria-label': '商家支出横向条形图'});
  const tip = makeTooltip(el);
  items.forEach((it, i) => {
    const y = top + i * rowH;
    const bw = Math.max(2, plotW * (it.amount / max));
    const name = it.name.length > 10 ? it.name.slice(0, 10) + '…' : it.name;
    const t = svgEl('text', {x: labelW - 8, y: y + barH / 2 + 4, 'text-anchor': 'end', fill: 'var(--ink2)', 'font-size': '12', 'data-no-i18n': '1'});
    t.textContent = name;
    svg.appendChild(t);
    svg.appendChild(svgEl('path', {d: barPath(labelW, y, bw, barH, 3), fill: barColor(i)}));
    svg.appendChild(svgEl('text', {
      class: 'pv-svg', x: labelW + bw + 8, y: y + barH / 2 + 4, fill: 'var(--ink)', 'font-size': '12', 'font-variant-numeric': 'tabular-nums'
    })).textContent = money0(it.amount);
    const hit = svgEl('rect', {x: 0, y: y - 2, width: W, height: rowH, fill: 'transparent'});
    hit.addEventListener('mouseenter', () => {
      tip.className = 'tooltip on';
      tip.textContent = `${it.name} · ${money(it.amount)}`;
      positionChartTip(tip, el, labelW + bw + 8, y);
    });
    hit.addEventListener('mouseleave', () => tip.classList.remove('on'));
    hit.addEventListener('click', () => openDrawer({title: it.name, merchant: it.name}));
    hit.setAttribute('style', 'cursor:pointer');
    svg.appendChild(hit);
  });
  el.appendChild(svg);
}

/* ---------- 图表：每日 ---------- */
function renderDaily(d) {
  const tog = $('#dailyToggle'), sub = $('#dailySub');
  if (isRangeMode()) {
    if (tog) tog.hidden = true;
    if (sub) sub.textContent = `${rangeText()} · 每日折线`;
    renderDailyLine(d);
    return;
  }
  if (tog) tog.hidden = false;
  if (sub) sub.textContent = '当月';
  if (state.dailyView === 'line') renderDailyLine(d);
  else renderDailyCalendar(d);
}

function renderDailyLine(d) {
  const el = $('#dailyChart');
  el.innerHTML = '';
  const data = d.daily || [];
  if (!data.length) { el.innerHTML = '<p class="note">暂无数据</p>'; return; }
  const W = Math.max(320, el.clientWidth), H = 190;
  const l = 44, r = 14, t = 12, b = 26;
  const plotW = W - l - r, plotH = H - t - b;
  const maxV = Math.max(100, ...data.map(x => x.amount));
  const step = niceStep(maxV);
  const yMax = Math.ceil(maxV / step) * step;
  const x = i => data.length <= 1 ? l + plotW / 2 : l + i / (data.length - 1) * plotW;
  const y = v => t + plotH - (v / yMax) * plotH;

  const svg = svgEl('svg', {width: W, height: H, role: 'img', 'aria-label': '每日支出折线图'});
  // grid
  for (let v = 0; v <= yMax; v += step) {
    svg.appendChild(svgEl('line', {x1: l, x2: l + plotW, y1: y(v), y2: y(v), stroke: 'var(--grid)', 'stroke-width': 1}));
    svg.appendChild(svgEl('text', {class: 'pv-svg', x: l - 8, y: y(v) + 4, 'text-anchor': 'end', fill: 'var(--ink3)', 'font-size': '11', 'font-variant-numeric': 'tabular-nums'})).textContent = Math.round(v).toLocaleString('zh-CN');
  }
  // x ticks
  if (isRangeMode()) {
    const nTicks = Math.min(6, data.length);
    const seen = new Set();
    for (let k = 0; k < nTicks; k++) {
      const idx = nTicks === 1 ? 0 : Math.round(k / (nTicks - 1) * (data.length - 1));
      if (seen.has(idx)) continue;
      seen.add(idx);
      const dt = data[idx].date || '';
      const lbl = dt ? `${Number(dt.slice(5, 7))}/${Number(dt.slice(8))}` : `${data[idx].day}日`;
      svg.appendChild(svgEl('text', {x: x(idx), y: H - 8, 'text-anchor': 'middle', fill: 'var(--ink3)', 'font-size': '11'})).textContent = lbl;
    }
  } else {
    [1, 5, 10, 15, 20, 25, data.length].filter((v, i, a) => a.indexOf(v) === i).forEach(day => {
      if (day > data.length) return;
      svg.appendChild(svgEl('text', {x: x(day - 1), y: H - 8, 'text-anchor': 'middle', fill: 'var(--ink3)', 'font-size': '11'})).textContent = day + '日';
    });
  }
  // area + line
  const pts = data.map((x2, i) => [x(i), y(x2.amount)]);
  const line = pts.map((p, i) => (i ? 'L' : 'M') + p[0] + ',' + p[1]).join(' ');
  const area = `M${pts[0][0]},${t + plotH} L` + pts.map(p => p.join(',')).join(' L') + ` L${pts[pts.length - 1][0]},${t + plotH} Z`;
  svg.appendChild(svgEl('path', {d: area, fill: 'var(--bar-1)', opacity: .12}));
  svg.appendChild(svgEl('path', {d: line, fill: 'none', stroke: 'var(--bar-1)', 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round'}));

  const cross = svgEl('line', {x1: 0, x2: 0, y1: t, y2: t + plotH, stroke: 'var(--axis)', 'stroke-width': 1, opacity: 0});
  const dot = svgEl('circle', {r: 4, fill: 'var(--bar-1)', stroke: 'var(--surface)', 'stroke-width': 2, opacity: 0});
  svg.appendChild(cross); svg.appendChild(dot);

  const tip = makeTooltip(el);
  const overlay = svgEl('rect', {x: l, y: t, width: plotW, height: plotH, fill: 'transparent'});
  overlay.addEventListener('mousemove', ev => {
    const rect = svg.getBoundingClientRect();
    const px = ev.clientX - rect.left;
    const idx = clamp(Math.round((px - l) / (plotW || 1) * (data.length - 1)), 0, data.length - 1);
    const item = data[idx];
    cross.setAttribute('x1', x(idx)); cross.setAttribute('x2', x(idx)); cross.setAttribute('opacity', 1);
    dot.setAttribute('cx', x(idx)); dot.setAttribute('cy', y(item.amount)); dot.setAttribute('opacity', 1);
    tip.className = 'tooltip on';
    tip.textContent = item.date
      ? `${item.date} · ${money(item.amount)}`
      : `${monthLabel(state.month).slice(5)}${item.day}日 · ${money(item.amount)}`;
    tip.style.left = clamp(x(idx) - 60, 0, W - 150) + 'px';
    tip.style.top = Math.max(0, y(item.amount) - 40) + 'px';
  });
  overlay.addEventListener('mouseleave', () => {
    cross.setAttribute('opacity', 0); dot.setAttribute('opacity', 0); tip.classList.remove('on');
  });
  svg.appendChild(overlay);
  el.appendChild(svg);
}

function renderDailyCalendar(d) {
  const el = $('#dailyChart');
  el.innerHTML = '';
  const data = d.daily || [];
  if (!data.length) { el.innerHTML = '<p class="note">暂无数据</p>'; return; }
  const [y, m] = state.month.split('-').map(Number);
  const offset = (new Date(y, m - 1, 1).getDay() + 6) % 7;  // 周一为第一列
  const pos = data.filter(x => x.amount > 0).map(x => x.amount).sort((a, b) => a - b);
  const q = p => pos.length ? pos[Math.min(pos.length - 1, Math.floor(p * (pos.length - 1)))] : 0;
  const th = [q(.25), q(.5), q(.75), q(.9)];
  const bucket = v => {
    if (!(v > 0)) return 0;
    let b = 1;
    for (const t of th) if (v > t) b++;
    return Math.min(5, b);
  };
  const grid = document.createElement('div');
  grid.className = 'cal';
  ['一', '二', '三', '四', '五', '六', '日'].forEach(w => {
    const h = document.createElement('div');
    h.className = 'cal-w';
    h.textContent = w;
    grid.appendChild(h);
  });
  for (let i = 0; i < offset; i++) {
    const s = document.createElement('div');
    s.className = 'cal-cell empty';
    grid.appendChild(s);
  }
  const tip = makeTooltip(el);
  const maxAmt = Math.max(0, ...data.map(x => x.amount || 0));
  const countByDate = new Map();
  for (const t of (d.transactions || [])) {
    if (!t.dup_of && (t.type === 'expense' || t.type === 'refund')) {
      countByDate.set(t.date, (countByDate.get(t.date) || 0) + 1);
    }
  }
  data.forEach(x => {
    const date = `${state.month}-${String(x.day).padStart(2, '0')}`;
    const c = document.createElement('div');
    const isMax = maxAmt > 0 && x.amount === maxAmt;
    c.className = 'cal-cell b' + bucket(x.amount) + (isMax ? ' is-max' : '') + (state.dayFilter === date ? ' sel' : '');
    const amtTxt = x.amount >= 1000
      ? (x.amount / 1000).toFixed(1).replace(/\.0$/, '') + 'k'
      : Math.round(x.amount);
    c.innerHTML = `<span class="d">${x.day}</span>` + (x.amount > 0 ? `<span class="a">${amtTxt}</span>` : '');
    const cnt = countByDate.get(date) || 0;
    c.addEventListener('mouseenter', () => {
      const er = el.getBoundingClientRect(), cr = c.getBoundingClientRect();
      tip.className = 'tooltip on';
      tip.textContent = `${monthLabel(state.month)}${x.day}日 · ${money(x.amount)} · ${cnt} 笔`;
      tip.style.left = clamp(cr.left - er.left, 0, Math.max(0, el.clientWidth - 190)) + 'px';
      tip.style.top = Math.max(0, cr.top - er.top - 34) + 'px';
    });
    c.addEventListener('mouseleave', () => tip.classList.remove('on'));
    c.addEventListener('click', () => {
      const same = state.dayFilter === date;
      state.dayFilter = same ? null : date;
      renderDailyCalendar(d);
      renderTable();
      if (same) closeDrawer();
      else openDrawer({title: `${Number(date.slice(8))}日`, date});
    });
    grid.appendChild(c);
  });
  el.appendChild(grid);
  const lg = document.createElement('div');
  lg.className = 'cal-legend';
  lg.innerHTML = '<span>少</span>' + [1, 2, 3, 4, 5]
    .map(i => `<i style="background:var(--heat-${i})"></i>`).join('') + '<span>多</span>';
  el.appendChild(lg);
  const note = document.createElement('p');
  note.className = 'note';
  note.textContent = '颜色越深表示当天支出越多；点某天可筛选明细，再点一次取消。';
  el.appendChild(note);
}

function niceStep(maxV) {
  const raw = maxV / 4;
  const pow = Math.pow(10, Math.floor(Math.log10(raw)));
  const n = raw / pow;
  const m = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return m * pow;
}

/* ---------- 图表：12 个月 ---------- */
function renderTrend(d) {
  const el = $('#trendChart');
  el.innerHTML = '';
  const data = d.trend || [];
  const table = $('#trendTable');
  const hasReimb = data.some(x => (x.reimbursement || 0) > 0);
  table.innerHTML = hasReimb
    ? `<table><thead><tr><th>月份</th><th class="num">收入</th><th class="num">账面支出</th><th class="num">差旅报销</th></tr></thead><tbody>${
        data.map(x => `<tr><td>${monthLabel(x.month)}</td><td class="num">${money0(x.income)}</td><td class="num">${money0(x.expense)}</td><td class="num">${x.reimbursement > 0 ? money0(x.reimbursement) : '—'}</td></tr>`).join('')
      }</tbody></table>`
    : `<table><thead><tr><th>月份</th><th class="num">收入</th><th class="num">支出（净）</th></tr></thead><tbody>${
        data.map(x => `<tr><td>${monthLabel(x.month)}</td><td class="num">${money0(x.income)}</td><td class="num">${money0(x.expense)}</td></tr>`).join('')
      }</tbody></table>`;
  if (!data.length) { el.innerHTML = '<p class="note">暂无数据</p>'; return; }

  const isEnT = typeof isEn === 'function' && isEn();
  const W = Math.max(320, el.clientWidth), H = 200;
  const l = 54, r = isEnT ? 94 : 68, t = 14, b = 26;
  const plotW = W - l - r, plotH = H - t - b;
  const maxV = Math.max(100, ...data.flatMap(x => [x.income, x.expense]));
  const step = niceStep(maxV);
  const yMax = Math.ceil(maxV / step) * step;
  const x = i => data.length === 1 ? l + plotW / 2 : l + i / (data.length - 1) * plotW;
  const y = v => t + plotH - (v / yMax) * plotH;

  const svg = svgEl('svg', {width: W, height: H, role: 'img', 'aria-label': '近十二个月收入支出折线图'});
  const numLoc = isEnT ? 'en-US' : 'zh-CN';
  for (let v = 0; v <= yMax; v += step) {
    svg.appendChild(svgEl('line', {x1: l, x2: l + plotW, y1: y(v), y2: y(v), stroke: 'var(--grid)', 'stroke-width': 1}));
    svg.appendChild(svgEl('text', {class: 'pv-svg', x: l - 8, y: y(v) + 4, 'text-anchor': 'end', fill: 'var(--ink3)', 'font-size': '11', 'font-variant-numeric': 'tabular-nums'})).textContent = Math.round(v).toLocaleString(numLoc);
  }
  data.forEach((m, i) => {
    if (data.length === 1 || i === 0 || i === data.length - 1 || i === Math.floor((data.length - 1) / 2)) {
      svg.appendChild(svgEl('text', {x: x(i), y: H - 8, 'text-anchor': 'middle', fill: 'var(--ink3)', 'font-size': '11'})).textContent = m.month.slice(5).replace(/^0/, '') + '月';
    }
  });

  const series = [
    {key: 'income', color: 'var(--chart-1)', name: '收入'},
    {key: 'expense', color: 'var(--chart-2)', name: '支出'}
  ];
  series.forEach(s => {
    const pts = data.map((m, i) => [x(i), y(m[s.key])]);
    if (pts.length > 1) {
      svg.appendChild(svgEl('path', {
        d: pts.map((p, i) => (i ? 'L' : 'M') + p[0] + ',' + p[1]).join(' '),
        fill: 'none', stroke: s.color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round'
      }));
    }
    pts.forEach((p, i) => {
      svg.appendChild(svgEl('circle', {cx: p[0], cy: p[1], r: 4, fill: s.color, stroke: 'var(--surface)', 'stroke-width': 2}));
    });
    const last = pts[pts.length - 1];
    const val = data[data.length - 1][s.key];
    // 数据点本身已用系列色，标签不再加第二个圆点
    svg.appendChild(svgEl('text', {
      class: 'pv-svg', x: last[0] + 12, y: last[1], fill: 'var(--ink2)', 'font-size': '11', 'font-variant-numeric': 'tabular-nums'
    })).textContent = s.name + ' ' + compact(val);
  });

  const tip = makeTooltip(el);
  const cross = svgEl('line', {x1: 0, x2: 0, y1: t, y2: t + plotH, stroke: 'var(--axis)', 'stroke-width': 1, opacity: 0});
  svg.appendChild(cross);
  const overlay = svgEl('rect', {x: l - 10, y: t, width: plotW + 20, height: plotH, fill: 'transparent'});
  overlay.addEventListener('mousemove', ev => {
    const rect = svg.getBoundingClientRect();
    const px = ev.clientX - rect.left;
    const idx = clamp(Math.round((px - l) / (plotW || 1) * (data.length - 1)), 0, data.length - 1);
    const m = data[idx];
    cross.setAttribute('x1', x(idx)); cross.setAttribute('x2', x(idx)); cross.setAttribute('opacity', 1);
    tip.className = 'tooltip on';
    tip.textContent = `${monthLabel(m.month)} · 收入 ${money0(m.income)} · 支出 ${money0(m.expense)}${m.reimbursement > 0 ? ` · 报销 ${money0(m.reimbursement)}` : ''}${m.repay_offset > 0 ? ` · 回款 ${money0(m.repay_offset)}` : ''}`;
    tip.style.left = clamp(x(idx) - 80, 0, W - 230) + 'px';
    tip.style.top = '0px';
  });
  overlay.addEventListener('mouseleave', () => { cross.setAttribute('opacity', 0); tip.classList.remove('on'); });
  svg.appendChild(overlay);
  el.appendChild(svg);
}

function redrawCharts() {
  if (!state.data || state.data.is_empty) return;
  renderCategoryBars(state.data);
  renderMerchants(state.data);
  renderDaily(state.data);
  renderTrend(state.data);
}
