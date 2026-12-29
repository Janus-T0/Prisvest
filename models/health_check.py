# -*- coding: utf-8 -*-
"""一键全量体检：Python 语法、data.json 不变量、记账不变量、前后端契约、单测与打包一致性。"""
import copy
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
LEDGER = ROOT / "记账"
for p in (MODELS, LEDGER):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import ledger  # noqa: E402
import safeio  # noqa: E402
import serve_dashboard as srv  # noqa: E402


def check_invariants():
    issues = []

    # 1. Python syntax
    with tempfile.TemporaryDirectory() as pyc_dir:
        for folder in (MODELS, LEDGER):
            for p in folder.rglob("*.py"):
                try:
                    cfile = Path(pyc_dir) / (p.stem + ".pyc")
                    py_compile.compile(str(p), cfile=str(cfile), doraise=True)
                except Exception as e:
                    issues.append(f"[PY_SYNTAX] {p.relative_to(ROOT)}: {e}")

    # 2. data.json <-> config.json invariants
    data = safeio.load_json_with_example(ROOT / "data.json")
    cfg = safeio.load_json_with_example(MODELS / "config.json")
    assets = data.get("assets", [])

    for a in assets:
        if a.get("fund_code"):
            if a.get("shares") is not None and a.get("nav") is not None:
                base_cur = safeio.normalize_preferences(cfg)["currency"]
                cur = safeio.normalize_currency(a.get("currency") or safeio.infer_ticker_currency(a.get("fund_code")))
                if cur != base_cur:
                    orig_pend = float(a["orig_pending"]) if a.get("orig_pending") is not None else safeio.convert_amount(float(a.get("pending") or 0), base_cur, cur, cfg)
                    exp_val = round(safeio.convert_amount(float(a.get("shares") or 0) * float(a.get("nav") or 0) + orig_pend, cur, base_cur, cfg), 2)
                else:
                    exp_val = round(float(a.get("shares") or 0) * float(a.get("nav") or 0) + float(a.get("pending") or 0), 2)
                if abs(exp_val - float(a.get("value") or 0)) > 0.02:
                    issues.append(f"[ASSET_VAL] {a['name']}: value={a.get('value')} != {exp_val}")
            if a.get("cost") is not None:
                exp_pnl = round(float(a["value"]) - float(a["cost"]), 2)
                if abs(exp_pnl - float(a.get("hold_pnl") or 0)) > 0.02:
                    issues.append(f"[ASSET_PNL] {a['name']}: hold_pnl={a.get('hold_pnl')} != {exp_pnl}")
            if a.get("pending_orders"):
                sp = round(sum(float(o["amount"]) for o in a["pending_orders"]), 2)
                if abs(sp - float(a.get("pending") or 0)) > 0.01:
                    issues.append(f"[PENDING_ORDERS] {a['name']}: pending={a.get('pending')} != {sp}")

    tot_a = sum(float(a["value"]) for a in assets)
    fi_base = round(sum(float(a["value"]) for a in assets if safeio.asset_category(a) != "cash"))
    nw = round(tot_a - float(data["hero"].get("debt") or 0))
    pend_tot = round(sum(float(a.get("pending") or 0) for a in assets), 2)
    if fi_base != data["hero"]["fi_base"]:
        issues.append(f"[HERO_FI_BASE] {data['hero']['fi_base']} != {fi_base}")
    if nw != data["hero"]["net_worth"]:
        issues.append(f"[HERO_NW] {data['hero']['net_worth']} != {nw}")
    if abs(pend_tot - float(data["hero"].get("pending_total") or 0)) > 0.01:
        issues.append(f"[HERO_PENDING] {data['hero'].get('pending_total')} != {pend_tot}")

    d_copy = copy.deepcopy(data)
    c_copy = copy.deepcopy(cfg)
    safeio.recompute_fi_derived(d_copy, c_copy)
    for fld in ("spend_fi", "fi_target", "fi_target_40", "fi_target_nominal"):
        if d_copy["hero"].get(fld) != data["hero"].get(fld):
            issues.append(f"[FI_DERIVED] hero.{fld}: {data['hero'].get(fld)} != {d_copy['hero'].get(fld)}")
    if d_copy["cashflow"] != data["cashflow"]:
        issues.append("[FI_DERIVED] cashflow mismatch")
    if d_copy["milestones"] != data["milestones"]:
        issues.append("[FI_DERIVED] milestones mismatch")

    sig = data.get("signal", {})
    exp_eqp = safeio.compute_equity_pct(assets, cfg)
    if exp_eqp is not None and exp_eqp != sig.get("equity_pct"):
        issues.append(f"[SIG_EQ_PCT] {sig.get('equity_pct')} != {exp_eqp}")
    sig_copy = copy.deepcopy(sig)
    safeio.format_signal_note(sig_copy)
    if sig_copy.get("note") != sig.get("note"):
        issues.append("[SIG_NOTE] stale signal.note in data.json")

    assets_by_code = {str(a.get("fund_code") or "").strip(): a for a in assets if a.get("fund_code")}
    assets_by_key = {str(a.get("key") or ""): a for a in assets if a.get("key")}
    dca_eq_bd = 0
    for it in data.get("dca", {}).get("items", []):
        matched = assets_by_code.get(str(it.get("fund_code") or "").strip()) or assets_by_key.get(str(it.get("key") or ""))
        cat = safeio.asset_category(matched) if matched else "equity"
        if cat in ("equity", "bond"):
            dca_eq_bd += it["amount"]
    cfg_dca = cfg["monthly"]["base_equity"] + cfg["monthly"]["bond"]
    if dca_eq_bd != cfg_dca:
        issues.append(f"[DCA_SUM] data.json eq+bond dca={dca_eq_bd} != config={cfg_dca}")

    end_age = data["projection"]["end_age"]
    mc = data.get("fi_mc") or {}
    for k in ("age_p25", "age_p50", "age_p75"):
        if mc.get(k) is not None and mc[k] > end_age:
            issues.append(f"[MC_SENTINEL] fi_mc.{k}={mc[k]} > {end_age}")

    if (ROOT / "data.json").exists() and ledger.all_months():
        if ledger.dashboard_cashflow(12) != data.get("cashflow_actual"):
            issues.append("[CF_SYNC] data.json cashflow_actual != ledger.dashboard_cashflow(12)")

    # 3. Ledger invariants
    months = ledger.load_all()
    all_txns = {}
    dup_targets = Counter()
    for m, md in sorted(months.items()):
        refund_cats = {
            t.get("cat") for t in md["transactions"]
            if t.get("type") == "refund" and not t.get("dup_of")
        }
        for c in ledger.summary(m)["categories"]:
            if c["amount"] < 0 and c.get("name") not in refund_cats:
                issues.append(f"[LEDGER_NEG_CAT] {m} {c}")
        for t in md["transactions"]:
            if t["id"] in all_txns:
                issues.append(f"[LEDGER_DUP_ID] {t['id']}")
            all_txns[t["id"]] = (m, t)
            if t.get("dup_of"):
                dup_targets[t["dup_of"]] += 1
                if not ledger.is_bank_platform(t["platform"]):
                    issues.append(f"[LEDGER_NONBANK_DUP] {m} {t['id']} plat={t['platform']}")

    for tid, (m, t) in all_txns.items():
        dof = t.get("dup_of")
        if dof:
            if dof not in all_txns:
                issues.append(f"[LEDGER_BROKEN_DUP] {m} {tid} -> {dof}")
            elif all_txns[dof][1].get("dup_of"):
                issues.append(f"[LEDGER_CHAIN_DUP] {m} {tid} -> {dof}")
    for dof, cnt in dup_targets.items():
        if cnt > 1:
            issues.append(f"[LEDGER_MULTI_DUP] {cnt} txns -> {dof}")

    plat_all = [t for _, t in all_txns.values() if not ledger.is_bank_platform(t["platform"]) and not t.get("dup_of")]
    consumed = set(dup_targets.keys())
    for _, (m, t) in all_txns.items():
        if ledger.is_bank_platform(t["platform"]) and not t.get("dup_of") and t["type"] != "income":
            if ledger._match_bank(t, plat_all, consumed):
                issues.append(f"[LEDGER_MISSED_BANK] {m} {t['date']} {t['raw_cat']} ¥{t['amount']}")
            else:
                d0 = datetime.strptime(t["date"], "%Y-%m-%d")
                for p in plat_all:
                    if p["id"] in consumed or p["type"] == "income":
                        continue
                    if abs(p["amount"] - t["amount"]) <= 0.005 and ledger._pay_is_card(p.get("pay")):
                        if abs((datetime.strptime(p["date"], "%Y-%m-%d") - d0).days) <= 2:
                            issues.append(
                                f"[LEDGER_POTENTIAL_DUP] bank({m} {t['date']} {t['type']}/{t['raw_cat']} ¥{t['amount']}) "
                                f"vs {p['platform']}({p['date']} {p['type']}/{p['raw_cat']})"
                            )

    closed_bases = {
        t["id"].split("_")[0]
        for _, t in all_txns.values()
        if t["platform"] == "支付宝" and t.get("status") == "交易关闭" and t["type"] == "neutral"
    }
    for tid, (m, t) in all_txns.items():
        if t["platform"] != "支付宝" or t.get("dup_of"):
            continue
        b = tid.split("_")[0]
        if b in closed_bases and t["type"] == "refund":
            issues.append(f"[ALIPAY_CLOSED_REF] {m} {tid} ¥{t['amount']}")
        if b not in closed_bases and t.get("status") == "退款成功" and t["type"] == "neutral":
            issues.append(f"[ALIPAY_DROPPED_REF] {m} {tid} ¥{t['amount']}")

    # 4. Frontend <-> Backend DOM/API/JS/Bundle checks
    srv_src = "\n".join(
        (MODELS / fname).read_text(encoding="utf-8")
        for fname in ("serve_dashboard.py", "routes_invest.py", "routes_books.py", "routes_mail.py")
        if (MODELS / fname).exists()
    )
    app_src = (MODELS / "app.py").read_text(encoding="utf-8")
    has_node = shutil.which("node") is not None

    for tpl_name in ("dashboard.template.html", "books.template.html", "welcome.template.html"):
        html = (ROOT / tpl_name).read_text(encoding="utf-8")
        html_ids = set(re.findall(r'\bid=["\']([^"\']+)["\']', html))
        ext_js_paths = [
            ROOT / rel.lstrip("/")
            for rel in re.findall(r'<script\s+src=["\'](/static/[^"\']+)["\']\s*></script>', html)
        ]
        ext_css_paths = [
            ROOT / rel.lstrip("/")
            for rel in re.findall(r'<link\s+[^>]*href=["\'](/static/[^"\']+\.css)["\']', html)
        ]
        inline_js_list = re.findall(r"<script>(.*?)</script>", html, re.S)
        ext_js_list = [p.read_text(encoding="utf-8") for p in ext_js_paths if p.exists()]
        for p in ext_js_paths + ext_css_paths:
            if not p.exists():
                issues.append(f"[STATIC_MISSING] {tpl_name}: {p.relative_to(ROOT)}")
        js = "\n".join(inline_js_list + ext_js_list)
        # welcome.template.html intentionally omits main-app sidebar DOM; check only welcome-local scripts for DOM IDs
        dom_js = "\n".join(
            inline_js_list + [
                p.read_text(encoding="utf-8")
                for p in ext_js_paths
                if p.exists() and (tpl_name != "welcome.template.html" or p.name != "common.js")
            ]
        )
        js_ids = set(re.findall(r"getElementById\(['\"]([^'\"]+)['\"]\)", dom_js)) | set(
            re.findall(r"\$\(['\"]#([A-Za-z0-9_-]+)['\"]\)", dom_js)
        )
        dyn_ids = set(re.findall(r'\bid=["\']([^"\'${}]+)["\']', dom_js)) | set(
            re.findall(r"\.id\s*=\s*['\"]([^'\"]+)['\"]", dom_js)
        )
        for ref_id in sorted(js_ids):
            if ref_id not in (html_ids | dyn_ids):
                issues.append(f"[DOM_MISSING_ID] {tpl_name}: #{ref_id}")
        for ep in set(re.findall(r"fetch\(['\"`](/api/[a-zA-Z0-9_/-]+)", js)):
            if f'"{ep}"' not in srv_src and f"'{ep}'" not in srv_src:
                issues.append(f"[API_MISSING] {tpl_name}: {ep}")
        for fn in set(re.findall(r"pywebview\.api\.([a-zA-Z0-9_]+)", js)):
            if f"def {fn}(" not in app_src:
                issues.append(f"[PYWEBVIEW_API_MISSING] {tpl_name}: {fn}")

        if has_node:
            src_html = srv.render() if tpl_name == "dashboard.template.html" else html
            scripts = re.findall(r"<script>(.*?)</script>", src_html, re.S)
            if scripts:
                with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
                    f.write(scripts[-1])
                    tmp_js = Path(f.name)
                try:
                    r = subprocess.run(["node", "--check", str(tmp_js)], capture_output=True, text=True)
                    if r.returncode != 0:
                        issues.append(f"[JS_SYNTAX] {tpl_name}: {r.stderr.strip()}")
                finally:
                    tmp_js.unlink(missing_ok=True)
            for p in ext_js_paths:
                if p.exists():
                    r = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True)
                    if r.returncode != 0:
                        issues.append(f"[JS_SYNTAX] {p.relative_to(ROOT)}: {r.stderr.strip()}")

    if has_node:
        issues.extend(_check_rendered_ui(data))
        if (ROOT / "welcome.template.html").exists():
            blank_cfg = copy.deepcopy(cfg)
            blank_cfg.setdefault("monthly", {})["base_equity"] = 0
            blank_cfg["monthly"]["bond"] = 0
            blank_data = srv._build_blank_data(datetime.now().strftime("%Y-%m-%d"), blank_cfg)
            safeio.recompute_fi_derived(blank_data, blank_cfg)
            blank_data["rules"] = blank_cfg
            blank_data["rules"]["preferences"] = safeio.normalize_preferences(blank_cfg)
            issues.extend(_check_rendered_ui(blank_data, label="dashboard_blank"))

    bundle_rels = [
        "dashboard.template.html",
        "books.template.html",
        "welcome.template.html",
    ]
    for sub, pat in (("static/js", "*.js"), ("static/css", "*.css")):
        sd = ROOT / sub
        if sd.exists():
            bundle_rels.extend(sorted(f"{sub}/{p.name}" for p in sd.glob(pat)))
    for app_dir in (
        ROOT / "app" / "Prisvest" / "_internal",
        ROOT / "app" / "FinanceBoard" / "_internal",
        ROOT / "dist" / "Prisvest" / "_internal",
    ):
        if app_dir.exists():
            for rel in bundle_rels:
                a, b = ROOT / rel, app_dir / rel
                if a.exists() and not b.exists():
                    issues.append(f"[BUNDLE_MISSING] {rel} missing in {app_dir.relative_to(ROOT)}/{rel}")
                elif a.exists() and b.exists() and a.read_bytes() != b.read_bytes():
                    issues.append(f"[BUNDLE_DRIFT] {rel} != {app_dir.relative_to(ROOT)}/{rel}")

    return issues


def _check_rendered_ui(data, label="default"):
    """用 Node.js DOM 桩实跑渲染后的投资页与记账页，核验关键数值不变量与文案一致性。"""
    issues = []
    ms = ledger.all_months() if label == "default" else []
    books_payload = ledger.range_summary(ms[0], ms[-1]) if ms else None
    if label == "dashboard_blank":
        tpl = (ROOT / "dashboard.template.html").read_text(encoding="utf-8")
        payload = json.dumps(data, ensure_ascii=False, indent=2).replace("<", "\\u003c")
        dash_html = srv._apply_html_prefs(srv._inject_session_token(tpl.replace("__DATA__", payload)), (data.get("rules") or {}).get("preferences"))
    else:
        dash_html = srv.render()
    books_html = (ROOT / "books.template.html").read_text(encoding="utf-8")

    node_script = r"""
const fs = require("fs");
const vm = require("vm");
const strip = s => String(s || "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
const parseMoney = s => {
  const m = String(s || "").replace(/,/g, "").match(/[+\-−]?\d+(?:\.\d+)?/);
  return m ? parseFloat(m[0].replace("−", "-")) : NaN;
};
const errs = [];

function makeDom(extraBtns) {
  const els = new Map();
  function mkEl(id = "") {
    const attrs = {}, classes = new Set(), listeners = {};
    let _innerHTML = "", _textContent = "";
    const el = {
      id, tagName: "DIV", className: "", style: {}, dataset: {},
      clientWidth: 640, checked: false,
      classList: {
        add: c => classes.add(c), remove: c => classes.delete(c),
        toggle: (c, f) => (f === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (f ? classes.add(c) : classes.delete(c))),
        contains: c => classes.has(c),
      },
      setAttribute: (k, v) => { attrs[k] = String(v); }, getAttribute: k => attrs[k] || "",
      removeAttribute: k => { delete attrs[k]; }, hasAttribute: k => Object.prototype.hasOwnProperty.call(attrs, k),
      addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
      dispatchEvent: (ev, data = {}) => { (listeners[ev] || []).forEach(fn => fn(data)); },
      insertAdjacentHTML: (_pos, h) => { _innerHTML = h + _innerHTML; },
      querySelector: sel => sel && sel.startsWith("#") ? getEl(sel.slice(1)) : mkEl("sub"),
      querySelectorAll: sel => (extraBtns && extraBtns(id, sel)) || [],
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 820, height: 470 }),
      appendChild: () => {}, remove: () => {}, replaceWith: () => {},
      get innerHTML() { return _innerHTML; }, set innerHTML(v) { _innerHTML = String(v); },
      get textContent() { return _textContent; }, set textContent(v) { _textContent = String(v); },
      value: "", hidden: false, disabled: false, focus: () => {}, closest: () => null,
      parentElement: { getBoundingClientRect: () => ({ width: 820, height: 300 }) },
    };
    return el;
  }
  const getEl = id => (els.has(id) || els.set(id, mkEl(id)), els.get(id));
  return { els, mkEl, getEl };
}

(async () => {
  // 1. Dashboard rendered checks
  try {
    const path = require("path");
    const dashHtml = fs.readFileSync(process.env.HC_DASH, "utf-8");
    const rootDir = process.env.HC_ROOT || path.dirname(process.env.HC_BOOKS || "");
    const dashScripts = [];
    const reDashScript = /<script(?:\s+src=["'](\/static\/[^"']+)["'])?\s*>([\s\S]*?)<\/script>/g;
    let dm;
    while ((dm = reDashScript.exec(dashHtml)) !== null) {
      if (dm[1]) {
        const fp = path.join(rootDir, dm[1].replace(/^\//, ""));
        if (fs.existsSync(fp)) dashScripts.push(fs.readFileSync(fp, "utf-8"));
      } else if (dm[2] && dm[2].trim()) {
        dashScripts.push(dm[2]);
      }
    }
    const data = JSON.parse(fs.readFileSync(process.env.HC_DATA, "utf-8"));
    let btnA, btnB;
    const { els, mkEl, getEl } = makeDom((id, sel) => id === "sankeyTabs" && sel === "button" ? [btnA, btnB] : []);
    btnA = mkEl("btnA"); btnA.dataset = { m: "actual" };
    btnB = mkEl("btnB"); btnB.dataset = { m: "budget" };
    const sb = {
      console, Math, Date, Number, String, Boolean, Array, Object, JSON, Map, Set, RegExp, Error,
      parseFloat, parseInt, isNaN, isFinite, encodeURIComponent, decodeURIComponent,
      setTimeout: () => 0, clearTimeout: () => {}, requestAnimationFrame: () => 0, addEventListener: () => {},
      fetch: () => Promise.resolve({ ok: true, json: () => Promise.resolve({}) }),
      localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
      sessionStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
      navigator: { clipboard: { writeText: () => Promise.resolve() } },
      document: {
        documentElement: mkEl("html"), body: mkEl("body"), activeElement: { tagName: "BODY" },
        getElementById: id => getEl(id),
        querySelector: sel => sel && sel.startsWith("#") ? getEl(sel.slice(1)) : mkEl("q"),
        querySelectorAll: () => [], createElement: tag => mkEl(tag), createElementNS: (_ns, tag) => mkEl(tag),
        addEventListener: () => {},
      },
      window: null, matchMedia: () => ({ matches: false, addEventListener: () => {} }),
    };
    sb.window = sb; sb.location = { href: "http://127.0.0.1:8765/", search: "", pathname: "/" };
    const ctx = vm.createContext(sb);
    for (const code of dashScripts) vm.runInContext(code, ctx);

    for (const [id, el] of els.entries()) {
      const txt = strip(el.textContent || el.innerHTML);
      if (/\b(?:NaN|undefined|Infinity)\b/.test(txt) || /\bnull%/.test(txt)) errs.push(`dashboard #${id} contains NaN/undefined/Infinity/null%`);
    }
    const endAge = (data.projection && data.projection.end_age) || 55;
    const scenTxt = strip(getEl("scenarios").innerHTML);
    if (endAge > 55 && scenTxt.includes("55+")) errs.push(`dashboard #scenarios hardcoded 55+ when end_age=${endAge}`);

    const ca = data.cashflow_actual;
    if (ca && ca.income_total >= ca.expense_total) {
      const sn = getEl("sankeyNote").textContent;
      if (sn.includes("月均超支")) errs.push(`dashboard #sankeyNote falsely says 月均超支: ${sn}`);
      if ((ca.inv_net_total || 0) > 0 && !/投资净买入|Net Invested/i.test(getEl("sankey").innerHTML)) {
        errs.push("dashboard #sankey missing 投资净买入 / Net Invested");
      }
    }
    if ((data.hero && data.hero.debt || 0) > 0 && !/扣负债净覆盖|Net coverage/i.test(getEl("allocLegend").innerHTML)) {
      errs.push("dashboard #allocLegend missing 扣负债净覆盖 / Net coverage when debt > 0");
    }
    btnB.dispatchEvent("click");
    if (/\b(?:NaN|undefined|Infinity)\b/.test(getEl("sankey").innerHTML)) {
      errs.push("dashboard budget #sankey contains NaN/undefined");
    }
  } catch (e) {
    errs.push("dashboard render exception: " + e.message);
  }

  // 2. Books rendered checks (range mode)
  if (process.env.HC_BOOKS_DATA) {
    try {
      const path = require("path");
      const booksHtml = fs.readFileSync(process.env.HC_BOOKS, "utf-8");
      if (/\bonclick\s*=/i.test(booksHtml)) errs.push("books.template.html contains inline onclick handler");
      const rootDir = path.dirname(process.env.HC_BOOKS);
      const scriptBlocks = [];
      const reScript = /<script(?:\s+src=["'](\/static\/[^"']+)["'])?\s*>([\s\S]*?)<\/script>/g;
      let sm;
      while ((sm = reScript.exec(booksHtml)) !== null) {
        if (sm[1]) {
          const fp = path.join(rootDir, sm[1].replace(/^\//, ""));
          if (fs.existsSync(fp)) scriptBlocks.push(fs.readFileSync(fp, "utf-8"));
        } else if (sm[2] && sm[2].trim()) {
          scriptBlocks.push(sm[2]);
        }
      }
      const payload = JSON.parse(fs.readFileSync(process.env.HC_BOOKS_DATA, "utf-8"));
      const { els, mkEl, getEl } = makeDom();
      getEl("typeFilter").value = "spend";
      getEl("sortSel").value = "time_desc";
      const sb = {
        console, Math, Date, Number, String, Boolean, Array, Object, JSON, Map, Set, RegExp, Error,
        parseFloat, parseInt, isNaN, isFinite, encodeURIComponent, decodeURIComponent,
        setTimeout: () => 0, clearTimeout: () => {}, requestAnimationFrame: () => 0, addEventListener: () => {},
        fetch: () => Promise.resolve({ ok: true, json: () => Promise.resolve(payload) }),
        localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
        sessionStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
        document: {
          documentElement: mkEl("html"), body: mkEl("body"), activeElement: { tagName: "BODY" },
          getElementById: id => getEl(id),
          querySelector: sel => sel && sel.startsWith("#") ? getEl(sel.slice(1)) : mkEl("q"),
          querySelectorAll: () => [], createElement: tag => mkEl(tag), createElementNS: (_ns, tag) => mkEl(tag),
          addEventListener: () => {},
        },
        window: null, matchMedia: () => ({ matches: false, addEventListener: () => {} }),
      };
      sb.window = sb; sb.location = { href: "http://127.0.0.1:8765/books", search: "", pathname: "/books" };
      const ctx = vm.createContext(sb);
      for (const code of scriptBlocks) vm.runInContext(code, ctx);
      await new Promise(r => setImmediate(r));
      await new Promise(r => setImmediate(r));

      for (const id of ["kIncome", "kExpense", "kBalance", "kDaily", "kExpenseSub", "kDailySub", "listInfo", "trendTable"]) {
        const txt = strip(getEl(id).textContent || getEl(id).innerHTML);
        if (/\b(?:NaN|undefined|Infinity)\b/.test(txt)) errs.push(`books #${id} contains NaN/undefined/Infinity`);
      }
      const t = payload.totals || {};
      if (payload.is_range && (t.reimbursement || 0) > 0 && (t.expense_net_reimb || 0) > 0) {
        const inc = parseMoney(getEl("kIncome").textContent);
        const exp = parseMoney(getEl("kExpense").textContent);
        const bal = parseMoney(getEl("kBalance").textContent);
        if (isNaN(inc) || isNaN(exp) || isNaN(bal) || Math.abs((inc - exp) - bal) > 2) {
          errs.push(`books range KPI mismatch: inc=${inc} exp=${exp} bal=${bal}`);
        }
        getEl("typeFilter").value = "income";
        getEl("typeFilter").dispatchEvent("input");
        const li = strip(getEl("listInfo").innerHTML);
        if (!li.includes("差旅报销")) errs.push(`books #listInfo missing 差旅报销 split: ${li}`);
      }
      // Bulk selection must prune on filter change and clear on reload
      vm.runInContext(`state.selected.set("2099-01|fake", { month: "2099-01", id: "fake", amount: 10 });`, ctx);
      getEl("typeFilter").dispatchEvent("input");
      if (vm.runInContext("state.selected.size", ctx) !== 0) {
        errs.push("books state.selected not pruned on typeFilter change");
      }
      vm.runInContext(`state.selected.set("2099-01|fake2", { month: "2099-01", id: "fake2", amount: 20 });`, ctx);
      await vm.runInContext(`load("2026-12")`, ctx);
      if (vm.runInContext("state.selected.size", ctx) !== 0) {
        errs.push("books state.selected not cleared on load()");
      }
    } catch (e) {
      errs.push("books render exception: " + e.message);
    }
  }

  // 3. Welcome wizard upload report & password prompt contract check
  if (process.env.HC_WELCOME && fs.existsSync(process.env.HC_WELCOME)) {
    try {
      const path = require("path");
      const wlHtml = fs.readFileSync(process.env.HC_WELCOME, "utf-8");
      const rootDir = path.dirname(process.env.HC_WELCOME);
      const wlScripts = [];
      const reScript = /<script(?:\s+src=["'](\/static\/[^"']+)["'])?\s*>([\s\S]*?)<\/script>/g;
      let sm;
      while ((sm = reScript.exec(wlHtml)) !== null) {
        if (sm[1]) {
          const fp = path.join(rootDir, sm[1].replace(/^\//, ""));
          if (fs.existsSync(fp)) wlScripts.push(fs.readFileSync(fp, "utf-8"));
        } else if (sm[2] && sm[2].trim()) {
          wlScripts.push(sm[2]);
        }
      }
      const { mkEl, getEl } = makeDom();
      const mockImportResp = {
        ok: true, added: 0, dup: 2,
        files: [{ name: "bad.csv", error: "无法识别格式" }],
        need_password_files: [{ path: "p", name: "enc.zip", wrong_password: true, error: "密码错误" }],
      };
      const sb = {
        console, Math, Date, Number, String, Boolean, Array, Object, JSON, Map, Set, RegExp, Error,
        parseFloat, parseInt, isNaN, isFinite, encodeURIComponent, decodeURIComponent,
        setTimeout: () => 0, clearTimeout: () => {}, requestAnimationFrame: () => 0, addEventListener: () => {},
        FileReader: class {
          readAsDataURL() { this.result = "data:text/csv;base64,YQ=="; if (this.onload) this.onload(); }
        },
        fetch: url => Promise.resolve({
          ok: true,
          json: () => Promise.resolve(String(url).includes("import_upload") ? mockImportResp : { ok: true }),
        }),
        localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
        sessionStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
        document: {
          documentElement: mkEl("html"), body: mkEl("body"), activeElement: { tagName: "BODY" },
          getElementById: id => getEl(id),
          querySelector: sel => sel && sel.startsWith("#") ? getEl(sel.slice(1)) : mkEl("q"),
          querySelectorAll: () => [], createElement: tag => mkEl(tag), createElementNS: (_ns, tag) => mkEl(tag),
          addEventListener: () => {},
        },
        window: null, matchMedia: () => ({ matches: false, addEventListener: () => {} }),
      };
      sb.window = sb; sb.location = { href: "http://127.0.0.1:8765/", search: "", pathname: "/" };
      const ctx = vm.createContext(sb);
      for (const code of wlScripts) vm.runInContext(code, ctx);
      getEl("wlBillFile").files = [{ name: "bad.csv" }];
      getEl("wlBillFile").dispatchEvent("change");
      await new Promise(r => setImmediate(r));
      await new Promise(r => setImmediate(r));
      const resTxt = getEl("wlBillResult").textContent || "";
      if (!resTxt.includes("重复跳过 2 笔")) errs.push(`welcome #wlBillResult missing dup count: ${resTxt}`);
      if (!resTxt.includes("无法识别格式")) errs.push(`welcome #wlBillResult missing file error: ${resTxt}`);
      const pwHtml = getEl("wlBillPwBox").innerHTML || "";
      if (!pwHtml.includes("密码错误")) errs.push(`welcome #wlBillPwBox missing wrong_password error: ${pwHtml}`);
      // Explicit <option value> guard so English translations never corrupt ledger filters/bulk updates
      const bkHtml = fs.readFileSync(process.env.HC_BOOKS, "utf-8");
      const platSel = (bkHtml.match(/<select[^>]+id=["']platFilter["'][^>]*>[\s\S]*?<\/select>/i) || [""])[0];
      if (/<option>/.test(platSel)) errs.push("books.template.html #platFilter contains <option> without value attribute");
      const bkTableJs = fs.readFileSync(path.join(rootDir, "static", "js", "books_table.js"), "utf-8");
      if (/bc\.innerHTML\s*=[\s\S]{0,120}<option>/.test(bkTableJs)) errs.push("books_table.js #bulkCat contains <option> without value attribute");
      // i18n critical regression checks
      const i18nSrc = fs.readFileSync(path.join(rootDir, "static", "js", "i18n.js"), "utf-8");
      const iSb = {
        console,
        navigator: { language: "en-US" },
        localStorage: { getItem: () => "en", setItem: () => {} },
        document: { readyState: "complete", documentElement: { getAttribute: () => "en", setAttribute: () => {} }, body: null, addEventListener: () => {} },
      };
      iSb.window = iSb;
      vm.runInNewContext(i18nSrc, iSb);
      if (iSb.tr("1.5万") !== "15K") errs.push(`i18n tr("1.5万") = ${iSb.tr("1.5万")}, expected 15K`);
      if (iSb.tr("+ 备注") !== "+ Note") errs.push(`i18n tr("+ 备注") = ${iSb.tr("+ 备注")}, expected + Note`);
    } catch (e) {
      errs.push("welcome render exception: " + e.message);
    }
  }

  console.log(JSON.stringify(errs));
})();
"""
    tmps = []
    try:
        def _write_tmp(content, suffix):
            f = tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False, encoding="utf-8")
            f.write(content)
            f.close()
            p = Path(f.name)
            tmps.append(p)
            return str(p)

        env = os.environ.copy()
        env["HC_ROOT"] = str(ROOT)
        env["HC_DASH"] = _write_tmp(dash_html, ".html")
        env["HC_DATA"] = _write_tmp(json.dumps(data, ensure_ascii=False), ".json")
        env["HC_BOOKS"] = str(ROOT / "books.template.html")
        env["HC_WELCOME"] = str(ROOT / "welcome.template.html")
        if books_payload is not None:
            env["HC_BOOKS_DATA"] = _write_tmp(json.dumps(books_payload, ensure_ascii=False), ".json")
        else:
            env.pop("HC_BOOKS_DATA", None)
        r = subprocess.run(["node", "-"], input=node_script, capture_output=True, text=True, encoding="utf-8", env=env, timeout=20)
        if r.returncode != 0:
            issues.append(f"[UI_SEMANTIC] node runner failed: {(r.stderr or r.stdout).strip()[:300]}")
        else:
            for msg in json.loads(r.stdout.strip() or "[]"):
                issues.append(f"[UI_SEMANTIC] {msg}")
    except Exception as e:
        issues.append(f"[UI_SEMANTIC] {e}")
    finally:
        for p in tmps:
            p.unlink(missing_ok=True)
    return issues


def _project_venv_python():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    p = Path(local) / "FinanceModel" / "venv" / "Scripts" / "python.exe"
    return p if p.exists() else None


def run_tests():
    ok_all = True
    venv_py = _project_venv_python()
    use_venv = False
    if venv_py is not None:
        try:
            import pandas  # noqa: F401
        except ImportError:
            use_venv = Path(sys.executable).resolve() != venv_py.resolve()

    for name, test_dir in (("models", MODELS / "tests"), ("记账", LEDGER / "tests")):
        print(f"=== unittest: {name} ===")
        if use_venv:
            r = subprocess.run(
                [str(venv_py), "-m", "unittest", "discover", "-s", str(test_dir)],
                cwd=str(ROOT),
            )
            if r.returncode != 0:
                ok_all = False
        else:
            suite = unittest.defaultTestLoader.discover(str(test_dir))
            res = unittest.TextTestRunner(verbosity=1).run(suite)
            if not res.wasSuccessful():
                ok_all = False
    return ok_all


def main():
    issues = check_invariants()
    print(f"=== invariants: {len(issues)} issue(s) ===")
    for x in issues:
        print(" ", x)
    tests_ok = True if "--no-tests" in sys.argv else run_tests()
    if issues or not tests_ok:
        sys.exit(1)
    print("HEALTH_CHECK_OK")


if __name__ == "__main__":
    main()
