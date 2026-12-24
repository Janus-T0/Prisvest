/* ---- toggles ---- */
const tableBtn=document.getElementById('tableBtn');
const drawer=document.getElementById('drawer'), drawerMask=document.getElementById('drawerMask');
function openTableDrawer(){
  buildTables();
  drawerMask.classList.add('open'); drawer.classList.add('open');
  drawer.setAttribute('aria-hidden','false'); tableBtn.classList.add('on');
}
function closeTableDrawer(){
  drawerMask.classList.remove('open'); drawer.classList.remove('open');
  drawer.setAttribute('aria-hidden','true'); tableBtn.classList.remove('on');
}
tableBtn.addEventListener('click', ()=>{ drawer.classList.contains('open') ? closeTableDrawer() : openTableDrawer(); });
document.getElementById('drawerClose').addEventListener('click', closeTableDrawer);
drawerMask.addEventListener('click', closeTableDrawer);

/* ---- keyboard shortcuts ---- */
const sideStatusEl = document.getElementById('sideStatus');
if(sideStatusEl) sideStatusEl.addEventListener('click', openKbdModal);
const kbdModalEl = document.getElementById('kbdModal');
registerModalEsc(calModal, 40);
registerEscHandler(() => {
  if (drawer && drawer.classList.contains('open')) { closeTableDrawer(); return true; }
  return false;
}, 10);
document.addEventListener('keydown', e=>{
  if(e.repeat||e.ctrlKey||e.metaKey||e.altKey) return;
  if(/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
  if(document.querySelector('.modal:not([hidden]), .drawer.open')) return;
  if(e.key==='1') (window.navigateByNavSlot ? window.navigateByNavSlot(0) : (location.href='/invest'));
  else if(e.key==='2') (window.navigateByNavSlot ? window.navigateByNavSlot(1) : (location.href='/books'));
  else if(e.key==='d'||e.key==='D') applyThemeBtn();
  else if(e.key==='p'||e.key==='P') setPrivacy(!document.documentElement.classList.contains('privacy-mode'));
  else if(e.key==='r'||e.key==='R') doRefresh();
  else if(e.key==='c'||e.key==='C') openCalModal();
  else if(e.key==='t'||e.key==='T') document.getElementById('tableBtn').click();
  else if(e.key==='?') openKbdModal();
});
function syncColors(){ /* CSS vars drive everything; nothing to redraw */ }

/* ---- UI Motion & Micro-interactions ---- */
(() => {
  if (typeof window === 'undefined' || typeof performance === 'undefined' || typeof requestAnimationFrame !== 'function') return;
  const reduced = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  // 1. Sliding segmented controls (shared via common.js)
  initSegmented('#viewTabs');
  initSegmented('#sankeyTabs');
  initSegmented('#calTabs');
  const calBtnEl = document.getElementById('calBtn');
  if (calBtnEl) calBtnEl.addEventListener('click', () => requestAnimationFrame(() => window._syncSegmented && window._syncSegmented()));

  // 3. Custom Apple range slider fill sync
  function syncRange(r) {
    if (!r || r.type !== 'range') return;
    const min = parseFloat(r.min || 0), max = parseFloat(r.max || 100), val = parseFloat(r.value || 0);
    const pctVal = max > min ? Math.max(0, Math.min(100, (val - min) / (max - min) * 100)) : 0;
    r.style.setProperty('--val-pct', pctVal.toFixed(2) + '%');
  }
  const syncAllRanges = () => document.querySelectorAll('input[type="range"]').forEach(syncRange);
  document.addEventListener('input', e => { if (e.target && e.target.type === 'range') syncRange(e.target); });
  const wiResetEl = document.getElementById('wiReset');
  if (wiResetEl) wiResetEl.addEventListener('click', () => requestAnimationFrame(syncAllRanges));
  if (typeof MutationObserver !== 'undefined') {
    ['#stress', '#whatIf', '#calForm'].forEach(sel => {
      const box = document.querySelector(sel);
      if (box) new MutationObserver(syncAllRanges).observe(box, { childList: true, subtree: true });
    });
  }
  syncAllRanges();

  // 4. Staggered card entrance & donut re-entrance
  const cards = [...document.querySelectorAll('.grid > .card')];
  cards.forEach((c, i) => c.style.setProperty('--stagger', Math.min(i, 5)));
  const vt = document.getElementById('viewTabs');
  const allocBar = document.getElementById('allocBar');
  const allocLeg = document.getElementById('allocLegend');
  let donutRaf = 0;
  function donutArcPath(cx, cy, R, r, a0, a1) {
    const span = Math.min(a1 - a0, Math.PI * 2 - 0.001);
    if (span < 0.002) return '';
    const end = a0 + span, large = span > Math.PI ? 1 : 0;
    const x1 = cx + R * Math.cos(a0), y1 = cy + R * Math.sin(a0);
    const x2 = cx + R * Math.cos(end), y2 = cy + R * Math.sin(end);
    const x3 = cx + r * Math.cos(end), y3 = cy + r * Math.sin(end);
    const x4 = cx + r * Math.cos(a0), y4 = cy + r * Math.sin(a0);
    return `M${x1.toFixed(2)},${y1.toFixed(2)} A${R},${R} 0 ${large} 1 ${x2.toFixed(2)},${y2.toFixed(2)} L${x3.toFixed(2)},${y3.toFixed(2)} A${r},${r} 0 ${large} 0 ${x4.toFixed(2)},${y4.toFixed(2)} Z`;
  }
  function animateDonut() {
    if (reduced || !allocBar) return;
    const slices = [...allocBar.querySelectorAll('.donut-slice')];
    if (!slices.length) return;
    slices.forEach(s => { if (!s.dataset.dFull) s.dataset.dFull = s.getAttribute('d') || ''; });
    if (donutRaf) cancelAnimationFrame(donutRaf);
    const t0 = performance.now(), dur = 800;
    const tick = now => {
      const p = Math.min(1, (now - t0) / dur);
      const ease = p >= 1 ? 1 : 1 - Math.pow(1 - p, 3);
      if (p >= 1) {
        slices.forEach(s => s.setAttribute('d', s.dataset.dFull));
        donutRaf = 0;
        return;
      }
      const sweepEnd = -Math.PI / 2 + Math.PI * 2 * ease;
      slices.forEach(s => {
        const a0 = +s.dataset.a0, a1 = +s.dataset.a1;
        const cx = +s.dataset.cx, cy = +s.dataset.cy;
        const R = +s.dataset.rOut, r = +s.dataset.rIn;
        s.setAttribute('d', sweepEnd <= a0 ? '' : donutArcPath(cx, cy, R, r, a0, Math.min(a1, sweepEnd)));
      });
      donutRaf = requestAnimationFrame(tick);
    };
    donutRaf = requestAnimationFrame(tick);
  }
  const heroCard = document.querySelector('.hero-card');
  if (heroCard && heroCard.style.display !== 'none') animateDonut();

  if (vt && !reduced) {
    let lastView = (vt.querySelector('button.on') || {}).dataset ? vt.querySelector('button.on').dataset.v : 'all';
    vt.addEventListener('click', e => {
      const b = e.target.closest('button[data-v]');
      if (!b) return;
      const nextView = b.dataset.v;
      let idx = 0;
      const shown = cards.filter(c => c.style.display !== 'none');
      shown.forEach(c => { c.style.setProperty('--stagger', Math.min(idx++, 5)); c.style.animation = 'none'; });
      void vt.offsetWidth;
      shown.forEach(c => { c.style.animation = ''; });
      if (nextView !== lastView && (nextView === 'all' || nextView === 'overview')) animateDonut();
      lastView = nextView;
    });
  }

  // 5. Hero net worth count-up
  const nwEl = document.getElementById('netWorth');
  if (!reduced && nwEl && typeof NET_WORTH === 'number' && NET_WORTH > 0) {
    const startVal = NET_WORTH * 0.84, tStart = performance.now(), dur = 620;
    const step = now => {
      const p = Math.min(1, (now - tStart) / dur);
      const ease = p >= 1 ? 1 : 1 - Math.pow(2, -10 * p);
      nwEl.textContent = fmt2(startVal + (NET_WORTH - startVal) * ease);
      if (p < 1) requestAnimationFrame(step);
      else nwEl.textContent = fmt2(NET_WORTH);
    };
    requestAnimationFrame(step);
  }

  // 6. Donut <-> Legend bidirectional highlight (delegated so in-place refresh preserves hover)
  if (allocBar && allocLeg) {
    const linkHover = (idx, on) => {
      if (idx < 0) return;
      const svg = allocBar.querySelector('svg');
      const slices = allocBar.querySelectorAll('.donut-slice');
      const items = allocLeg.querySelectorAll('.item');
      if (svg) svg.classList.toggle('has-hi', on);
      if (slices[idx]) slices[idx].classList.toggle('hi', on);
      if (items[idx]) items[idx].classList.toggle('hi', on);
    };
    const clearHover = () => {
      const svg = allocBar.querySelector('svg');
      if (svg) svg.classList.remove('has-hi');
      allocBar.querySelectorAll('.donut-slice.hi').forEach(el => el.classList.remove('hi'));
      allocLeg.querySelectorAll('.item.hi').forEach(el => el.classList.remove('hi'));
    };
    allocBar.addEventListener('mouseover', e => {
      const s = e.target.closest && e.target.closest('.donut-slice');
      if (!s) return;
      const idx = [...allocBar.querySelectorAll('.donut-slice')].indexOf(s);
      clearHover();
      linkHover(idx, true);
    });
    allocBar.addEventListener('mouseout', e => {
      if (e.target.closest && e.target.closest('.donut-slice')) clearHover();
    });
    allocLeg.addEventListener('mouseover', e => {
      const it = e.target.closest && e.target.closest('.item');
      if (!it || it.classList.contains('cash-item')) return;
      const idx = [...allocLeg.querySelectorAll('.item:not(.cash-item)')].indexOf(it);
      clearHover();
      linkHover(idx, true);
    });
    allocLeg.addEventListener('mouseout', e => {
      if (e.target.closest && e.target.closest('.item')) clearHover();
    });
  }

  // 7. SVG line draw-in
  if (!reduced) {
    ['#chart', '#postChart', '#histChart'].forEach(sel => {
      const box = document.querySelector(sel);
      if (!box) return;
      box.querySelectorAll('svg path[stroke-width]').forEach(p => {
        if ((p.getAttribute('stroke-dasharray') || '').length) return;
        try {
          const len = p.getTotalLength();
          if (len > 20) {
            p.style.strokeDasharray = len;
            p.style.strokeDashoffset = len;
            p.classList.add('apple-draw');
          }
        } catch (err) {}
      });
    });
  }
})();
