# -*- coding: utf-8 -*-
"""核心财务逻辑离线单测：不联网，全部用 mock 净值。"""
import copy
import datetime
import sys
import unittest
from pathlib import Path

import pandas as pd

MODELS = Path(__file__).resolve().parent.parent
if str(MODELS) not in sys.path:
    sys.path.insert(0, str(MODELS))

import market_data as md  # noqa: E402
import update_market as um  # noqa: E402


def fund(name, key, code, shares, nav, cost, pending=0, **extra):
    a = {
        "name": name,
        "key": key,
        "fund_code": code,
        "shares": shares,
        "nav": nav,
        "nav_date": "2026-12-04",
        "nav_index": 4000.0,
        "cost": cost,
        "pending": pending,
        "value": round(shares * nav + pending, 2),
        "index": "sh000300",
    }
    a.update(extra)
    return a


class FinanceCoreTest(unittest.TestCase):
    def setUp(self):
        import json
        import tempfile
        import serve_dashboard as _srv
        self._old_um_cfg = copy.deepcopy(um.CFG)
        self._old_srv_cfg = _srv.CFG
        self._srv = _srv
        self._iso_td = tempfile.TemporaryDirectory()
        iso_cfg = Path(self._iso_td.name) / "config.json"
        iso_cfg.write_text((MODELS / "config.example.json").read_text(encoding="utf-8"), encoding="utf-8")
        _srv.CFG = iso_cfg
        um.CFG = json.loads(iso_cfg.read_text(encoding="utf-8"))
        try:
            import ledger as _lg
            self._old_lg_base = _lg.BASE
            self._old_lg_fx_cache = dict(_lg._FX_CFG_CACHE)
            _lg.BASE = Path(self._iso_td.name) / "记账"
            _lg._FX_CFG_CACHE = {"key": None, "value": ("CNY", {})}
            self._lg = _lg
        except Exception:
            self._lg = None

    def tearDown(self):
        um.CFG = self._old_um_cfg
        self._srv.CFG = self._old_srv_cfg
        if self._lg is not None:
            self._lg.BASE = self._old_lg_base
            self._lg._FX_CFG_CACHE = self._old_lg_fx_cache
        self._iso_td.cleanup()

    def test_settle_pending_uses_order_nav_and_keeps_cost(self):
        data = {"assets": [fund("沪深300", "hs300", "110020", 1000, 1.66, 2000,
                                pending=900, pending_until="2026-12-08")]}
        old_nav, old_prev = um.nav_since, um.prev_trading_day
        um.nav_since = lambda code, day: (1.65, datetime.date(2026, 12, 7))
        um.prev_trading_day = lambda a, d: "2026-12-07"
        try:
            out = um.settle_pending(data, today=datetime.date(2026, 12, 8))
        finally:
            um.nav_since, um.prev_trading_day = old_nav, old_prev
        a = data["assets"][0]
        self.assertAlmostEqual(a["shares"], 1000 + round(900 / 1.001 / 1.65, 2), places=4)
        self.assertEqual(a["cost"], 2000)          # 在途本金已含在 cost，不重复加
        self.assertEqual(a["pending"], 0)
        self.assertNotIn("pending_until", a)
        self.assertEqual(out[0][0], "沪深300")

    def test_apply_dca_ignores_signal_and_is_idempotent(self):
        data = {
            "assets": [
                fund("沪深300", "hs300", "110020", 1000, 1.66, 2000),
                fund("中证红利", "dividend", "009051", 500, 1.20, 600),
            ],
            "dca": {
                "day": 27, "start": "2026-12-27",
                "items": [
                    {"name": "沪深300", "amount": 2450, "fund_code": "110020"},
                    {"name": "中证红利", "amount": 1050, "fund_code": "009051"},
                ],
            },
            "signal": {"hs300_amt": 4900, "div_amt": 0, "exit_on": True},
        }
        old = um.nav_since
        um.nav_since = lambda code, day: (1.5, datetime.date(2026, 12, 28))
        try:
            first = um.apply_dca(data, today=datetime.date(2026, 12, 28))
            second = um.apply_dca(data, today=datetime.date(2026, 12, 29))
        finally:
            um.nav_since = old
        self.assertEqual(len(first), 2)
        self.assertEqual(second, [])
        hs = data["assets"][0]
        self.assertAlmostEqual(hs["shares"], 1000 + round(2450 / 1.001 / 1.5, 2), places=4)
        self.assertAlmostEqual(hs["cost"], 4450, places=2)
        self.assertEqual(hs["last_dca_month"], "2026-12")
        self.assertNotIn("dca_check_note", hs)

    def test_update_signal_uses_base_target_and_strips_legacy_l4(self):
        data = {"signal": {"exit_on": True, "l4_as_of": "2026-11-20", "l4_pct": 85.0, "l4_guard_blocked": True}}
        market = {
            "updated": "2026-12-20 21:00",
            "groups": [{"title": "A股", "rows": [{"name": "沪深300", "code": "sh000300", "pe": 15.0, "pct": 85.0}]}],
        }
        base_r = int(um.CFG["targets"]["equity_ratio"] * 100 + 0.5)
        um.update_signal(data, market, today=datetime.date(2026, 12, 20))
        self.assertEqual(data["signal"]["target_pct"], base_r)
        self.assertEqual(data["signal"]["hs300_pe"], 15.0)
        self.assertEqual(data["signal"]["hs300_pct"], 85.0)
        for k in ("exit_on", "l4_as_of", "l4_pct", "l4_guard_blocked"):
            self.assertNotIn(k, data["signal"])

    def test_decision_signal_uses_20th_anchor(self):
        idx = pd.bdate_range("2015-01-01", "2026-12-31")
        pe = pd.Series(range(len(idx)), index=idx, dtype=float)
        s = um.decision_signal(pe, day=20, today="2026-12-07")
        self.assertEqual(s["as_of"], "2026-11-20")
        s2 = um.decision_signal(pe, day=20, today="2026-12-21")
        self.assertEqual(s2["as_of"], "2026-12-18")  # 12-20 是周日

    def test_compute_values(self):
        data = {
            "assets": [
                fund("沪深300", "hs300", "110020", 1000, 1.66, 1600, pending=500),
                fund("债券基金", "bond", "013579", 1000, 1.20, 1200),
                {"name": "现金/余额宝", "key": "cash", "value": 100, "cost": None},
            ]
        }
        states = {
            # 沪深300 已出 12-08 净值：1000 × 0.04 = 40
            "hs300": (1.70, 1.66, "2026-12-08", "2026-12-07"),
            # 债券只到 12-07：10 不应计入 12-08 的 daily_pnl
            "bond": (1.21, 1.20, "2026-12-07", "2026-12-04"),
        }
        old = um.nav_index_for
        um.nav_index_for = lambda a, d: 4000.0
        try:
            out = um.compute_values(data, states, {"sh000300": 4200.0})
        finally:
            um.nav_index_for = old
        a = data["assets"][0]
        self.assertAlmostEqual(a["value"], 1000 * 1.70 + 500, places=2)
        self.assertAlmostEqual(a["est_value"], 1000 * 1.70 * 4200 / 4000 + 500, places=2)
        self.assertEqual(out["pnl"], 40.0)              # 只加总 12-08
        self.assertEqual(out["date"], "2026-12-08")
        self.assertEqual(
            out["pending"], [{"name": "债券基金", "nav_date": "2026-12-07"}]
        )
        self.assertAlmostEqual(data["assets"][1]["yesterday_pnl"], 10.0, places=2)
        self.assertEqual(data["assets"][2]["est_value"], 100)

    def test_shared_math_helpers(self):
        self.assertAlmostEqual(md.pct_of([1, 2, 3], 2), 100 / 3, places=4)
        self.assertEqual(md.k_multiple(15, [(20, 2.0), (40, 1.0)]), 2.0)
        self.assertEqual(md.k_multiple(None, [(20, 2.0)]), 1.0)
        r = md.irr([(datetime.date(2020, 1, 1), -1000),
                    (datetime.date(2021, 1, 1), 1100)])
        self.assertAlmostEqual(r, 0.1, places=2)

    def test_update_signal_note_fixed_dca(self):
        data = {"signal": {"equity_pct": 74.0, "target_pct": 80}}
        um.update_signal_note(data)
        self.assertIn("固定金额定投", data["signal"]["note"])
        self.assertIn("权益低配 6.0pp", data["signal"]["note"])
        data["signal"]["equity_pct"] = 86.0
        um.update_signal_note(data)
        self.assertIn("权益超配 6.0pp", data["signal"]["note"])

    def test_backtest_exit_sell_no_double_fee_or_negative_shares(self):
        import backtest_exit as be
        hs_s, dv_s, bond = be.apply_sell(100.0, 50.0, 0.0, 1500.0, 10.0, 10.0, fee_sell=0.005)
        self.assertEqual(hs_s, 0.0)
        self.assertEqual(dv_s, 0.0)
        self.assertAlmostEqual(bond, 1500.0 * 0.995, places=6)

    def test_settle_pending_fee_rate_and_first_day_pnl_matches_alipay(self):
        data = {
            "assets": [
                fund("沪深300", "hs300", "110020", 6464.0919, 1.6576, 20203.0,
                     pending=9003.0, pending_until="2026-12-08", fee_rate=0.0012),
                fund("中证红利", "dividend", "009051", 0.0, 1.2279, 8547.0,
                     pending=8547.0, pending_until="2026-12-08", fee_rate=0.0006, index="sh000922"),
            ]
        }
        old_nav, old_prev = um.nav_since, um.prev_trading_day
        um.nav_since = lambda code, day: (1.6576 if code == "110020" else 1.2279, datetime.date(2026, 12, 7))
        um.prev_trading_day = lambda a, d: "2026-12-07"
        try:
            um.settle_pending(data, today=datetime.date(2026, 12, 8))
        finally:
            um.nav_since, um.prev_trading_day = old_nav, old_prev

        states_1208 = {
            "hs300": (1.6657, 1.6576, "2026-12-08", "2026-12-07"),
            "dividend": (1.2349, 1.2279, "2026-12-08", "2026-12-07"),
        }
        old_idx = um.nav_index_for
        um.nav_index_for = lambda a, d: 4000.0
        try:
            out = um.compute_values(data, states_1208, {})
        finally:
            um.nav_index_for = old_idx

        hs, dv = data["assets"][0], data["assets"][1]
        self.assertAlmostEqual(hs["value"], 19803.39, places=2)
        self.assertAlmostEqual(hs["yesterday_pnl"], 85.52, places=2)
        self.assertAlmostEqual(hs["value"] - hs["cost"], -399.61, places=2)
        self.assertAlmostEqual(dv["value"], 8590.57, places=2)
        self.assertAlmostEqual(dv["yesterday_pnl"], 43.57, places=2)
        self.assertAlmostEqual(out["pnl"], 129.08, places=2)
        self.assertEqual(len(hs["lots"]), 1)

        states_1209 = {
            "hs300": (1.6700, 1.6657, "2026-12-09", "2026-12-08"),
            "dividend": (1.2400, 1.2349, "2026-12-09", "2026-12-08"),
        }
        um.nav_index_for = lambda a, d: 4000.0
        try:
            um.compute_values(data, states_1209, {})
        finally:
            um.nav_index_for = old_idx
        self.assertNotIn("lots", data["assets"][0])

    def test_next_confirm_date_before_and_after_1500(self):
        import serve_dashboard as srv
        od1, ud1 = srv._next_confirm_date("2026-12-08 14:30")
        self.assertEqual(od1, "2026-12-08")
        self.assertEqual(ud1, "2026-12-09")
        od2, ud2 = srv._next_confirm_date("2026-12-04 17:00")  # 周五 17:00 -> 周一申购，周二起计
        self.assertEqual(od2, "2026-12-07")
        self.assertEqual(ud2, "2026-12-08")

    def test_calibrate_balances_trade_and_reconcile(self):
        import json
        import tempfile
        import serve_dashboard as srv
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "data.json"
            p.write_text(json.dumps({
                "hero": {"debt": 2000, "fi_base": 1000, "net_worth": 0},
                "assets": [
                    {"name": "沪深300", "key": "hs300", "fund_code": "110020", "shares": 1000.0, "nav": 1.5, "value": 1500.0, "cost": 1400.0, "pending": 0},
                    {"name": "现金/余额宝", "key": "cash", "value": 500.0, "est_value": 500.0},
                ],
                "projection": {"balance": 1500},
                "signal": {},
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_data = srv.DATA
            srv.DATA = p
            try:
                r1 = srv.calibrate({"mode": "balances", "cash": 2000, "debt": 1000})
                self.assertEqual(r1["hero"]["net_worth"], 2500)
                r2 = srv.calibrate({"mode": "trade", "fund_code": "110020", "action": "buy", "amount": 500, "order_time": "2026-12-08 14:00"})
                self.assertEqual(r2["hero"]["pending_total"], 500.0)
                r3 = srv.calibrate({"mode": "reconcile", "fund_code": "110020", "shares": 1200.0, "cost": 1800.0})
                self.assertEqual(r3["hero"]["fi_base"], 2300)
            finally:
                srv.DATA = old_data

    def test_cape_guardrail_detects_earnings_collapse(self):
        idx = pd.bdate_range("2015-01-01", periods=1000)
        close = pd.Series([4500.0] * 999 + [3200.0], index=idx)
        pe = pd.Series([15.0] * 999 + [25.0], index=idx)  # 价格跌而盈利骤降推高 TTM PE
        df = pd.DataFrame({"close": close, "pe": pe})
        cg = md.cape_guardrail(df, window=2430, smooth_days=750)
        self.assertIsNotNone(cg)
        self.assertTrue(cg["warn"])

    def test_bootstrap_reproducible_and_monotonic(self):
        import backtest_combined as bc
        idx = pd.bdate_range("2010-01-01", "2020-12-31")
        hs = pd.DataFrame({"close": pd.Series(range(1000, 1000 + len(idx)), index=idx, dtype=float)})
        dv = pd.DataFrame({"close": pd.Series(range(1000, 1000 + len(idx)), index=idx, dtype=float)})
        mc1 = bc.compute_fi_bootstrap(hs, dv, 40000, 50000, 1379450, n_sim=50, seed=42, eq_ratio=0.7)
        mc2 = bc.compute_fi_bootstrap(hs, dv, 40000, 50000, 1379450, n_sim=50, seed=42, eq_ratio=0.7)
        self.assertEqual(mc1, mc2)
        for a, b, c in zip(mc1["p25"], mc1["p50"], mc1["p75"]):
            self.assertLessEqual(a, b)
            self.assertLessEqual(b, c)
        self.assertTrue(0 <= mc1["survival_40"] <= 100)
        self.assertEqual(mc1["ret_weights"], "60/40")
        self.assertIn("survival_35_glide", mc1)
        self.assertIn("survival_40_dyn_glide", mc1)
        self.assertIn("survival_35_glide", mc1["full"])
        self.assertIn("full", mc1)
        self.assertEqual(mc1["block_months"], 24)
        self.assertIn("2009+", mc1["basis"])

        # 2009+ cutoff excludes 2006-2008 extreme boom/crash from primary regime
        idx_long = pd.bdate_range("2005-01-01", "2015-12-31")
        rets = [1.003 if d < pd.Timestamp("2008-01-01") else 0.995 if d < pd.Timestamp("2009-01-01") else 1.00025
                for d in idx_long]
        s_long = pd.DataFrame({"close": pd.Series(rets, index=idx_long).cumprod() * 1000.0})
        mc_split = bc.compute_fi_bootstrap(s_long, s_long, 40000, 50000, 1761029, n_sim=30, seed=42)
        self.assertNotEqual(mc_split["p50"], [])
        self.assertNotEqual(mc_split["p50"][-1], mc_split["full"]["survival_35"])
        self.assertNotEqual(mc_split["survival_35"], mc_split["full"]["survival_35"])

        # Flat/zero-return series must fail fixed real spending survival (< 100%)
        idx_flat = pd.bdate_range("2010-01-01", "2015-12-31")
        flat = pd.DataFrame({"close": pd.Series([1000.0] * len(idx_flat), index=idx_flat)})
        mc_flat = bc.compute_fi_bootstrap(flat, flat, 40000, 50000, 1761029, n_sim=20, seed=42)
        self.assertLess(mc_flat["survival_35"], 100.0)

    def test_recompute_fi_derived_uses_actual_12m_baseline(self):
        import safeio
        data = {
            "hero": {"fi_base": 40000},
            "projection": {"start_age": 23, "end_age": 55},
            "cashflow_actual": {
                "months": 12,
                "annualized_salary": 100000.0,
                "annualized_expense": 60000.0,
                "reimbursement_total": 30000.0,
            },
        }
        cfg = {
            "fi": {
                "baseline_mode": "actual_12m",
                "annual_income": 120000,
                "base_spend": 50000,
                "medical_annual": 6000,
                "inflation": 0.025,
                "primary_wr": 0.035,
                "dynamic_wr": 0.04,
                "real_return_rate": 0.036,
                "repay_2027": 4000,
            },
            "post_fi": {"switch_age": 60, "end_age": 85},
            "scenario_nominal_rates": [0.06],
        }
        safeio.recompute_fi_derived(data, cfg)
        self.assertEqual(data["cashflow"]["source"], "actual_12m")
        self.assertEqual(data["cashflow"]["income"], 100000)
        self.assertEqual(data["cashflow"]["spend"], 60000)
        self.assertEqual(data["cashflow"]["save"], 40000)
        self.assertEqual(data["hero"]["spend_fi"], 66000)
        self.assertEqual(data["cashflow"]["reimbursement"], 30000.0)

        data["cashflow_actual"]["months"] = 3
        safeio.recompute_fi_derived(data, cfg)
        self.assertEqual(data["cashflow"]["source"], "budget")
        self.assertEqual(data["cashflow"]["income"], 120000)

    def test_sp500_window_includes_all_otc_and_etf_lists(self):
        res = um.evaluate_sp500_window(
            [
                {"code": "050025", "name": "博时", "status": "暂停申购", "limit": 0},
                {"code": "017641", "name": "摩根", "status": "限大额", "limit": 10},
            ],
            [
                {"code": "513650", "name": "南方", "price": 1.9, "nav": 1.7, "premium_pct": 11.76},
                {"code": "513500", "name": "博时", "price": 1.8, "nav": 1.7, "premium_pct": 5.88},
            ],
        )
        self.assertEqual(len(res["otc_all"]), 2)
        self.assertEqual(res["otc_all"][0]["code"], "017641")
        self.assertEqual(res["etf_all"][0]["code"], "513500")

    def test_sp500_window_paused_vs_open(self):
        otc = [
            {"code": "017028", "name": "国泰标普500联接A", "status": "暂停申购", "limit": 10000.0},
            {"code": "017641", "name": "摩根标普500A", "status": "限大额", "limit": 10.0},
        ]
        etf = [
            {"code": "513500", "name": "博时标普500ETF", "premium_pct": 8.68},
            {"code": "513650", "name": "南方标普500ETF", "premium_pct": 6.56},
        ]
        closed = um.evaluate_sp500_window(otc, etf, min_daily=300, max_premium_pct=1.0)
        self.assertFalse(closed["open"])
        self.assertEqual(closed["otc_hits"], [])
        self.assertEqual(closed["etf_hits"], [])
        self.assertEqual(closed["best_otc"]["code"], "017641")
        self.assertEqual(closed["best_etf"]["code"], "513650")

        otc_open = otc + [{"code": "050025", "name": "博时标普500联接A", "status": "限大额", "limit": 500.0}]
        r_otc = um.evaluate_sp500_window(otc_open, etf, min_daily=300, max_premium_pct=1.0)
        self.assertTrue(r_otc["open"])
        self.assertEqual([x["code"] for x in r_otc["otc_hits"]], ["050025"])

        etf_open = etf + [{"code": "159655", "name": "华夏标普500ETF", "premium_pct": 0.85}]
        r_etf = um.evaluate_sp500_window(otc, etf_open, min_daily=300, max_premium_pct=1.0)
        self.assertTrue(r_etf["open"])
        self.assertEqual([x["code"] for x in r_etf["etf_hits"]], ["159655"])
        self.assertIn("IOPV", r_etf["summary"])

    def test_recompute_hero_sums_multiple_bonds_and_overseas(self):
        import serve_dashboard as srv
        data = {
            "assets": [
                {"name": "沪深300", "key": "hs300", "value": 20000, "fund_code": "110020", "cost": 20000},
                {"name": "中证红利", "key": "dividend", "value": 10000, "fund_code": "009051", "cost": 10000},
                {"name": "标普500", "key": "overseas", "value": 10000, "fund_code": "050025", "cost": 10000},
                {"name": "短债A", "key": "bond", "value": 5000, "fund_code": "013579", "cost": 5000},
                {"name": "新短债", "key": "bond", "value": 5000, "fund_code": "000084", "cost": 5000},
                {"name": "现金/余额宝", "key": "cash", "value": 10000},
            ],
            "hero": {"gjj": 0, "debt": 0},
            "signal": {},
        }
        srv._recompute_hero(data, cfg={})
        self.assertEqual(data["hero"]["fi_base"], 50000)
        self.assertEqual(data["signal"]["equity_pct"], 80.0)
        srv._recompute_hero(data, cfg={"targets": {"allocation": {"equity": 60, "bond": 20, "gold": 10, "cash": 10, "other": 0}}})
        self.assertEqual(data["signal"]["equity_pct"], 66.7)
        self.assertIsInstance(srv.get_sidebar_badges()["invest_todos"], int)

    def test_recompute_fi_derived_single_source_of_truth(self):
        import safeio
        data = {"hero": {"fi_base": 40000}, "projection": {"start_age": 23, "end_age": 55}}
        cfg = {
            "fi": {
                "annual_income": 120000,
                "base_spend": 60000,
                "medical_annual": 6000,
                "inflation": 0.03,
                "primary_wr": 0.035,
                "dynamic_wr": 0.04,
                "real_return_rate": 0.04,
                "repay_2027": 4000,
            },
            "post_fi": {"switch_age": 60, "end_age": 85},
            "scenario_nominal_rates": [0.06],
        }
        safeio.recompute_fi_derived(data, cfg)
        self.assertEqual(data["cashflow"]["save"], 60000)
        self.assertEqual(data["hero"]["spend_fi"], 66000)
        self.assertEqual(data["hero"]["fi_target"], round(66000 / 0.035))
        self.assertEqual(data["hero"]["fi_target_40"], round(66000 / 0.04))
        self.assertEqual(data["milestones"][0]["target"], 60000 * 25)
        self.assertEqual(data["projection"]["rate"], 0.04)
        self.assertAlmostEqual(cfg["scenario_rates"][0], round(1.06 / 1.03 - 1, 4))
        self.assertGreater(cfg["post_fi"]["start_age"], 23)

    def test_dashboard_template_no_hardcoded_stale_rules(self):
        root = um.BASE.parent
        tpl = (root / "dashboard.template.html").read_text(encoding="utf-8")
        for p in sorted((root / "static" / "js").glob("dash_*.js")):
            tpl += "\n" + p.read_text(encoding="utf-8")
        for stale in ("名义 5.8%", "名义 6.2%", "总权益目标 52%", "恢复 80%", "<20% 可多买", "Math.round(PF.early_rate*100)", "FI 基数 × 4%"):
            self.assertNotIn(stale, tpl)

    def test_sell_preserves_pending_cost_and_checks_confirmed_value(self):
        import json
        import tempfile
        import serve_dashboard as srv
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "data.json"
            p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0, "fi_base": 2000, "net_worth": 2000},
                "assets": [
                    {"name": "沪深300", "key": "hs300", "fund_code": "110020", "shares": 1000.0, "nav": 1.0, "value": 2000.0, "est_value": 2000.0, "cost": 2000.0, "pending": 1000.0},
                ],
                "projection": {"balance": 2000},
                "signal": {"target_pct": 90, "exit_on": False},
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_data = srv.DATA
            srv.DATA = p
            try:
                with self.assertRaises(ValueError):
                    srv.calibrate({"mode": "trade", "fund_code": "110020", "action": "sell", "amount": 1500})
                srv.calibrate({"mode": "trade", "fund_code": "110020", "action": "sell", "amount": 500})
                d = json.loads(p.read_text(encoding="utf-8"))
                hs = d["assets"][0]
                self.assertEqual(hs["shares"], 500.0)
                self.assertEqual(hs["cost"], 1500.0)
            finally:
                srv.DATA = old_data



    def test_bond_10y_latest_and_sp500_cache_and_auto_refresh_tpl(self):
        import json
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            old_dir = md.CACHE_DIR
            md.CACHE_DIR = Path(td)
            try:
                md.save_cache("bond_10y_latest", 1.525)
                self.assertAlmostEqual(md.bond_10y_latest(), 1.525, places=4)

                payload = json.dumps({"result": {"data": [{"SOLAR_DATE": "2026-12-15", "EMM00166466": 1.531}]}}).encode("utf-8")
                resp = mock.MagicMock()
                resp.read.return_value = payload
                with mock.patch("urllib.request.urlopen", return_value=resp):
                    self.assertAlmostEqual(md.bond_10y_latest(force=True), 1.531, places=4)

                md.save_cache("sp500_window", {"open": False, "summary": "cached"})
                with mock.patch.object(um, "_quote", side_effect=AssertionError("must use sp500 cache")):
                    res = um.check_sp500_window()
                    self.assertEqual(res["summary"], "cached")
            finally:
                md.CACHE_DIR = old_dir

        root = um.BASE.parent
        tpl = (root / "dashboard.template.html").read_text(encoding="utf-8")
        for p in sorted((root / "static" / "js").glob("dash_*.js")):
            tpl += "\n" + p.read_text(encoding="utf-8")
        self.assertIn("maybeAutoRefresh", tpl)
        self.assertIn("fplan-auto-refresh-ts", tpl)

    def test_pure_json_nav_concurrent_and_fast_in_process_refresh(self):
        import json
        import tempfile
        from concurrent.futures import ThreadPoolExecutor
        from unittest import mock
        import safeio
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            old_dir = md.CACHE_DIR
            md.CACHE_DIR = Path(td)
            try:
                lsjz_rows = [("2026-12-14", 1.65), ("2026-12-15", 1.66)]
                with mock.patch("safeio.fetch_fund_lsjz", return_value=lsjz_rows), \
                     mock.patch.object(md, "fund_nav_series", side_effect=AssertionError("must not call akshare")):
                    with ThreadPoolExecutor(max_workers=3) as ex:
                        res = list(ex.map(lambda c: md.fund_nav_pair(c, force=True), ("110020", "009051", "013579")))
                    self.assertEqual(len(res), 3)
                    self.assertEqual(res[0], (1.66, 1.65, "2026-12-15", "2026-12-14"))
            finally:
                md.CACHE_DIR = old_dir

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "data.json"
            today_iso = datetime.date.today().isoformat()
            p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0, "fi_base": 1650, "net_worth": 1650},
                "assets": [
                    {"name": "沪深300", "key": "hs300", "fund_code": "110020", "index": "sh000300",
                     "shares": 1000.0, "nav": 1.65, "nav_date": "2026-12-14", "nav_index": 4000.0,
                     "value": 1650.0, "est_value": 1650.0, "cost": 1600.0, "pending": 0},
                ],
                "market": {
                    "updated": f"{today_iso} 10:00",
                    "l4": {"pe": 13.0, "pe_p80": 14.62},
                    "groups": [
                        {"title": "A股", "rows": [{"name": "沪深300", "code": "sh000300", "close": 4000.0, "chg": 0.0}]},
                        {"title": "利率", "rows": [{"name": "10Y 国债", "value": 1.50}, {"name": "股债性价比", "value": 6.0}]},
                    ],
                },
                "signal": {"target_pct": 90, "exit_on": False},
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_data = sd.DATA
            sd.DATA = p
            try:
                with mock.patch("serve_dashboard.fetch_tencent_quotes", return_value={"sh000300": (4040.0, 1.0)}), \
                     mock.patch("serve_dashboard.fetch_fund_lsjz", return_value=[("2026-12-13", 1.64), ("2026-12-14", 1.65)]), \
                     mock.patch("serve_dashboard.fetch_bond_10y_latest", return_value=1.52):
                    out = sd._fast_refresh_in_process()
                    self.assertEqual(out, (True, "", False))
                    d = json.loads(p.read_text(encoding="utf-8"))
                    self.assertAlmostEqual(d["assets"][0]["est_value"], 1650.0 * 4040.0 / 4000.0, places=2)

                    d["market"]["updated"] = "2020-01-01 10:00"
                    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
                    self.assertIsNone(sd._fast_refresh_in_process())
            finally:
                sd.DATA = old_data

    def test_calibrate_add_fund_validates_and_inserts_before_cash(self):
        import json
        import tempfile
        from unittest import mock
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "data.json"
            p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0, "fi_base": 1650, "net_worth": 2650},
                "assets": [
                    {"name": "沪深300", "key": "hs300", "fund_code": "110020", "slot": 1, "shares": 1000.0, "nav": 1.65, "value": 1650.0, "cost": 1600.0, "pending": 0},
                    {"name": "现金/余额宝", "key": "cash", "slot": 4, "value": 1000.0, "est_value": 1000.0},
                ],
                "market": {"groups": [{"title": "海外", "rows": [{"name": "标普500", "code": "usINX", "close": 6000.0}]}]},
                "projection": {"balance": 1650},
                "signal": {"target_pct": 90, "exit_on": False},
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_data = sd.DATA
            sd.DATA = p
            try:
                with self.assertRaises(ValueError):
                    sd.calibrate({"mode": "add_fund", "fund_code": "123", "name": "标普", "key": "overseas"})
                with self.assertRaises(ValueError):
                    sd.calibrate({"mode": "add_fund", "fund_code": "110020", "name": "重复", "key": "hs300"})

                with mock.patch("serve_dashboard.fetch_fund_lsjz", return_value=[("2026-12-14", 2.0), ("2026-12-15", 2.05)]):
                    sd.calibrate({
                        "mode": "add_fund", "fund_code": "050025", "name": "标普500",
                        "key": "overseas", "index": "usINX", "shares": 100, "cost": 200, "pending": 300,
                    })
                d = json.loads(p.read_text(encoding="utf-8"))
                names = [a["name"] for a in d["assets"]]
                self.assertEqual(names, ["沪深300", "标普500", "现金/余额宝"])
                sp = d["assets"][1]
                self.assertEqual(sp["slot"], 5)
                self.assertEqual(sp["settlement_days"], 2)
                self.assertAlmostEqual(sp["value"], 100 * 2.05 + 300, places=2)
            finally:
                sd.DATA = old_data

    def test_multi_day_pending_buys_and_calibrate_sync(self):
        import json
        import tempfile
        import serve_dashboard as srv
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "data.json"
            p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0, "fi_base": 1500, "net_worth": 1500},
                "assets": [
                    {"name": "沪深300", "key": "hs300", "fund_code": "110020", "shares": 1000.0, "nav": 1.5, "value": 1500.0, "est_value": 1500.0, "cost": 1500.0, "pending": 0, "fee_rate": 0.0012},
                    {"name": "债券基金", "key": "bond", "fund_code": "013579", "shares": 1000.0, "nav": 1.0, "value": 1000.0, "est_value": 1000.0, "cost": 1000.0, "pending": 0},
                ],
                "projection": {"balance": 1500},
                "signal": {"target_pct": 90, "exit_on": False},
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_data = srv.DATA
            srv.DATA = p
            try:
                srv.calibrate({"mode": "trade", "fund_code": "110020", "action": "buy", "amount": 500, "order_time": "2026-12-08 14:00"})
                srv.calibrate({"mode": "trade", "fund_code": "110020", "action": "buy", "amount": 300, "order_time": "2026-12-09 14:00"})
                d = json.loads(p.read_text(encoding="utf-8"))
                hs = d["assets"][0]
                self.assertEqual(len(hs["pending_orders"]), 2)
                self.assertEqual(hs["pending"], 800.0)
                self.assertEqual(hs["est_value"], hs["value"])
                self.assertTrue(d["signal"].get("note"))
            finally:
                srv.DATA = old_data

            old_nav = um.nav_since
            um.nav_since = lambda code, day: (2.0 if day == "2026-12-08" else 1.5, datetime.date.fromisoformat(day))
            try:
                out1 = um.settle_pending(d, today=datetime.date(2026, 12, 9))
                self.assertEqual(len(out1), 1)
                self.assertEqual(d["assets"][0]["pending"], 300.0)
                out2 = um.settle_pending(d, today=datetime.date(2026, 12, 10))
                self.assertEqual(len(out2), 1)
                self.assertEqual(d["assets"][0]["pending"], 0)
                self.assertNotIn("pending_orders", d["assets"][0])
            finally:
                um.nav_since = old_nav

    def test_daily_update_log_outside_onedrive_and_valuation_sums_all(self):
        import daily_update as du
        import valuation as val
        self.assertNotEqual(du.LOG.parent, MODELS / "reports")
        self.assertEqual(du.LOG.parent.name, "FinanceModel")

        old_data = val.DATA
        val.DATA = {
            "assets": [
                {"name": "沪深300", "key": "hs300", "value": 100},
                {"name": "标普500", "key": "overseas", "value": 50},
                {"name": "短债A", "key": "bond", "value": 20},
                {"name": "短债", "key": "bond", "value": 30},
            ]
        }
        try:
            self.assertEqual(val._sum_asset_values(("hs300", "dividend", "overseas")), 150.0)
            self.assertEqual(val._sum_asset_values(("bond",)), 50.0)
        finally:
            val.DATA = old_data

    def test_local_server_skips_getfqdn(self):
        import socket
        from unittest import mock
        import serve_dashboard as sd

        with mock.patch.object(socket, "getfqdn", side_effect=AssertionError("must not call getfqdn")):
            srv = sd.create_server(0)
            try:
                self.assertEqual(srv.server_name, "127.0.0.1")
            finally:
                srv.server_close()

    def test_app_webview_args_and_bg_color(self):
        import app

        self.assertIn("--disable-backgrounding-occluded-windows", app.WEBVIEW2_ARGS)
        self.assertIn("--disable-renderer-backgrounding", app.WEBVIEW2_ARGS)
        self.assertIn("--proxy-bypass-list=<-loopback>;localhost;127.0.0.1", app.WEBVIEW2_ARGS)
        self.assertNotIn("qt.gtimg.cn", app.WEBVIEW2_ARGS)
        self.assertIn(app._default_bg_color(), ("#000000", "#EFEFEF"))

    def test_app_high_dpi_manifest_and_geometry(self):
        import json
        import tempfile
        from unittest import mock
        import app

        manifest = (MODELS / "FinanceBoard.manifest").read_text(encoding="utf-8")
        self.assertIn("PerMonitorV2", manifest)
        app._enable_high_dpi()

        with tempfile.TemporaryDirectory() as td:
            old_state = app.STATE
            app.STATE = Path(td) / "window.json"
            try:
                app.STATE.write_text(json.dumps({"x": -2244, "y": -72, "width": 1460, "height": 940, "physical": True}), encoding="utf-8")
                with mock.patch.object(app, "_on_screen", return_value=True):
                    geo = app.load_geometry()
                self.assertGreaterEqual(geo["width"], 900)
                self.assertEqual(geo.get("_phys"), (-2244, -72, 1460, 940))

                app.STATE.write_text(json.dumps({"x": 0, "y": 0, "width": 500, "height": 400, "physical": True}), encoding="utf-8")
                self.assertEqual(app.load_geometry(), {})
            finally:
                app.STATE = old_state

    def test_index_history_incremental_migration_and_fallback(self):
        import json
        import tempfile
        import time
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            old_cache = md.CACHE_DIR
            md.CACHE_DIR = Path(td)
            try:
                idx = pd.bdate_range("2026-06-01", periods=120)
                base_df = pd.DataFrame(
                    {"close": [4000.0 + i for i in range(120)], "chg": [0.1] * 120, "pe": [13.0] * 120},
                    index=idx,
                )
                last_d = idx[-1].date()
                yest_ts = (datetime.date.today() - datetime.timedelta(days=1)).isoformat() + "T18:00:00"
                legacy_p = md.CACHE_DIR / f"index_000300_20040101_{last_d.strftime('%Y%m%d')}.json"
                legacy_p.write_text(json.dumps({"fetched_at": yest_ts, "payload": md._serialize_cache_value(base_df)}), encoding="utf-8")

                calls = []
                d_prev = (last_d - datetime.timedelta(days=1)).isoformat()
                d_last = last_d.isoformat()
                d_next = (last_d + datetime.timedelta(days=1)).isoformat()

                def fake_csindex(symbol, start_date, end_date):
                    calls.append((symbol, start_date, end_date))
                    raw = pd.DataFrame({
                        "日期": [d_prev, d_last, d_next],
                        "收盘": [4118.0, 4119.5, 4125.0],
                        "涨跌幅": [0.1, 0.2, 0.3],
                        "滚动市盈率": [13.1, 13.2, 13.3],
                    })
                    # pad columns so _pick fallback indices aren't needed (named cols match)
                    return raw

                fake_ak = mock.MagicMock()
                fake_ak.index_hist_csindex.side_effect = fake_csindex
                with mock.patch.dict(sys.modules, {"akshare": fake_ak}):
                    res = md.index_history("000300")
                    self.assertEqual(len(calls), 1)
                    expected_start = (last_d - datetime.timedelta(days=14)).strftime("%Y%m%d")
                    self.assertEqual(calls[0][1], expected_start)
                    self.assertEqual(len(res), 121)
                    self.assertTrue(res.index.is_monotonic_increasing)
                    self.assertFalse(res.index.has_duplicates)
                    self.assertAlmostEqual(float(res.loc[pd.Timestamp(d_last), "close"]), 4119.5)
                    self.assertAlmostEqual(float(res.loc[pd.Timestamp(d_next), "close"]), 4125.0)
                    self.assertTrue((md.CACHE_DIR / "index_000300.json").exists())
                    self.assertFalse(legacy_p.exists())

                    res2 = md.index_history("000300")
                    self.assertEqual(len(calls), 1)
                    self.assertEqual(len(res2), 121)

                    # Stale cache + network error -> fallback to cached 121 rows
                    (md.CACHE_DIR / "index_000300.json").write_text(
                        json.dumps({"fetched_at": "2020-01-01T00:00:00", "payload": md._serialize_cache_value(res)}),
                        encoding="utf-8",
                    )
                    fake_ak.index_hist_csindex.side_effect = RuntimeError("net")
                    with mock.patch.object(time, "sleep"):
                        res3 = md.index_history("000300")
                    self.assertEqual(len(res3), 121)
            finally:
                md.CACHE_DIR = old_cache

    def test_fast_refresh_allows_bond_new_nav_and_keeps_overseas_fallback(self):
        import json
        import tempfile
        from unittest import mock
        import serve_dashboard as sd

        today_d = datetime.date.today()
        today_iso = today_d.isoformat()
        yest_iso = (today_d - datetime.timedelta(days=1)).isoformat()

        def _make_data(with_overseas=False):
            assets = [
                {"name": "沪深300", "key": "hs300", "fund_code": "110020", "index": "sh000300",
                 "shares": 1000.0, "nav": 1.65, "nav_date": yest_iso, "nav_index": 4000.0, "cost": 1650.0, "value": 1650.0},
                {"name": "债券基金", "key": "bond", "fund_code": "013579", "index": "H11001",
                 "shares": 1000.0, "nav": 1.20, "nav_date": yest_iso, "nav_index": 270.0, "cost": 1200.0, "value": 1200.0},
                {"name": "现金/余额宝", "key": "cash", "value": 5000.0},
            ]
            if with_overseas:
                assets.append(
                    {"name": "标普500", "key": "overseas", "fund_code": "050025", "index": "usINX",
                     "shares": 100.0, "nav": 2.00, "nav_date": "2026-12-10", "nav_index": 6000.0, "cost": 200.0, "value": 200.0}
                )
            return {
                "market": {
                    "updated": f"{today_iso} 17:30",
                    "l4": {"pe": 13.0, "pe_p80": 14.6},
                    "groups": [
                        {"title": "A股", "rows": [{"code": "sh000300", "close": 4000.0, "chg": 0.0}]},
                        {"title": "海外", "rows": [{"code": "usINX", "close": 6000.0, "chg": 0.0}]},
                        {"title": "利率", "rows": [{"name": "10Y 国债", "value": 1.5}, {"name": "股债性价比", "value": 6.0}]},
                        {"title": "债券", "rows": [{"code": "H11001", "close": 270.0}]},
                    ],
                },
                "assets": assets,
                "hero": {"gjj": 0.0, "debt": 0.0},
                "signal": {},
                "dca": {"day": 27, "start": (today_d + datetime.timedelta(days=30)).isoformat(), "items": [{"name": "沪深300", "amount": 2450}]},
            }

        with tempfile.TemporaryDirectory() as td:
            data_p = Path(td) / "data.json"
            data_p.write_text(json.dumps(_make_data(False), ensure_ascii=False), encoding="utf-8")
            old_data = sd.DATA
            sd.DATA = data_p
            try:
                fake_dt = mock.MagicMock()
                fake_dt.now.return_value = datetime.datetime(today_d.year, today_d.month, today_d.day, 19, 10)
                with mock.patch.object(sd, "fetch_tencent_quotes", return_value={"sh000300": (4040.0, 1.0), "usINX": (6010.0, 0.2)}), \
                     mock.patch.object(sd, "fetch_fund_lsjz", side_effect=lambda code, *a, **kw: [(yest_iso, 1.65), (today_iso, 1.67)] if code == "110020" else ([(yest_iso, 1.20), (today_iso, 1.21)] if code == "013579" else [("2026-12-10", 2.00), ("2026-12-11", 2.01)])), \
                     mock.patch.object(sd, "fetch_bond_10y_latest", return_value=1.55), \
                     mock.patch.object(sd, "datetime", fake_dt):
                    res = sd._fast_refresh_in_process(auto=False)
                    self.assertEqual(res, (True, "", False))
                    out = json.loads(data_p.read_text(encoding="utf-8"))
                    bond = next(a for a in out["assets"] if a["key"] == "bond")
                    self.assertEqual(bond["nav_date"], today_iso)
                    self.assertEqual(bond["est_value"], bond["value"])
                    self.assertEqual(out["hero"]["daily_pnl_date"], today_iso)

                    data_p.write_text(json.dumps(_make_data(True), ensure_ascii=False), encoding="utf-8")
                    res2 = sd._fast_refresh_in_process(auto=False)
                    self.assertIsNone(res2)
            finally:
                sd.DATA = old_data

    def test_wake_api_and_instance_helper(self):
        import tempfile
        import threading
        import app
        import serve_dashboard as sd

        woke = [0]
        old_wake = sd.ON_WAKE
        old_inst = app.INSTANCE_FILE
        sd.ON_WAKE = lambda: woke.__setitem__(0, woke[0] + 1)
        srv = sd.create_server(0)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as td:
                app.INSTANCE_FILE = Path(td) / "instance.json"
                app._write_instance(port)
                self.assertEqual(app._try_wake_existing(timeout=2.0), ("woke", port))
                self.assertEqual(woke[0], 1)

                srv.shutdown()
                srv.server_close()
                self.assertEqual(app._try_wake_existing(timeout=0.5), ("unresponsive", port))

                app._clear_instance()
                self.assertFalse(app.INSTANCE_FILE.exists())
                self.assertEqual(app._try_wake_existing(timeout=0.5), ("missing", None))
        finally:
            sd.ON_WAKE = old_wake
            app.INSTANCE_FILE = old_inst
            try:
                srv.server_close()
            except Exception:
                pass

    def test_app_frameless_api_methods(self):
        from unittest import mock
        import app

        api = app.Api(mock.MagicMock(), mock.MagicMock(), mock.MagicMock())
        for fn in ("win_minimize", "win_toggle_max", "win_close", "win_drag", "win_resize_begin", "win_resize_move"):
            self.assertTrue(callable(getattr(api, fn, None)))
        win = mock.MagicMock()
        win._custom_maximized = True
        with mock.patch.object(app, "_get_window_hwnd", side_effect=AssertionError("must skip when maximized")):
            app.write_geometry(win)

        # DPI 125%: min_size (1020x680) -> physical (1275x850)
        start_rect = (200, 100, 1400, 900)
        rx, ry, rw, rh = start_rect
        min_size = (1275, 850)
        for edge in ("w", "n", "nw", "ne", "sw", "e", "s", "se"):
            dx = 300 if "w" in edge else (-300 if "e" in edge else 0)
            dy = 200 if "n" in edge else (-200 if "s" in edge else 0)
            r1 = app._calc_resize_rect(edge, (500, 500), (500 + dx, 500 + dy), start_rect, min_size)
            r2 = app._calc_resize_rect(edge, (500, 500), (500 + dx * 2, 500 + dy * 2), start_rect, min_size)
            self.assertGreaterEqual(r1[2], min_size[0])
            self.assertGreaterEqual(r1[3], min_size[1])
            self.assertEqual(r1, r2)
            if "w" in edge:
                self.assertEqual(r1[0] + r1[2], rx + rw)
            if "n" in edge:
                self.assertEqual(r1[1] + r1[3], ry + rh)

        fake_form = mock.MagicMock()
        fake_form.MinimumSize.Width = 1275
        fake_form.MinimumSize.Height = 850
        with mock.patch.object(api, "_win_form", return_value=(win, fake_form, 1234)), \
             mock.patch.object(api, "_get_rect", return_value=start_rect), \
             mock.patch.object(api, "_get_cursor", side_effect=[(500, 500), (800, 700), (950, 820)]), \
             mock.patch.object(api, "_set_rect") as m_set:
            self.assertTrue(api.win_resize_begin("nw"))
            api.win_resize_move()
            api.win_resize_move()
            m_set.assert_called_once_with(1234, 325, 150, 1275, 850)

    def test_irr_hardening_unsorted_single_and_long_horizon(self):
        self.assertIsNone(md.irr([]))
        self.assertIsNone(md.irr([(datetime.date(2025, 1, 1), -1000)]))
        self.assertIsNone(md.irr([(datetime.date(2025, 1, 1), -1000), (datetime.date(2025, 1, 1), 1000)]))
        # Unsorted cashflows produce same result as sorted
        r_unsorted = md.irr([(datetime.date(2021, 1, 1), 1100), (datetime.date(2020, 1, 1), -1000)])
        self.assertIsNotNone(r_unsorted)
        self.assertAlmostEqual(r_unsorted, 0.1, places=2)
        # Long horizon (30 years) should not overflow
        r_long = md.irr([(datetime.date(2000, 1, 1), -1000), (datetime.date(2030, 1, 1), 5743)])
        self.assertIsNotNone(r_long)
        self.assertAlmostEqual(r_long, 0.06, places=2)

    def test_safeio_rolling_backup_and_prune(self):
        import tempfile
        import safeio
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "sample.json"
            bdir = Path(td) / "backups"
            bdir.mkdir()
            src.write_text('{"a": 1}', encoding="utf-8")
            # Create 15 stale backups to verify pruning keeps 14
            for i in range(1, 16):
                (bdir / f"sample_202501{i:02d}.json").write_text("{}", encoding="utf-8")
            safeio._backup_existing(src, backup_dir=bdir, keep=14)
            files = sorted(bdir.glob("sample_*.json"))
            self.assertEqual(len(files), 14)
            self.assertEqual(files[-1].name, f"sample_{datetime.date.today().strftime('%Y%m%d')}.json")

    def test_server_security_headers_and_local_guard(self):
        import threading
        import urllib.request
        import urllib.error
        import serve_dashboard as sd
        srv = sd.create_server(0)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
                self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/ping",
                headers={"Host": "evil.example.com"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=3)
            self.assertEqual(ctx.exception.code, 403)
        finally:
            srv.shutdown()
            srv.server_close()



    def test_render_escapes_script_tag_in_json(self):
        import json
        import tempfile
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "data.json"
            p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0, "fi_base": 1000, "net_worth": 1000, "fi_target": 100000},
                "assets": [{"name": "A</script><script>alert(1)</script>", "key": "equity_core", "category": "equity", "value": 1000}],
                "signal": {"equity_pct": 100, "target_pct": 60},
                "cashflow": {"income": 1000, "spend": 500, "save": 500},
                "expenses": [],
                "milestones": [],
                "projection": {"start_age": 25, "balance": 1000, "annual_save": 500, "rate": 0.036, "end_age": 55},
                "history": [],
                "checklist": [],
                "dca": {"day": 27, "items": []},
                "market": {"groups": []},
            }, ensure_ascii=False), encoding="utf-8")
            old_data = sd.DATA
            sd.DATA = p
            try:
                html = sd.render()
                self.assertNotIn("A</script><script>alert(1)</script>", html)
                self.assertIn(r"\u003c/script>", html)
            finally:
                sd.DATA = old_data

    def test_api_quotes_endpoint_validates_and_proxies(self):
        import json
        import threading
        import urllib.request
        from unittest import mock
        import serve_dashboard as sd

        srv = sd.create_server(0)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with mock.patch.object(sd, "fetch_tencent_quotes", return_value={"sh000300": (4000.0, 0.5)}) as m:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/quotes?codes=sh000300,bad!code", timeout=3) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["quotes"]["sh000300"], {"close": 4000.0, "chg": 0.5})
                m.assert_called_once_with(["sh000300"], timeout=6)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_calibrate_balances_supports_custom_cash_key_via_category(self):
        import json
        import tempfile
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "data.json"
            p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0, "fi_base": 1000, "net_worth": 1500},
                "assets": [
                    {"name": "权益资产", "key": "equity_core", "category": "equity", "value": 1000.0, "est_value": 1000.0},
                    {"name": "现金/应急金", "key": "cash_core", "category": "cash", "value": 500.0, "est_value": 500.0},
                ],
                "projection": {"balance": 1000},
                "signal": {},
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_data = sd.DATA
            sd.DATA = p
            try:
                res = sd.calibrate({"mode": "balances", "cash": 2000, "debt": 0, "gjj": 0})
                self.assertEqual(res["hero"]["net_worth"], 3000)
                self.assertEqual(res["hero"]["fi_base"], 1000)
            finally:
                sd.DATA = old_data

    def test_apply_dca_handles_ym_start_and_missing_fund_code(self):
        data = {
            "assets": [
                {"name": "权益资产", "key": "equity_core", "category": "equity", "value": 1000},
            ],
            "dca": {
                "day": 27,
                "start": "2026-12",
                "items": [{"key": "equity_core", "name": "权益资产", "amount": 500}],
            },
            "signal": {},
        }
        self.assertEqual(um.apply_dca(data, today=datetime.date(2026, 12, 28)), [])

    def test_frozen_root_resolution_repo_vs_standalone(self):
        import app
        self.assertEqual(
            app._resolve_frozen_root(r"C:\Proj\app\FinanceBoard\FinanceBoard.exe"),
            Path(r"C:\Proj").resolve(),
        )
        self.assertEqual(
            app._resolve_frozen_root(r"D:\Tools\Prisvest\Prisvest.exe"),
            Path(r"D:\Tools\Prisvest").resolve(),
        )

    def test_run_refresh_uses_embedded_cli_when_frozen(self):
        from unittest import mock
        import serve_dashboard as sd

        fake_proc = mock.MagicMock(returncode=0, stdout="", stderr="")
        with mock.patch.object(sd, "FROZEN", True), \
             mock.patch.object(sd, "_fast_refresh_in_process", return_value=None), \
             mock.patch.object(sd, "_can_run_embedded_update", return_value=True), \
             mock.patch("serve_dashboard.subprocess.run", return_value=fake_proc) as m_run:
            ok, err, skipped = sd.run_refresh(auto=False)
        self.assertTrue(ok)
        self.assertEqual(err, "")
        self.assertFalse(skipped)
        called_args = m_run.call_args[0][0]
        self.assertEqual(called_args, [sys.executable, "--update-market", "--force-nav"])
        self.assertEqual(m_run.call_args[1]["env"]["FINANCE_ROOT"], str(sd.ROOT))

    def test_file_lock_reentrant_and_concurrent_writes(self):
        import json
        import tempfile
        from concurrent.futures import ThreadPoolExecutor
        import safeio

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "counter.json"
            safeio.atomic_write_json(target, {"n": 0})

            # Re-entrant lock in same thread must not deadlock
            with safeio.file_lock(target):
                with safeio.file_lock(target):
                    safeio.atomic_write_json(target, {"n": 1})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["n"], 1)

            # Concurrent read-modify-write across 6 threads x 8 iterations = 48 increments
            def worker(_):
                for _ in range(8):
                    with safeio.file_lock(target):
                        obj = json.loads(target.read_text(encoding="utf-8"))
                        obj["n"] += 1
                        safeio.atomic_write_json(target, obj)

            with ThreadPoolExecutor(max_workers=6) as ex:
                list(ex.map(worker, range(6)))
            self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["n"], 49)


    def test_resolve_with_example_frozen_meipass_fallback(self):
        import tempfile
        from unittest import mock
        import safeio

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "dist"
            meipass = Path(td) / "meipass"
            (meipass / "models").mkdir(parents=True)
            cfg_ex = meipass / "models" / "config.example.json"
            cfg_ex.write_text('{"ok": true}', encoding="utf-8")
            target = root / "models" / "config.json"
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "_MEIPASS", str(meipass), create=True):
                self.assertEqual(safeio.resolve_with_example(target), cfg_ex)

    def test_save_radars_persists_config_and_fetches_only_enabled(self):
        import json
        import tempfile
        from unittest import mock
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            cfg_p = Path(td) / "config.json"
            data_p = Path(td) / "data.json"
            cfg_p.write_text(json.dumps({"overseas": {"radars": []}}, ensure_ascii=False), encoding="utf-8")
            data_p.write_text(json.dumps({"hero": {}, "assets": [], "sp500_window": {"open": True}}, ensure_ascii=False), encoding="utf-8")
            old_cfg, old_data = sd.CFG, sd.DATA
            sd.CFG, sd.DATA = cfg_p, data_p
            try:
                fake_fn = lambda rid, **kw: {"id": rid, "name": rid, "open": False, "summary": f"{rid} ok"}
                with mock.patch.object(sd, "fetch_qdii_radar", side_effect=fake_fn) as m:
                    r1 = sd.save_radars({"radars": ["sp500", "nasdaq100", "invalid_id"], "min_daily": 500, "max_premium_pct": 1.5})
                self.assertEqual(r1["radars"], ["sp500", "nasdaq100"])
                self.assertEqual(m.call_count, 2)
                cfg_out = json.loads(cfg_p.read_text(encoding="utf-8"))
                data_out = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertEqual(cfg_out["overseas"]["radars"], ["sp500", "nasdaq100"])
                self.assertEqual(cfg_out["overseas"]["otc_min_daily_limit"], 500.0)
                self.assertEqual(cfg_out["overseas"]["etf_max_premium_pct"], 1.5)
                self.assertNotIn("sp500_window", data_out)
                self.assertEqual(len(data_out["qdii_radars"]), 2)

                r2 = sd.save_radars({"radars": []})
                self.assertEqual(r2["radars"], [])
                data_out2 = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertNotIn("qdii_radars", data_out2)
            finally:
                sd.CFG, sd.DATA = old_cfg, old_data

    def test_evaluate_qdii_radar_etf_only_preset(self):
        import safeio
        res = safeio.evaluate_qdii_radar(
            "德国DAX", [], [{"code": "513030", "name": "华安德国ETF", "premium_pct": 2.1}],
            min_daily=300, max_premium_pct=1.0, has_otc=False,
        )
        self.assertFalse(res["open"])
        self.assertNotIn("场外全暂停", res["summary"])
        self.assertIn("德国DAX", res["summary"])

    def test_ensure_shares_uses_value_when_base_value_missing(self):
        from unittest import mock
        import update_market as um

        data = {"assets": [
            {"name": "沪深300联接（示例）", "key": "hs300", "fund_code": "000311", "value": 49280.0},
            {"name": "现金", "key": "cash", "value": 20000.0},
        ]}
        with mock.patch.object(um, "nav_pair", return_value=(2.464, 2.45, "2026-12-18", "2026-12-17")), \
             mock.patch.object(um, "nav_index_for", return_value=4000.0):
            changed = um.ensure_shares(data)
        self.assertEqual(len(changed), 1)
        self.assertAlmostEqual(data["assets"][0]["shares"], 20000.0, places=4)
        self.assertEqual(data["assets"][0]["nav"], 2.464)
        self.assertNotIn("shares", data["assets"][1])

    def test_setup_init_preserves_state_and_rejects_duplicates(self):
        import json
        import tempfile
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            data_p = Path(td) / "data.json"
            cfg_p = Path(td) / "config.json"
            data_p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0},
                "assets": [
                    {"name": "旧基金", "key": "f1", "category": "equity", "fund_code": "000311",
                     "value": 35000.0, "cost": 33000.0, "shares": 10000.0, "pending": 500.0,
                     "lots": [{"shares": 1000.0, "nav": 3.5, "date": "2026-12-10", "amount": 3500.0}],
                     "fee_rate": 0.0015},
                    {"name": "现金", "key": "cash", "category": "cash", "value": 10000.0},
                ],
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA, sd.CFG = data_p, cfg_p
            try:
                with self.assertRaises(ValueError):
                    sd.setup_init({"assets": [
                        {"key": "a1", "name": "重名", "category": "equity", "value": 100},
                        {"key": "a2", "name": "重名", "category": "bond", "value": 100},
                    ]})
                with self.assertRaises(ValueError):
                    sd.setup_init({"assets": [
                        {"key": "a1", "name": "一", "category": "equity", "fund_code": "000311", "value": 100},
                        {"key": "a2", "name": "二", "category": "bond", "fund_code": "000311", "value": 100},
                    ]})

                sd.setup_init({"assets": [
                    {"key": "f1", "name": "改名基金", "category": "equity", "fund_code": "000311", "value": 35000.0},
                    {"key": "f2", "name": "新基金", "category": "bond", "fund_code": "000084", "value": 12000.0, "cost": 10000.0},
                    {"key": "cash", "name": "现金", "category": "cash", "value": 10000.0},
                ]})
                out = json.loads(data_p.read_text(encoding="utf-8"))
                f1, f2 = out["assets"][0], out["assets"][1]
                self.assertEqual(f1["cost"], 33000.0)
                self.assertEqual(f1["shares"], 10000.0)
                self.assertEqual(f1["pending"], 500.0)
                self.assertEqual(f1["fee_rate"], 0.0015)
                self.assertEqual(len(f1["lots"]), 1)
                self.assertEqual(f2["cost"], 10000.0)
                self.assertEqual(f2["hold_pnl"], 2000.0)
            finally:
                sd.DATA, sd.CFG = old_d, old_c

    def test_same_name_assets_isolated_by_key(self):
        from unittest import mock
        import update_market as um

        data = {"assets": [
            {"name": "宽基", "key": "a1", "fund_code": "000311", "shares": 100.0, "value": 100.0},
            {"name": "宽基", "key": "a2", "fund_code": "270042", "shares": 50.0, "value": 100.0},
        ]}
        nav_map = {
            "000311": (2.0, 1.9, "2026-12-18", "2026-12-17"),
            "270042": (5.0, 4.9, "2026-12-18", "2026-12-17"),
        }
        with mock.patch.object(um, "nav_pair", side_effect=lambda code, force=False: nav_map[code]), \
             mock.patch.object(um, "nav_index_for", return_value=None):
            states = um.refresh_nav_states(data)
            um.compute_values(data, states, {})
        self.assertAlmostEqual(data["assets"][0]["value"], 200.0, places=2)
        self.assertAlmostEqual(data["assets"][1]["value"], 250.0, places=2)

    def test_sell_fifo_updates_lots_shares_and_amount(self):
        import json
        import tempfile
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "data.json"
            p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0},
                "assets": [{
                    "name": "沪深300", "key": "hs300", "category": "equity", "fund_code": "000311",
                    "shares": 100.0, "nav": 2.0, "value": 200.0, "cost": 205.0, "pending": 0.0,
                    "lots": [
                        {"shares": 60.0, "nav": 2.0, "date": "2026-12-17", "amount": 123.0},
                        {"shares": 40.0, "nav": 2.0, "date": "2026-12-18", "amount": 82.0},
                    ],
                }],
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_d = sd.DATA
            sd.DATA = p
            try:
                sd.calibrate({"mode": "trade", "action": "sell", "fund_code": "000311", "amount": 100.0})
                a = json.loads(p.read_text(encoding="utf-8"))["assets"][0]
                self.assertAlmostEqual(a["shares"], 50.0, places=4)
                self.assertEqual(len(a["lots"]), 2)
                self.assertAlmostEqual(a["lots"][0]["shares"], 10.0, places=4)
                self.assertAlmostEqual(a["lots"][0]["amount"], 20.5, places=2)
                self.assertAlmostEqual(sum(l["shares"] for l in a["lots"]), 50.0, places=4)

                sd.calibrate({"mode": "trade", "action": "sell", "fund_code": "000311", "amount": 100.0})
                a2 = json.loads(p.read_text(encoding="utf-8"))["assets"][0]
                self.assertEqual(a2["shares"], 0.0)
                self.assertNotIn("lots", a2)
            finally:
                sd.DATA = old_d

    def test_fast_refresh_rejects_empty_or_partial_quotes_and_nav_ready_empty(self):
        import json
        import tempfile
        from unittest import mock
        import serve_dashboard as sd
        import daily_update as du

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "data.json"
            p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0},
                "assets": [
                    {"name": "沪深300", "key": "hs300", "fund_code": "000311", "index": "sh000300",
                     "shares": 100.0, "nav": 2.0, "nav_date": "2026-12-18", "nav_index": 4000.0, "value": 200.0},
                ],
                "market": {"updated": "2026-12-18 15:00", "groups": [{"title": "A股", "rows": [{"name": "沪深300", "code": "sh000300", "close": 4000.0, "chg": 0.0}]}]},
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_d, old_du_d = sd.DATA, du.DATA
            sd.DATA, du.DATA = p, p
            try:
                with mock.patch("serve_dashboard.fetch_tencent_quotes", return_value={}), \
                     mock.patch("serve_dashboard.fetch_fund_lsjz", return_value=[("2026-12-17", 1.98), ("2026-12-18", 2.0)]), \
                     mock.patch("serve_dashboard.fetch_bond_10y_latest", return_value=1.5):
                    self.assertIsNone(sd._fast_refresh_in_process())
                self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["market"]["updated"], "2026-12-18 15:00")

                p.write_text(json.dumps({"assets": [{"name": "现金", "key": "cash", "value": 1000}]}, ensure_ascii=False), encoding="utf-8")
                self.assertTrue(du.nav_ready("2026-12-18"))
            finally:
                sd.DATA, du.DATA = old_d, old_du_d

    def test_post_requires_csrf_token_and_exact_origin_port(self):
        import threading
        import urllib.error
        import urllib.request
        from http.server import HTTPServer
        import serve_dashboard as sd

        srv = HTTPServer(("127.0.0.1", 0), sd.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{port}/api/checklist"
            # 无 token -> 403
            req = urllib.request.Request(url, data=b"{}", method="POST")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=3)
            self.assertEqual(ctx.exception.code, 403)
            # Origin: null -> 403
            req2 = urllib.request.Request(url, data=b"{}", method="POST",
                                          headers={"X-Prisvest-Token": sd.SESSION_TOKEN, "Origin": "null"})
            with self.assertRaises(urllib.error.HTTPError) as ctx2:
                urllib.request.urlopen(req2, timeout=3)
            self.assertEqual(ctx2.exception.code, 403)
            # 跨端口 Origin -> 403
            req3 = urllib.request.Request(url, data=b"{}", method="POST",
                                          headers={"X-Prisvest-Token": sd.SESSION_TOKEN, "Origin": f"http://127.0.0.1:{port + 1}"})
            with self.assertRaises(urllib.error.HTTPError) as ctx3:
                urllib.request.urlopen(req3, timeout=3)
            self.assertEqual(ctx3.exception.code, 403)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_updater_version_url_check_and_stage(self):
        import hashlib
        import io
        import json
        import tempfile
        import urllib.error
        import zipfile
        from unittest import mock
        import updater

        self.assertEqual(updater.parse_version("v1.2.3-beta"), (1, 2, 3))
        self.assertTrue(updater.is_newer("v1.0.1", "1.0.0"))
        self.assertTrue(updater.is_newer("v1.10.0", "1.2.0"))
        self.assertFalse(updater.is_newer("v1.0.0", "1.0.0"))
        self.assertFalse(updater.is_newer("v0.9.9", "1.0.0"))

        self.assertTrue(updater._is_allowed_github_url("https://github.com/Janus-T0/Prisvest/releases/download/v1.0.1/Prisvest-win64.zip"))
        self.assertTrue(updater._is_allowed_github_url("https://objects.githubusercontent.com/abc/xyz"))
        self.assertFalse(updater._is_allowed_github_url("http://github.com/Janus-T0/Prisvest"))
        self.assertFalse(updater._is_allowed_github_url("https://evil.example.com/Prisvest-win64.zip"))

        class _FakeResp:
            def __init__(self, body):
                self._b = body
            def read(self):
                return self._b
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        rel_json = json.dumps({
            "tag_name": "v9.9.0",
            "html_url": "https://github.com/Janus-T0/Prisvest/releases/tag/v9.9.0",
            "body": "fix bugs",
            "assets": [
                {"name": updater.ASSET_NAME, "browser_download_url": "https://github.com/Janus-T0/Prisvest/releases/download/v9.9.0/Prisvest-win64.zip"},
                {"name": updater.SHA_ASSET_NAME, "browser_download_url": "https://github.com/Janus-T0/Prisvest/releases/download/v9.9.0/Prisvest-win64.zip.sha256"},
            ],
        }).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp(rel_json)):
            info = updater.check_update(repo="Janus-T0/Prisvest", force=True)
        self.assertTrue(info["ok"])
        self.assertTrue(info["has_update"])
        self.assertEqual(info["latest"], "9.9.0")
        self.assertTrue(info["download_url"].startswith("https://github.com/"))

        # Ensure CHANGELOG.md contains a non-empty section for the current APP_VERSION
        import re as _re
        cl_text = (MODELS.parent / "CHANGELOG.md").read_text(encoding="utf-8")
        cl_m = _re.search(rf"^##\s+\[v{_re.escape(updater.APP_VERSION)}\][^\n]*\n(.*?)(?=^##\s+\[|\Z)", cl_text, _re.S | _re.M)
        self.assertIsNotNone(cl_m, f"CHANGELOG.md missing section for v{updater.APP_VERSION}")
        self.assertTrue(cl_m.group(1).strip())

        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("https://api.github.com", 404, "Not Found", {}, io.BytesIO(b""))):
            info404 = updater.check_update(repo="Janus-T0/Prisvest", force=True)
        self.assertTrue(info404["ok"])
        self.assertFalse(info404["has_update"])
        self.assertEqual(info404["status"], "no_release")

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            zp = td_p / "upd.zip"
            with zipfile.ZipFile(zp, "w") as z:
                z.writestr("Prisvest/Prisvest.exe", b"EXE")
                z.writestr("Prisvest/data.json", b"{}")
                z.writestr("Prisvest/记账/rules.json", b"{}")
            good_sha = hashlib.sha256(zp.read_bytes()).hexdigest()
            with self.assertRaises(ValueError):
                updater.stage_update_zip(zp, "0" * 64, td_p / "s_bad")
            app_root = updater.stage_update_zip(zp, good_sha, td_p / "s_ok")
            self.assertTrue((app_root / "Prisvest.exe").exists())
            self.assertFalse((app_root / "data.json").exists())
            self.assertFalse((app_root / "记账" / "rules.json").exists())

            zp_slip = td_p / "slip.zip"
            with zipfile.ZipFile(zp_slip, "w") as z:
                z.writestr("../evil.txt", b"BAD")
            slip_sha = hashlib.sha256(zp_slip.read_bytes()).hexdigest()
            with self.assertRaises(ValueError):
                updater.stage_update_zip(zp_slip, slip_sha, td_p / "s_slip")

    def test_api_refresh_returns_dashboard_data_for_inplace_update(self):
        import json
        import tempfile
        import threading
        from urllib.parse import urlparse
        import routes_invest
        import safeio

        with tempfile.TemporaryDirectory() as td:
            data_p = Path(td) / "data.json"
            sample = {
                "market": {"updated": "2026-12-22 15:00:00", "groups": []},
                "hero": {"fi_base": 1000, "daily_pnl_date": "2026-12-21"},
                "assets": [],
                "sidebar_badges": {"invest_todos": 2},
            }
            data_p.write_text(json.dumps(sample, ensure_ascii=False), encoding="utf-8")

            class _FakeHandler:
                def __init__(self):
                    self.status = None
                    self.payload = None
                def _json(self, obj, code=200):
                    self.status = code
                    self.payload = obj

            h = _FakeHandler()
            handled = routes_invest.handle_post(
                h,
                "/api/refresh",
                urlparse("/api/refresh"),
                b"{}",
                data_path=data_p,
                data_lock=threading.RLock(),
                run_refresh=lambda auto=False: (True, "", False),
                on_wake=None,
                on_quit=None,
                updater=None,
                root=Path(td),
                setup_init=None,
                save_radars=None,
                calibrate=None,
                load_json_with_example=safeio.load_json_with_example,
                atomic_write_json=safeio.atomic_write_json,
                build_dashboard_data=lambda: json.loads(data_p.read_text(encoding="utf-8")),
            )
            self.assertTrue(handled)
            self.assertEqual(h.status, 200)
            self.assertTrue(h.payload["ok"])
            self.assertIn("data", h.payload)
            for k in ("market", "assets", "hero", "sidebar_badges"):
                self.assertIn(k, h.payload["data"])

    def test_same_category_funds_dca_and_setup_init_no_collision(self):
        import datetime
        import json
        import tempfile
        from unittest import mock
        import serve_dashboard as sd
        import update_market as um

        # 1) Legacy data where two equity funds share key="equity": apply_dca must match by fund_code first
        data = {
            "assets": [
                {"name": "权益基金A", "key": "equity", "category": "equity", "fund_code": "000001",
                 "shares": 100.0, "cost": 100.0, "value": 100.0, "nav": 1.0, "pending": 0.0, "fee_rate": 0.0, "lots": []},
                {"name": "权益基金B", "key": "equity", "category": "equity", "fund_code": "000002",
                 "shares": 100.0, "cost": 100.0, "value": 100.0, "nav": 2.0, "pending": 0.0, "fee_rate": 0.0, "lots": []},
            ],
            "dca": {
                "day": 27,
                "start": "2026-12-27",
                "items": [
                    {"key": "equity", "name": "权益基金A", "fund_code": "000001", "amount": 100.0},
                    {"key": "equity", "name": "权益基金B", "fund_code": "000002", "amount": 200.0},
                ],
            },
        }
        fake_nav = lambda code, dt: (1.0, datetime.date(2026, 12, 28)) if code == "000001" else (2.0, datetime.date(2026, 12, 28))
        with mock.patch.object(um, "nav_since", side_effect=fake_nav):
            added = um.apply_dca(data, today=datetime.date(2026, 12, 28))
        self.assertEqual(len(added), 2)
        self.assertAlmostEqual(data["assets"][0]["cost"], 200.0, places=2)
        self.assertAlmostEqual(data["assets"][1]["cost"], 300.0, places=2)
        self.assertAlmostEqual(data["assets"][0]["shares"], 200.0, places=2)
        self.assertAlmostEqual(data["assets"][1]["shares"], 200.0, places=2)

        # 2) setup_init with two same-category funds must generate unique keys and isolate state + DCA
        with tempfile.TemporaryDirectory() as td:
            data_p = Path(td) / "data.json"
            cfg_p = Path(td) / "config.json"
            data_p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0},
                "assets": [
                    {"name": "权益基金A", "key": "equity", "category": "equity", "fund_code": "000001",
                     "value": 1000.0, "cost": 900.0, "shares": 1000.0, "pending": 111.0,
                     "lots": [{"shares": 100.0, "nav": 1.0, "date": "2026-12-01", "amount": 100.0}]},
                    {"name": "权益基金B", "key": "equity", "category": "equity", "fund_code": "000002",
                     "value": 2000.0, "cost": 1800.0, "shares": 1000.0, "pending": 222.0,
                     "lots": [{"shares": 200.0, "nav": 2.0, "date": "2026-12-02", "amount": 400.0}]},
                ],
                "dca": {"day": 27, "items": []},
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA, sd.CFG = data_p, cfg_p
            try:
                sd.setup_init({"assets": [
                    {"key": "equity", "name": "权益基金A", "category": "equity", "fund_code": "000001",
                     "value": 1000.0, "monthly_dca": 100.0},
                    {"key": "equity", "name": "权益基金B", "category": "equity", "fund_code": "000002",
                     "value": 2000.0, "monthly_dca": 200.0},
                ]})
                out = json.loads(data_p.read_text(encoding="utf-8"))
                a0, a1 = out["assets"][0], out["assets"][1]
                self.assertNotEqual(a0["key"], a1["key"])
                self.assertEqual(a0["pending"], 111.0)
                self.assertEqual(a1["pending"], 222.0)
                self.assertEqual(a0["lots"][0]["amount"], 100.0)
                self.assertEqual(a1["lots"][0]["amount"], 400.0)
                dca_items = out["dca"]["items"]
                self.assertEqual(len(dca_items), 2)
                self.assertEqual({x["fund_code"]: x["amount"] for x in dca_items}, {"000001": 100.0, "000002": 200.0})

                # 2b) Changing a row's fund_code in setup_init must NOT inherit the old fund's pending/lots
                sd.setup_init({"assets": [
                    {"key": a0["key"], "name": "替换新基金", "category": "equity", "fund_code": "000003",
                     "value": 1000.0, "monthly_dca": 100.0},
                ]})
                out_changed = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertEqual(out_changed["assets"][0].get("pending", 0), 0)
                self.assertEqual(out_changed["assets"][0].get("lots", []), [])

                # 3) Fast refresh DCA due check must match by fund_code first (not be fooled by A's key="equity")
                today_iso = datetime.date.today().isoformat()
                cur_ym = datetime.date.today().strftime("%Y-%m")
                data_p.write_text(json.dumps({
                    "hero": {"gjj": 0, "debt": 0},
                    "market": {"updated": f"{today_iso} 10:00", "groups": []},
                    "assets": [
                        {"name": "权益基金A", "key": "equity", "category": "equity", "fund_code": "000001",
                         "value": 1000.0, "shares": 1000.0, "nav": 1.0, "last_dca_month": cur_ym},
                        {"name": "权益基金B", "key": "equity", "category": "equity", "fund_code": "000002",
                         "value": 2000.0, "shares": 1000.0, "nav": 2.0, "last_dca_month": "2020-01"},
                    ],
                    "dca": {
                        "day": 1,
                        "start": "2020-01-01",
                        "items": [
                            {"key": "equity", "name": "权益基金A", "fund_code": "000001", "amount": 100.0},
                            {"key": "equity", "name": "权益基金B", "fund_code": "000002", "amount": 200.0},
                        ],
                    },
                    "history": [],
                }, ensure_ascii=False), encoding="utf-8")
                self.assertIsNone(sd._fast_refresh_in_process(auto=False))
            finally:
                sd.DATA, sd.CFG = old_d, old_c

    def test_rejects_nan_and_infinity_inputs(self):
        import json
        import tempfile
        import serve_dashboard as sd
        import sys

        jizhang_dir = str(Path(__file__).resolve().parents[2] / "记账")
        if jizhang_dir not in sys.path:
            sys.path.insert(0, jizhang_dir)
        import ledger as lg
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            data_p = Path(td) / "data.json"
            cfg_p = Path(td) / "config.json"
            data_p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0},
                "assets": [{"name": "现金", "key": "cash", "category": "cash", "value": 1000.0}],
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA, sd.CFG = data_p, cfg_p
            valid_assets = [{"key": "equity", "name": "宽基", "category": "equity", "fund_code": "000311", "value": 1000.0}]
            try:
                for bad in ("nan", "inf", "-inf", float("nan"), float("inf")):
                    with self.assertRaisesRegex(ValueError, "有限数字"):
                        sd.setup_init({"annual_spend": bad, "assets": valid_assets})
                    with self.assertRaisesRegex(ValueError, "有限数字"):
                        sd.calibrate({"mode": "balances", "cash": bad})
                    with self.assertRaisesRegex(ValueError, "有限数字"):
                        sd.calibrate({"mode": "add_fund", "name": "测试基金", "fund_code": "000999",
                                      "key": "equity", "shares": bad})
                    with self.assertRaisesRegex(ValueError, "有限数字"):
                        sd.save_radars({"radars": ["sp500"], "min_daily": bad})
            finally:
                sd.DATA, sd.CFG = old_d, old_c

        with mock.patch.object(lg, "load_rules", return_value={"spend_categories": ["餐饮"], "income_categories": ["工资"]}):
            for bad in ("nan", "inf", "-inf", float("nan"), float("inf")):
                with self.assertRaisesRegex(ValueError, "有限数字"):
                    lg.add_manual_txn("2026-12-22", "expense", "餐饮", bad, "测试")
                with self.assertRaisesRegex(ValueError, "有限数字"):
                    lg.save_budgets({"餐饮": bad})

    def test_preferences_defaults_and_save_preferences(self):
        import json
        import tempfile
        import safeio
        import serve_dashboard as sd

        # Default preferences: minimalist general mode with FIRE/projection off
        dflt = safeio.normalize_preferences({})
        self.assertEqual(dflt["goal_mode"], "none")
        self.assertTrue(dflt["modules"]["action_plan"])
        self.assertFalse(dflt["modules"]["projection"])
        self.assertFalse(dflt["modules"]["post_fi"])
        self.assertFalse(dflt["modules"]["badges"])

        with tempfile.TemporaryDirectory() as td:
            data_p = Path(td) / "data.json"
            cfg_p = Path(td) / "config.json"
            data_p.write_text(json.dumps({
                "hero": {"debt": 0, "fi_base": 100000, "net_worth": 120000},
                "assets": [
                    {"name": "宽基", "key": "eq1", "category": "equity", "value": 100000.0},
                    {"name": "现金", "key": "cash", "category": "cash", "value": 20000.0},
                ],
                "projection": {"start_age": 28, "balance": 100000, "annual_save": 60000, "rate": 0.036, "end_age": 55},
                "dca": {"day": 27, "items": []},
                "signal": {"equity_pct": 83.3, "target_pct": 60},
            }, ensure_ascii=False), encoding="utf-8")
            cfg_p.write_text(json.dumps({
                "targets": {"equity_ratio": 0.6},
                "fi": {"annual_income": 120000, "base_spend": 60000, "primary_wr": 0.035, "dynamic_wr": 0.04, "inflation": 0.025, "real_return_rate": 0.036},
                "post_fi": {"switch_age": 60, "end_age": 85, "early_rate": 0.035, "late_rate": 0.12},
            }, ensure_ascii=False), encoding="utf-8")
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA, sd.CFG = data_p, cfg_p
            try:
                # Reject allocation sum != 100
                with self.assertRaisesRegex(ValueError, "100%"):
                    sd.save_preferences({"allocation": {"equity": 50, "bond": 20, "gold": 0, "cash": 0, "other": 0}})
                # Save custom goal + modules + allocation + memo
                out = sd.save_preferences({
                    "goal_mode": "custom",
                    "custom_goal_name": "买房首付",
                    "custom_goal_amount": 800000,
                    "modules": {"projection": True, "strategy_notes": True, "post_fi": False},
                    "allocation": {"equity": 50, "bond": 30, "gold": 10, "cash": 10, "other": 0},
                    "dca_day": 15,
                    "rebalance_band_pp": 8,
                    "core_spend_alert_monthly": 0,
                    "start_age": 30,
                    "primary_wr_pct": 3.0,
                    "switch_age": 55,
                    "end_age": 90,
                    "late_rate_pct": 8.0,
                    "strategy_memo": "按月定投，长期持有",
                })
                self.assertTrue(out["ok"])
                saved_cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
                saved_data = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertEqual(saved_cfg["preferences"]["goal_mode"], "custom")
                self.assertEqual(saved_cfg["preferences"]["custom_goal_name"], "买房首付")
                self.assertTrue(saved_cfg["preferences"]["modules"]["projection"])
                self.assertFalse(saved_cfg["preferences"]["modules"]["post_fi"])
                self.assertEqual(saved_cfg["preferences"]["strategy_memo"], "按月定投，长期持有")
                self.assertEqual(saved_cfg["targets"]["equity_ratio"], 0.5)
                self.assertEqual(saved_data["signal"]["target_pct"], 50)
                self.assertEqual(saved_data["dca"]["day"], 15)
                self.assertEqual(saved_data["projection"]["start_age"], 30)
                self.assertEqual(saved_data["hero"]["goal_mode"], "custom")
                self.assertEqual(saved_data["hero"]["custom_goal_amount"], 800000.0)
                self.assertEqual(saved_cfg["post_fi"]["switch_age"], 55)
                self.assertEqual(saved_cfg["post_fi"]["end_age"], 90)
                self.assertAlmostEqual(saved_cfg["post_fi"]["early_rate"], 0.03)
                # Reject end_age <= switch_age and cross-field start_age bounds
                with self.assertRaisesRegex(ValueError, "终了年龄必须大于切换年龄"):
                    sd.save_preferences({"switch_age": 70, "end_age": 65})
                with self.assertRaisesRegex(ValueError, "切换年龄不能小于当前年龄"):
                    sd.save_preferences({"start_age": 70, "switch_age": 60, "end_age": 85})
                with self.assertRaisesRegex(ValueError, "终了年龄"):
                    sd.save_preferences({"start_age": 80, "switch_age": 80, "end_age": 80})
                self.assertEqual(
                    safeio.normalize_preferences({"preferences": {"custom_goal_amount": float("inf")}})["custom_goal_amount"],
                    500000.0,
                )
                # nav_order validation, fallback, persistence, and HTML injection
                self.assertEqual(safeio.normalize_preferences({})["nav_order"], ["invest", "books"])
                self.assertEqual(safeio.normalize_preferences({"preferences": {"nav_order": ["bad"]}})["nav_order"], ["invest", "books"])
                with self.assertRaisesRegex(ValueError, "nav_order"):
                    sd.save_preferences({"nav_order": ["invest", "invest"]})
                sd.save_preferences({"nav_order": ["books", "invest"]})
                self.assertEqual(json.loads(cfg_p.read_text(encoding="utf-8"))["preferences"]["nav_order"], ["books", "invest"])
                self.assertIn('data-nav-order="books-first"', sd.render())
            finally:
                sd.DATA, sd.CFG = old_d, old_c

    def test_import_upload_stage_cleanup_on_cancel_and_error(self):
        import base64
        import routes_books as rb

        class _FakeLedger:
            def __init__(self, mode):
                self.mode = mode
            def import_files(self, paths, passwords=None):
                if self.mode == "error":
                    raise RuntimeError("boom")
                return {
                    "ok": True, "added": 0, "matched": 0, "rematched": 0,
                    "need_password_files": [{"name": "a.zip", "path": paths[0]}],
                }

        b64 = base64.b64encode(b"fake").decode("ascii")
        res = rb.handle_import_upload({"files": [{"name": "a.zip", "data_b64": b64}]}, _FakeLedger("need_pw"), lambda: None)
        tok = res["upload_token"]
        stage_dir = rb._UPLOAD_STAGES[tok]
        self.assertTrue(stage_dir.exists())
        out = rb.handle_import_upload({"upload_token": tok, "cancel": True}, _FakeLedger("need_pw"), lambda: None)
        self.assertTrue(out["canceled"])
        self.assertFalse(stage_dir.exists())
        self.assertNotIn(tok, rb._UPLOAD_STAGES)

        before_keys = set(rb._UPLOAD_STAGES.keys())
        with self.assertRaises(RuntimeError):
            rb.handle_import_upload({"files": [{"name": "b.zip", "data_b64": b64}]}, _FakeLedger("error"), lambda: None)
        self.assertEqual(set(rb._UPLOAD_STAGES.keys()), before_keys)

    def test_setup_from_demo_and_calibrate_without_nav(self):
        import json
        import tempfile
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            data_p = d / "data.json"
            cfg_p = d / "config.json"
            data_p.write_text(json.dumps({
                "meta": {"as_of": "2026-12-01", "version": "演示数据"},
                "hero": {"debt": 0, "fi_base": 50000, "net_worth": 60000, "daily_pnl": -100, "daily_pnl_date": "2026-12-01", "daily_pnl_pending": []},
                "assets": [
                    {"name": "示例基金", "key": "hs300", "category": "equity", "fund_code": "000311", "value": 50000, "cost": 45000, "nav": 2.5, "shares": 20000, "yesterday_pnl": -100},
                    {"name": "现金", "key": "cash", "category": "cash", "value": 10000},
                ],
                "dca": {"day": 27, "start": "2026-12-27", "note": "示例", "items": []},
                "history": [{"month": "2026-11", "fi_base": 50000, "net_worth": 60000}],
                "projection": {"start_age": 28, "balance": 50000, "annual_save": 60000, "rate": 0.036, "end_age": 55},
                "signal": {"equity_pct": 83.3, "target_pct": 60},
            }, ensure_ascii=False), encoding="utf-8")
            cfg_p.write_text(json.dumps({
                "targets": {"equity_ratio": 0.6},
                "fi": {"annual_income": 120000, "base_spend": 60000, "medical_annual": 0, "inflation": 0.025, "primary_wr": 0.035, "dynamic_wr": 0.04, "real_return_rate": 0.036},
                "post_fi": {"switch_age": 60, "end_age": 85},
            }, ensure_ascii=False), encoding="utf-8")
            old_d, old_c, old_fetch = sd.DATA, sd.CFG, sd.fetch_fund_lsjz
            sd.DATA, sd.CFG = data_p, cfg_p
            try:
                sd.setup_init({
                    "start_age": 28,
                    "equity_ratio": 60,
                    "cash": 10000,
                    "assets": [{"key": "hs300", "name": "沪深300联接", "category": "equity", "fund_code": "000311", "value": 60000, "cost": 52000, "monthly_dca": 2000}],
                })
                cur = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertEqual(cur["dca"]["start"], (datetime.date.today() + datetime.timedelta(days=1)).isoformat())
                self.assertNotIn("daily_pnl", cur["hero"])
                self.assertEqual(len(cur["history"]), 1)

                # buy when nav is missing must add to value instead of wiping confirmed value
                sd.calibrate({"mode": "trade", "fund_code": "000311", "action": "buy", "amount": 2000, "order_time": "2026-12-23 14:00"})
                cur = json.loads(data_p.read_text(encoding="utf-8"))
                f0 = next(a for a in cur["assets"] if a.get("fund_code") == "000311")
                self.assertEqual(f0["value"], 62000.0)
                self.assertEqual(f0["pending"], 2000.0)

                # reconcile when nav fetch fails must raise ValueError instead of zeroing value
                sd.fetch_fund_lsjz = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("offline"))
                with self.assertRaisesRegex(ValueError, "刷新行情"):
                    sd.calibrate({"mode": "reconcile", "fund_code": "000311", "shares": 40000, "cost": 54000})
                cur = json.loads(data_p.read_text(encoding="utf-8"))
                f0 = next(a for a in cur["assets"] if a.get("fund_code") == "000311")
                self.assertEqual(f0["value"], 62000.0)

                # reconcile when nav fetch succeeds must compute value from fetched nav
                sd.fetch_fund_lsjz = lambda *a, **kw: [("2026-12-23", 1.5)]
                sd.calibrate({"mode": "reconcile", "fund_code": "000311", "shares": 40000, "cost": 54000})
                cur = json.loads(data_p.read_text(encoding="utf-8"))
                f0 = next(a for a in cur["assets"] if a.get("fund_code") == "000311")
                self.assertEqual(f0["value"], 62000.0)
                self.assertEqual(f0["nav"], 1.5)
            finally:
                sd.DATA, sd.CFG, sd.fetch_fund_lsjz = old_d, old_c, old_fetch

    def test_welcome_cold_start_redirect_and_existing_user_bypass(self):
        import json
        import tempfile
        import threading
        import urllib.error
        import urllib.request
        import serve_dashboard as sd

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        with tempfile.TemporaryDirectory() as td:
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA = Path(td) / "data.json"
            sd.CFG = Path(td) / "config.json"
            srv = sd.create_server(0)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                # 1. Cold start (no data.json): page routes 302 -> /welcome
                for p in ("/", "/invest", "/books"):
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        opener.open(f"http://127.0.0.1:{port}{p}", timeout=3)
                    self.assertEqual(ctx.exception.code, 302)
                    self.assertEqual(ctx.exception.headers.get("Location"), "/welcome")

                # /welcome returns isolated page without main sidebar
                with opener.open(f"http://127.0.0.1:{port}/welcome", timeout=3) as resp:
                    self.assertEqual(resp.status, 200)
                    html = resp.read().decode("utf-8")
                    self.assertIn("wlStartBtn", html)
                    self.assertNotIn('class="sidebar"', html)

                # APIs still work during cold start
                with opener.open(f"http://127.0.0.1:{port}/api/welcome/status", timeout=3) as resp:
                    st = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(st["ok"])
                    self.assertFalse(st["initialized"])

                # 2. Existing user (legacy data.json without meta.initialized): bypass /welcome
                sd.DATA.write_text(json.dumps({
                    "meta": {"as_of": "2026-12-01", "version": "本地配置"},
                    "hero": {"net_worth": 1000, "debt": 0, "fi_base": 1000, "pending_total": 0},
                    "assets": [{"name": "现金", "key": "cash", "category": "cash", "value": 1000}],
                    "signal": {"equity_pct": 0, "target_pct": 60},
                    "cashflow": {"income": 120000, "spend": 60000, "save": 60000},
                    "expenses": [], "milestones": [], "history": [], "checklist": [],
                    "projection": {"start_age": 25, "balance": 1000, "annual_save": 60000, "rate": 0.036, "end_age": 55},
                    "dca": {"day": 1, "items": []}, "market": {"groups": []},
                }, ensure_ascii=False), encoding="utf-8")
                with opener.open(f"http://127.0.0.1:{port}/", timeout=3) as resp:
                    self.assertEqual(resp.status, 200)
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    opener.open(f"http://127.0.0.1:{port}/welcome", timeout=3)
                self.assertEqual(ctx.exception.code, 302)
                self.assertEqual(ctx.exception.headers.get("Location"), "/")
            finally:
                srv.shutdown()
                srv.server_close()
                sd.DATA, sd.CFG = old_d, old_c

    def test_welcome_complete_skip_books_only_and_full(self):
        import json
        import tempfile
        import threading
        import urllib.error
        import urllib.request
        from unittest import mock
        import safeio
        import serve_dashboard as sd

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        with tempfile.TemporaryDirectory() as td:
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA = Path(td) / "data.json"
            sd.CFG = Path(td) / "config.json"
            srv = sd.create_server(0)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                # skip mode -> clean blank data, no demo holdings, zero monthly dca, enable_invest=True
                r_skip = sd.welcome_complete({"mode": "skip"})
                self.assertTrue(r_skip["ok"])
                self.assertTrue(r_skip["enable_invest"])
                d = json.loads(sd.DATA.read_text(encoding="utf-8"))
                c = json.loads(sd.CFG.read_text(encoding="utf-8"))
                self.assertEqual(d["assets"], [])
                self.assertTrue(d["meta"]["initialized"])
                self.assertEqual(d["hero"]["net_worth"], 0)
                self.assertEqual(c["monthly"]["base_equity"], 0)
                self.assertEqual(c["monthly"]["bond"], 0)
                self.assertTrue(c["preferences"]["enable_invest"])

                # books_only mode -> enable_invest=False, /invest redirects to /books, re-enable via save_preferences
                fake_ledger = mock.MagicMock()
                fake_ledger.all_months.return_value = []
                fake_ledger.investment_reconcile.return_value = None
                with mock.patch.object(sd, "ledger", fake_ledger):
                    r_bo = sd.welcome_complete({
                        "mode": "books_only",
                        "core_spend_alert_monthly": 4200,
                        "self_wallet_keywords": "小荷包, 零钱通",
                    })
                self.assertEqual(r_bo["redirect"], "/books")
                self.assertFalse(r_bo["enable_invest"])
                fake_ledger.save_self_wallet_keywords.assert_called_once_with(["小荷包", "零钱通"], apply_existing=True)
                c = json.loads(sd.CFG.read_text(encoding="utf-8"))
                self.assertEqual(c["params"]["core_spend_alert_monthly"], 4200.0)
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    opener.open(f"http://127.0.0.1:{port}/invest", timeout=3)
                self.assertEqual(ctx.exception.code, 302)
                self.assertEqual(ctx.exception.headers.get("Location"), "/books")

                sd.save_preferences({"enable_invest": True})
                with opener.open(f"http://127.0.0.1:{port}/invest", timeout=3) as resp:
                    self.assertEqual(resp.status, 200)

                # full mode -> invariants hold
                r_full = sd.welcome_complete({
                    "mode": "full",
                    "nav_first": "invest",
                    "cash": 10000,
                    "debt": 2000,
                    "goal_mode": "fire",
                    "start_age": 28,
                    "annual_income": 180000,
                    "base_spend": 60000,
                    "dca_day": 15,
                    "allocation": {"equity": 60, "bond": 20, "gold": 10, "cash": 10, "other": 0},
                    "assets": [
                        {"fund_code": "000311", "name": "沪深300联接", "category": "equity", "value": 30000, "cost": 28000, "monthly_dca": 1500},
                        {"fund_code": "000084", "name": "短债基金", "category": "bond", "value": 10000, "cost": 9800, "monthly_dca": 500},
                    ],
                })
                self.assertEqual(r_full["redirect"], "/invest")
                d = json.loads(sd.DATA.read_text(encoding="utf-8"))
                c = json.loads(sd.CFG.read_text(encoding="utf-8"))
                self.assertEqual(d["hero"]["net_worth"], 48000)
                self.assertEqual(d["hero"]["fi_base"], 40000)
                self.assertEqual(d["dca"]["day"], 15)
                self.assertEqual(c["monthly"]["base_equity"], 1500.0)
                self.assertEqual(c["monthly"]["bond"], 500.0)
                self.assertEqual(c["preferences"]["goal_mode"], "fire")
                self.assertEqual(safeio.compute_equity_pct(d["assets"], c), d["signal"]["equity_pct"])
            finally:
                srv.shutdown()
                srv.server_close()
                sd.DATA, sd.CFG = old_d, old_c

    def test_backup_restore_books_only_creates_blank_initialized_data(self):
        import io
        import json
        import tempfile
        import zipfile
        import routes_books as rb
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            root_d = Path(td)
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA = root_d / "data.json"
            sd.CFG = root_d / "config.json"
            try:
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("manifest.json", json.dumps({"app": "Prisvest", "schema": 1, "files": ["记账/rules.json"]}, ensure_ascii=False))
                    zf.writestr("记账/rules.json", json.dumps({"spend_categories": ["餐饮", "其他"]}, ensure_ascii=False))
                out = rb.restore_sanitized_backup_zip(buf.getvalue(), root_d)
                self.assertTrue(out["ok"])
                self.assertFalse(sd.DATA.exists())
                sd._ensure_initialized_after_restore()
                self.assertTrue(sd._is_initialized())
                d = json.loads(sd.DATA.read_text(encoding="utf-8"))
                self.assertEqual(d["assets"], [])
                self.assertTrue(d["meta"]["initialized"])
            finally:
                sd.DATA, sd.CFG = old_d, old_c

    def test_sandbox_empty_finance_root_resolves_resources_and_examples(self):
        import tempfile
        import safeio
        import serve_dashboard as sd
        import ledger

        with tempfile.TemporaryDirectory() as td:
            empty_root = Path(td)
            old_r, old_d, old_c = sd.ROOT, sd.DATA, sd.CFG
            old_rp, old_cache = ledger.RULES_PATH, dict(ledger._RULES_CACHE)
            sd.ROOT = empty_root
            sd.DATA = empty_root / "data.json"
            sd.CFG = empty_root / "models" / "config.json"
            ledger.RULES_PATH = empty_root / "记账" / "rules.json"
            ledger._RULES_CACHE["key"] = None
            ledger._RULES_CACHE["value"] = None
            try:
                self.assertFalse(sd._is_initialized())
                self.assertTrue(sd._resource("welcome.template.html").exists())
                self.assertIsNotNone(sd._resolve_static_file("js/welcome.js"))
                cfg_res = safeio.resolve_with_example(empty_root / "models" / "config.json")
                self.assertTrue(cfg_res.exists())
                self.assertEqual(cfg_res.name, "config.example.json")
                rules = ledger._load_rules_cached()
                self.assertIsInstance(rules, dict)
                self.assertIn("spend_categories", rules)
            finally:
                sd.ROOT, sd.DATA, sd.CFG = old_r, old_d, old_c
                ledger.RULES_PATH = old_rp
                ledger._RULES_CACHE.clear()
                ledger._RULES_CACHE.update(old_cache)

    def test_fetch_fund_info_fee_rate_and_persistence(self):
        import io
        import json
        import tempfile
        from unittest import mock
        import safeio
        import serve_dashboard as sd

        def _fake_urlopen(rate, src_rate="1.20%", name="测试基金A"):
            payload = json.dumps({"Datas": {"SHORTNAME": name, "FTYPE": "指数型", "RATE": rate, "SOURCERATE": src_rate}}).encode("utf-8")
            cm = mock.MagicMock()
            cm.read.return_value = payload
            return cm

        with mock.patch("urllib.request.urlopen", return_value=_fake_urlopen("0.12%")):
            info = safeio.fetch_fund_info("000311")
            self.assertEqual(info["fee_rate"], 0.0012)
            self.assertEqual(info["fee_rate_pct"], 0.12)

        with mock.patch("urllib.request.urlopen", return_value=_fake_urlopen("0.00%", "0.00%", "易方达沪深300C")):
            info_c = safeio.fetch_fund_info("007339")
            self.assertEqual(info_c["fee_rate"], 0.0)
            self.assertEqual(info_c["fee_rate_pct"], 0.0)

        with mock.patch("urllib.request.urlopen", return_value=_fake_urlopen("--", "--")):
            info_none = safeio.fetch_fund_info("000001")
            self.assertIsNone(info_none["fee_rate"])
            self.assertIsNone(info_none["fee_rate_pct"])

        with tempfile.TemporaryDirectory() as td:
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA = Path(td) / "data.json"
            sd.CFG = Path(td) / "config.json"
            try:
                sd.welcome_complete({
                    "mode": "full",
                    "cash": 0,
                    "assets": [
                        {"fund_code": "000311", "name": "沪深300A", "category": "equity", "value": 10000, "monthly_dca": 1000, "fee_rate": 0.0012},
                        {"fund_code": "007339", "name": "沪深300C", "category": "equity", "value": 5000, "monthly_dca": 500, "fee_rate": 0.0},
                    ],
                })
                d = json.loads(sd.DATA.read_text(encoding="utf-8"))
                self.assertEqual(d["assets"][0]["fee_rate"], 0.0012)
                self.assertEqual(d["assets"][1]["fee_rate"], 0.0)
                self.assertEqual(d["dca"]["items"][0]["fee_rate"], 0.0012)
                self.assertEqual(d["dca"]["items"][1]["fee_rate"], 0.0)

                sd.setup_init({
                    "start_age": 28,
                    "equity_ratio": 60,
                    "cash": 0,
                    "assets": [
                        {"key": "fund_000311", "fund_code": "000311", "name": "沪深300A", "category": "equity", "value": 10000, "monthly_dca": 1000, "fee_rate": 0.0006},
                    ],
                })
                d2 = json.loads(sd.DATA.read_text(encoding="utf-8"))
                self.assertEqual(d2["assets"][0]["fee_rate"], 0.0006)
                self.assertEqual(d2["dca"]["items"][0]["fee_rate"], 0.0006)

                with self.assertRaises(ValueError):
                    sd.welcome_complete({
                        "mode": "full",
                        "assets": [{"fund_code": "000311", "name": "坏费率", "category": "equity", "value": 1000, "fee_rate": 0.15}],
                    })
                with self.assertRaises(ValueError):
                    sd.setup_init({
                        "start_age": 28,
                        "equity_ratio": 60,
                        "assets": [{"fund_code": "000311", "name": "负费率", "category": "equity", "value": 1000, "fee_rate": -0.01}],
                    })
            finally:
                sd.DATA, sd.CFG = old_d, old_c

    def test_reconcile_dismiss_and_auto_clear_on_calibrate_setup(self):
        import json
        import tempfile
        from unittest import mock
        import serve_dashboard as sd
        import update_market as um

        fake_ledger = mock.MagicMock()
        fake_ledger.all_months.return_value = ["2026-11"]
        fake_ledger.investment_reconcile.return_value = {
            "alert": True, "status": "checked", "month": "2026-11",
            "actual_buy": 2000.0, "actual_sell": 800.0, "expected_buy": 0.0,
            "diff": 2000.0, "message": "2026-11 测试对账提醒",
        }
        fake_ledger.dashboard_cashflow.return_value = None

        with tempfile.TemporaryDirectory() as td:
            old_d, old_c, old_l, old_ul = sd.DATA, sd.CFG, sd.ledger, um.ledger
            sd.DATA = Path(td) / "data.json"
            sd.CFG = Path(td) / "config.json"
            sd.ledger = fake_ledger
            um.ledger = fake_ledger
            try:
                # welcome_complete auto-dismisses current latest month
                sd.welcome_complete({"mode": "full", "assets": [{"fund_code": "000311", "name": "沪深300A", "category": "equity", "value": 10000, "nav": 2.0, "shares": 5000.0}]})
                d = json.loads(sd.DATA.read_text(encoding="utf-8"))
                self.assertEqual(d["reconcile_dismissed_month"], "2026-11")
                self.assertNotIn("reconcile_alert", d)

                # sync_cashflow_actual and update_market keep 2026-11 dismissed
                sd.sync_cashflow_actual()
                d = json.loads(sd.DATA.read_text(encoding="utf-8"))
                self.assertNotIn("reconcile_alert", d)
                um.attach_reconcile_alert(d)
                self.assertNotIn("reconcile_alert", d)

                # New month 2026-12 triggers alert again until dismissed
                fake_ledger.all_months.return_value = ["2026-11", "2026-12"]
                fake_ledger.investment_reconcile.return_value = {
                    "alert": True, "status": "checked", "month": "2026-12",
                    "actual_buy": 1500.0, "actual_sell": 0.0, "expected_buy": 0.0,
                    "diff": 1500.0, "message": "2026-12 新月对账提醒",
                }
                sd.sync_cashflow_actual()
                d = json.loads(sd.DATA.read_text(encoding="utf-8"))
                self.assertEqual(d["reconcile_alert"]["month"], "2026-12")

                out = sd.dismiss_reconcile({"month": "2026-12"})
                self.assertEqual(out["dismissed_month"], "2026-12")
                d = json.loads(sd.DATA.read_text(encoding="utf-8"))
                self.assertNotIn("reconcile_alert", d)

                # calibrate(reconcile) also auto-dismisses latest month
                fake_ledger.all_months.return_value = ["2026-11", "2026-12", "2027-01"]
                fake_ledger.investment_reconcile.return_value = {
                    "alert": True, "status": "checked", "month": "2027-01",
                    "actual_buy": 500.0, "actual_sell": 0.0, "expected_buy": 0.0,
                    "diff": 500.0, "message": "2027-01 新月对账提醒",
                }
                with mock.patch.object(sd, "fetch_fund_lsjz", return_value=[("2026-12-23", 2.0)]):
                    sd.calibrate({"mode": "reconcile", "fund_code": "000311", "shares": 5000.0, "cost": 10000.0})
                d = json.loads(sd.DATA.read_text(encoding="utf-8"))
                self.assertEqual(d["reconcile_dismissed_month"], "2027-01")
                self.assertNotIn("reconcile_alert", d)
            finally:
                sd.DATA, sd.CFG, sd.ledger, um.ledger = old_d, old_c, old_l, old_ul

    def test_welcome_then_first_refresh_no_phantom_dca_or_pending_double(self):
        import json
        import tempfile
        from unittest import mock
        import serve_dashboard as sd
        import update_market as um

        with tempfile.TemporaryDirectory() as td:
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA = Path(td) / "data.json"
            sd.CFG = Path(td) / "config.json"
            try:
                sd.welcome_complete({
                    "mode": "full",
                    "dca_day": 1,
                    "assets": [{
                        "fund_code": "000311",
                        "name": "沪深300A",
                        "category": "equity",
                        "value": 10000.0,
                        "monthly_dca": 1000.0,
                    }],
                })
                sd.calibrate({"mode": "trade", "action": "buy", "fund_code": "000311", "amount": 1000.0})
                d = json.loads(sd.DATA.read_text(encoding="utf-8"))
                self.assertAlmostEqual(d["assets"][0]["pending"], 1000.0, places=2)
                self.assertAlmostEqual(d["assets"][0]["value"], 11000.0, places=2)

                with mock.patch.object(um, "nav_pair", return_value=(2.0, 2.0, "2026-12-23", "2026-12-22")), \
                     mock.patch.object(um, "nav_index_for", return_value=None):
                    um.ensure_shares(d)
                self.assertAlmostEqual(d["assets"][0]["shares"], 5000.0, places=4)
                self.assertEqual(um.apply_dca(d), [])
            finally:
                sd.DATA, sd.CFG = old_d, old_c

    def test_frozen_rules_and_update_target_and_tag_traversal(self):
        import json
        import sys
        import tempfile
        from unittest import mock
        import routes_invest
        import updater

        ledger_dir = Path(__file__).resolve().parents[2] / "记账"
        if str(ledger_dir) not in sys.path:
            sys.path.insert(0, str(ledger_dir))
        import ledger

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            meipass = td_p / "meipass"
            (meipass / "记账").mkdir(parents=True)
            sample_rules = (ledger_dir / "rules.example.json").read_text(encoding="utf-8")
            (meipass / "记账" / "rules.example.json").write_text(sample_rules, encoding="utf-8")
            ext_rules = td_p / "ext" / "rules.json"
            old_rp = ledger.RULES_PATH
            old_rc = dict(ledger._RULES_CACHE)
            ledger.RULES_PATH = ext_rules
            ledger._RULES_CACHE = {"key": None, "value": None}
            try:
                with mock.patch.object(sys, "frozen", True, create=True), \
                     mock.patch.object(sys, "_MEIPASS", str(meipass), create=True):
                    rules = ledger.load_rules()
                    self.assertTrue(isinstance(rules, dict) and (rules.get("categories") or rules.get("spend_categories")))
                    self.assertTrue(ext_rules.exists())
            finally:
                ledger.RULES_PATH = old_rp
                ledger._RULES_CACHE = old_rc

            fake_exe = td_p / "bin" / "Prisvest.exe"
            fake_exe.parent.mkdir(parents=True)
            fake_exe.write_bytes(b"")
            data_root = td_p / "data_root"
            data_root.mkdir()
            captured = {}

            class _FakeHandler:
                def _json(self, obj, status=200):
                    captured["resp"] = (status, obj)

            class _FakeTimer:
                def __init__(self, *_a, **_kw):
                    pass
                def start(self):
                    pass

            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "executable", str(fake_exe)), \
                 mock.patch.object(updater, "start_update_job", return_value={"ok": True, "started": True}) as mock_start:
                handled = routes_invest.handle_post(
                    _FakeHandler(), "/api/update/apply", mock.MagicMock(query=""), b"{}",
                    updater=updater, root=data_root, data_path=data_root / "data.json",
                    data_lock=mock.MagicMock(), run_refresh=lambda **kw: (True, None, False),
                    on_wake=lambda: None, on_quit=lambda: None,
                    load_json_with_example=lambda *_a, **_kw: {}, atomic_write_json=lambda *_a, **_kw: None,
                    setup_init=lambda _r: {}, calibrate=lambda _r: {}, save_radars=lambda _r: {},
                )
                self.assertTrue(handled)
                self.assertEqual(Path(mock_start.call_args[0][0]).resolve(), fake_exe.parent.resolve())
                self.assertNotEqual(Path(mock_start.call_args[0][0]).resolve(), data_root.resolve())

            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(updater, "check_update", return_value={
                     "ok": True, "has_update": True, "latest": "1.2.3/../../evil",
                     "download_url": "https://github.com/Janus-T0/Prisvest/releases/download/v1.2.3/Prisvest-win64.zip",
                     "sha_url": "https://github.com/Janus-T0/Prisvest/releases/download/v1.2.3/Prisvest-win64.zip.sha256",
                 }):
                with self.assertRaises(ValueError):
                    updater.download_and_apply(fake_exe.parent)
                self.assertFalse(updater._APPLY_ACTIVE)

    def test_updater_progress_cancel_and_native_apply(self):
        import io
        import os
        import tempfile
        import threading
        import time
        from unittest import mock
        import routes_invest
        import updater

        # Ensure zero terminal script/flags remain in updater.py
        src = Path(updater.__file__).read_text(encoding="utf-8")
        self.assertNotIn("DETACHED_PROCESS", src)
        self.assertNotIn("cmd.exe", src)

        # Clean PyInstaller env sanitizer
        dirty = {
            "PATH": "C:\\Windows",
            "_MEIPASS": "C:\\old",
            "_MEIPASS2": "C:\\old2",
            "_PYI_APPLICATION_HOME_DIR": "C:\\old3",
            "PYTHONHOME": "C:\\py",
            "PYTHONPATH": "C:\\pp",
            "LOCALAPPDATA": "C:\\local",
        }
        cleaned = updater._clean_pyinstaller_env(dirty)
        self.assertIn("PATH", cleaned)
        self.assertIn("LOCALAPPDATA", cleaned)
        for bad_k in ("_MEIPASS", "_MEIPASS2", "_PYI_APPLICATION_HOME_DIR", "PYTHONHOME", "PYTHONPATH"):
            self.assertNotIn(bad_k, cleaned)

        # Routes: GET /api/update/progress & POST /api/update/cancel
        captured = {}

        class _FakeHandler:
            def _json(self, obj, status=200):
                captured["resp"] = (status, obj)

        handled_get = routes_invest.handle_get(
            _FakeHandler(), "/api/update/progress", mock.MagicMock(query=""),
            updater=updater, fetch_fund_info=None, fetch_tencent_quotes=lambda *_a, **_kw: {},
            frozen=True,
        )
        self.assertTrue(handled_get)
        self.assertEqual(captured["resp"][0], 200)
        self.assertTrue(captured["resp"][1]["ok"])
        self.assertIn("state", captured["resp"][1])
        self.assertIn("percent", captured["resp"][1])

        handled_cancel = routes_invest.handle_post(
            _FakeHandler(), "/api/update/cancel", mock.MagicMock(query=""), b"{}",
            updater=updater, root=Path("."), data_path=Path("data.json"),
            data_lock=mock.MagicMock(), run_refresh=lambda **kw: (True, None, False),
            on_wake=lambda: None, on_quit=lambda: None,
            load_json_with_example=lambda *_a, **_kw: {}, atomic_write_json=lambda *_a, **_kw: None,
            setup_init=lambda _r: {}, calibrate=lambda _r: {}, save_radars=lambda _r: {},
        )
        self.assertTrue(handled_cancel)
        self.assertTrue(captured["resp"][1]["ok"])

        # Download progress + mid-stream cancel removes .part file
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            dest = td_p / "pkg.zip"
            chunks = [b"a" * 65536, b"b" * 65536, b"c" * 65536, b""]

            class _FakeResp:
                def __init__(self, payload_chunks, cancel_ev=None):
                    self._chunks = list(payload_chunks)
                    self._idx = 0
                    self._cancel_ev = cancel_ev
                    self.headers = {"Content-Length": str(65536 * 3)}

                def geturl(self):
                    return "https://objects.githubusercontent.com/test/pkg.zip"

                def read(self, _n):
                    c = self._chunks[self._idx]
                    self._idx += 1
                    if self._cancel_ev is not None and self._idx == 2:
                        self._cancel_ev.set()
                    return c

                def __enter__(self):
                    return self

                def __exit__(self, *_a):
                    return False

            seen = []
            with mock.patch.object(updater.urllib.request, "build_opener") as mock_bo:
                mock_bo.return_value.open.return_value = _FakeResp(chunks)
                updater._download_to(
                    "https://github.com/Janus-T0/Prisvest/releases/download/v1.1.0/Prisvest-win64.zip",
                    dest, expected_size=65536 * 3,
                    progress_cb=lambda got, total, spd: seen.append((got, total, spd)),
                )
            self.assertTrue(dest.exists())
            self.assertEqual(dest.stat().st_size, 65536 * 3)
            self.assertGreaterEqual(seen[-1][0], 65536 * 3)

            dest2 = td_p / "pkg2.zip"
            cev = threading.Event()
            with mock.patch.object(updater.urllib.request, "build_opener") as mock_bo:
                mock_bo.return_value.open.return_value = _FakeResp(chunks, cancel_ev=cev)
                with self.assertRaises(updater.UpdateCanceledError):
                    updater._download_to(
                        "https://github.com/Janus-T0/Prisvest/releases/download/v1.1.0/Prisvest-win64.zip",
                        dest2, expected_size=65536 * 3, cancel_event=cev,
                    )
            self.assertFalse(dest2.exists())
            self.assertFalse(dest2.with_name(dest2.name + ".part").exists())

            # Native apply_staged_update: updates changed, skips identical, removes obsolete, preserves user data
            stage = td_p / "stage"
            target = td_p / "target"
            (stage / "_internal").mkdir(parents=True)
            (target / "_internal").mkdir(parents=True)
            (target / "models").mkdir(parents=True)
            (target / "记账" / "data").mkdir(parents=True)
            (target / "backups").mkdir(parents=True)

            (stage / "Prisvest.exe").write_bytes(b"NEW_EXE")
            (target / "Prisvest.exe").write_bytes(b"OLD_EXE")

            (stage / "_internal" / "mod.py").write_bytes(b"new_mod")
            (target / "_internal" / "mod.py").write_bytes(b"old_mod")

            same_stage = stage / "_internal" / "same.dll"
            same_target = target / "_internal" / "same.dll"
            same_stage.write_bytes(b"IDENTICAL_BYTES")
            same_target.write_bytes(b"IDENTICAL_BYTES")
            old_ts = time.time() - 600
            os.utime(same_target, (old_ts, old_ts))
            old_mtime = same_target.stat().st_mtime

            junk = target / "_internal" / "old_junk.dll"
            junk.write_bytes(b"remove_me")

            (target / "data.json").write_text('{"keep":true}', encoding="utf-8")
            (target / "models" / "config.json").write_text('{"cfg":true}', encoding="utf-8")
            (target / "记账" / "rules.json").write_text('{"rules":true}', encoding="utf-8")
            (target / "记账" / "data" / "2026-12.json").write_text('{"tx":1}', encoding="utf-8")
            (target / "backups" / "b.zip").write_bytes(b"zip")

            # Attempt to sneak protected file inside stage (must still be skipped)
            (stage / "data.json").write_text('{"evil":true}', encoding="utf-8")

            updater.apply_staged_update(stage, target, wait_pid=None, launch=False)

            self.assertEqual((target / "Prisvest.exe").read_bytes(), b"NEW_EXE")
            self.assertEqual((target / "_internal" / "mod.py").read_bytes(), b"new_mod")
            self.assertEqual(same_target.stat().st_mtime, old_mtime)
            self.assertFalse(junk.exists())
            self.assertEqual((target / "data.json").read_text(encoding="utf-8"), '{"keep":true}')
            self.assertEqual((target / "models" / "config.json").read_text(encoding="utf-8"), '{"cfg":true}')
            self.assertEqual((target / "记账" / "rules.json").read_text(encoding="utf-8"), '{"rules":true}')
            self.assertEqual((target / "记账" / "data" / "2026-12.json").read_text(encoding="utf-8"), '{"tx":1}')
            self.assertEqual((target / "backups" / "b.zip").read_bytes(), b"zip")

    def test_safeio_recompute_fi_zero_wr_and_old_start_age(self):
        import safeio

        data = {
            "hero": {"fi_base": 100000},
            "projection": {"start_age": 70, "balance": 100000},
            "cashflow": {"income": 120000},
        }
        cfg = {
            "fi": {
                "annual_income": 120000,
                "base_spend": 60000,
                "primary_wr": 0,
                "dynamic_wr": 0,
                "inflation": -1.0,
                "real_return_rate": 0.036,
            }
        }
        safeio.recompute_fi_derived(data, cfg)
        self.assertGreater(data["projection"]["end_age"], data["projection"]["start_age"])
        self.assertGreater(data["hero"]["fi_target"], 0)

    def test_valuation_empty_assets_no_zerodiv(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        import valuation

        empty_data = {"meta": {"as_of": "2026-12-24"}, "assets": [], "signal": {}}
        empty_cfg = {
            "targets": {"equity_ratio": 0.6, "hs300_share_of_equity": 0.5, "dividend_share_of_equity": 0.5},
            "monthly": {"base_equity": 0, "bond": 0},
            "params": {
                "pe_window_label": "近10年",
                "pe_window_months": 120,
                "rebalance_band_pp": 5,
                "rebalance_strong_pp": 10,
                "exit_high_pct": 85,
                "exit_low_pct": 60,
                "enable_l4": False,
                "erp_percentile_bands": [(0, 0.8), (100, 0.4)],
            },
            "constraints": {"bond_locked": False, "bond_lock_note": ""},
        }
        with mock.patch.object(valuation, "DATA", empty_data), \
             mock.patch.object(valuation, "CFG", empty_cfg), \
             mock.patch.object(valuation, "try_fetch", return_value=(None, "offline")), \
             redirect_stdout(io.StringIO()):
            valuation.main()

    def test_http_port_bypass_sec_fetch_site_and_csp(self):
        import threading
        import urllib.error
        import urllib.request
        import serve_dashboard as sd

        srv = sd.create_server(0)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy") or "")
            # Implicit port 80 Origin must NOT match non-80 Host port
            req_port = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/ping",
                headers={"Origin": "http://127.0.0.1"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx1:
                urllib.request.urlopen(req_port, timeout=3)
            self.assertEqual(ctx1.exception.code, 403)
            # Cross-site Sec-Fetch-Site must be blocked
            req_sfs = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/ping",
                headers={"Sec-Fetch-Site": "cross-site"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx2:
                urllib.request.urlopen(req_sfs, timeout=3)
            self.assertEqual(ctx2.exception.code, 403)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_reconcile_trims_lots_and_balances_creates_cash_and_setup_keeps_eq_ratio(self):
        import json
        import tempfile
        from unittest import mock
        import app as app_mod
        import market_data as md
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA = Path(td) / "data.json"
            sd.CFG = Path(td) / "config.json"
            sd.CFG.write_text(json.dumps({"targets": {"equity_ratio": 0.75}}), encoding="utf-8")
            sd.DATA.write_text(json.dumps({
                "hero": {"debt": 0},
                "assets": [{
                    "name": "沪深300", "key": "hs300", "category": "equity", "fund_code": "000311",
                    "shares": 1000.0, "nav": 2.0, "value": 2000.0, "cost": 2000.0,
                    "lots": [{"shares": 1000.0, "nav": 2.0, "date": "2026-12-20", "amount": 2000.0}],
                }],
                "history": [],
            }, ensure_ascii=False), encoding="utf-8")
            try:
                # reconcile trims stale lots
                sd.calibrate({"mode": "reconcile", "fund_code": "000311", "shares": 400.0, "cost": 800.0})
                d1 = json.loads(sd.DATA.read_text(encoding="utf-8"))
                a0 = d1["assets"][0]
                self.assertAlmostEqual(sum(l["shares"] for l in a0["lots"]), 400.0, places=4)
                sd.calibrate({"mode": "reconcile", "fund_code": "000311", "shares": 0.0, "cost": 0.0})
                self.assertNotIn("lots", json.loads(sd.DATA.read_text(encoding="utf-8"))["assets"][0])

                # balances creates cash asset when missing
                sd.calibrate({"mode": "balances", "cash": 5000.0, "debt": 0.0})
                d2 = json.loads(sd.DATA.read_text(encoding="utf-8"))
                self.assertTrue(any(a.get("category") == "cash" and a["value"] == 5000.0 for a in d2["assets"]))

                # setup_init without equity_ratio preserves existing 0.75
                sd.setup_init({"assets": [{"key": "hs300", "name": "沪深300", "category": "equity", "fund_code": "000311", "value": 1000.0}]})
                self.assertAlmostEqual(json.loads(sd.CFG.read_text(encoding="utf-8"))["targets"]["equity_ratio"], 0.75, places=4)
            finally:
                sd.DATA, sd.CFG = old_d, old_c

        # 1-row NAV series must not raise IndexError
        with mock.patch.object(md, "_fund_nav_recent", return_value=[("2026-12-23", 1.2345)]):
            n1, n0, d1, d0 = md.fund_nav_pair("000311")
            self.assertEqual((n1, n0, d1, d0), (1.2345, 1.2345, "2026-12-23", "2026-12-23"))

        # FRESH_SANDBOX must not scan/kill production Prisvest.exe
        with mock.patch.object(app_mod, "FRESH_SANDBOX", True), \
             mock.patch.object(app_mod, "FROZEN", True), \
             mock.patch.object(app_mod, "INSTANCE_FILE", Path(td) / "missing.json"), \
             mock.patch.object(app_mod, "_query_win_processes") as mock_q:
            app_mod._kill_zombie_exes()
            mock_q.assert_not_called()

    def test_updater_redirect_guard_and_actual_zip_size_cap(self):
        import io
        import tempfile
        import zipfile
        import urllib.request
        from unittest import mock
        import updater

        rh = updater._AllowedRedirectHandler()
        req = urllib.request.Request("https://github.com/Janus-T0/Prisvest/releases/latest")
        with self.assertRaises(ValueError):
            rh.redirect_request(req, io.BytesIO(b""), 302, "Found", {}, "https://evil.example.com/Prisvest-win64.zip")

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            zp = td_p / "big.zip"
            with zipfile.ZipFile(zp, "w") as z:
                z.writestr("Prisvest/Prisvest.exe", b"A" * 2048)
            sha = __import__("hashlib").sha256(zp.read_bytes()).hexdigest()
            with mock.patch.object(updater, "MAX_UNCOMPRESSED_BYTES", 512):
                with self.assertRaises(ValueError):
                    updater.stage_update_zip(zp, sha, td_p / "stage")

    def test_market_data_json_cache_roundtrip_df_and_series(self):
        import tempfile
        import pandas as pd
        import market_data as md

        with tempfile.TemporaryDirectory() as td:
            old_c = md.CACHE_DIR
            md.CACHE_DIR = Path(td)
            try:
                idx = pd.to_datetime(["2026-12-20", "2026-12-21"])
                df = pd.DataFrame({"close": [4000.0, 4050.5], "pe": [12.1, None]}, index=idx)
                df.index.name = "date"
                md._save_cache("test_df", df)
                got_df, _ = md._load_cache("test_df")
                self.assertEqual(len(got_df), 2)
                self.assertAlmostEqual(float(got_df.iloc[1]["close"]), 4050.5)
                self.assertTrue(pd.isna(got_df.iloc[1]["pe"]))

                s = pd.Series([1.5, 1.6], index=idx, name="bond10y")
                md._save_cache("test_s", s)
                got_s, _ = md._load_cache("test_s")
                self.assertEqual(len(got_s), 2)
                self.assertAlmostEqual(float(got_s.iloc[0]), 1.5)

                md._save_cache("test_f", 2.345)
                got_f, _ = md._load_cache("test_f")
                self.assertAlmostEqual(got_f, 2.345)
                self.assertEqual(list(Path(td).glob("*.pkl")), [])
            finally:
                md.CACHE_DIR = old_c

    def test_backtest_combined_empty_and_inverted_age_guards(self):
        import pandas as pd
        import backtest_combined as bc

        idx = pd.bdate_range("2020-01-01", periods=30)
        df = pd.DataFrame({"close": [100.0] * 30, "pe": [12.0] * 30}, index=idx)
        res = bc.run_combined(df, df, "2099-01-01")
        self.assertEqual(res["final"], 0.0)
        self.assertIsNone(res["irr"])

        idx_long = pd.bdate_range("2009-01-01", periods=400)
        df_long = pd.DataFrame({"close": [100.0 + i * 0.05 for i in range(400)], "pe": [12.0] * 400}, index=idx_long)
        mc = bc.compute_fi_bootstrap(df_long, df_long, 100000, 12000, 200000, start_age=60, end_age=55, n_sim=10)
        self.assertIn("survival_35", mc)

    def test_app_get_min_size_uses_live_window_dpi(self):
        from unittest import mock
        import app as app_mod

        fake_form = mock.MagicMock()
        fake_form.MinimumSize.Width = 1020
        fake_form.MinimumSize.Height = 680

        fake_u32 = mock.MagicMock()
        fake_u32.GetDpiForWindow.return_value = 120  # 125% DPI on 2K monitor
        fake_windll = mock.MagicMock(user32=fake_u32)

        with mock.patch.object(app_mod.os, "name", "nt"), \
             mock.patch.object(app_mod.ctypes, "windll", fake_windll, create=True):
            self.assertEqual(app_mod.Api._get_min_size(fake_form, 12345), (1275, 850))

    def test_calibrate_blank_profile_persists_assets_and_prevents_phantom_dca(self):
        import json
        import tempfile
        from unittest import mock
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_p = root / "data.json"
            cfg_p = root / "config.json"
            blank = sd._build_blank_data("2026-12-25", {"targets": {"equity_ratio": 0.6}, "fi": {"annual_income": 120000, "base_spend": 60000}})
            data_p.write_text(json.dumps(blank, ensure_ascii=False), encoding="utf-8")
            cfg_p.write_text(json.dumps({"targets": {"equity_ratio": 0.6}, "monthly": {"base_equity": 0, "bond": 0}, "fi": {"annual_income": 120000, "base_spend": 60000}}, ensure_ascii=False), encoding="utf-8")
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA, sd.CFG = data_p, cfg_p
            try:
                sd.calibrate({"mode": "balances", "cash": 5000, "debt": 0})
                d1 = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertEqual(len(d1["assets"]), 1)
                self.assertEqual(d1["assets"][0]["value"], 5000.0)

                data_p.write_text(json.dumps(blank, ensure_ascii=False), encoding="utf-8")
                sd.calibrate({"mode": "emergency", "cash": 3000})
                d2 = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertEqual(len(d2["assets"]), 1)
                self.assertEqual(d2["assets"][0]["value"], 3000.0)

                data_p.write_text(json.dumps(blank, ensure_ascii=False), encoding="utf-8")
                with mock.patch("serve_dashboard.fetch_fund_lsjz", return_value=[("2026-12-23", 1.9), ("2026-12-24", 2.0)]), \
                     mock.patch("serve_dashboard.fetch_fund_info", return_value={"name": "测试沪深300", "key": "equity", "category": "equity", "index": "sh000300", "fee_rate": 0.001}):
                    sd.calibrate({"mode": "add_fund", "fund_code": "000311", "name": "测试沪深300", "key": "equity", "shares": 100, "cost": 200, "dca_amount": 500})
                d3 = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertEqual(len(d3["assets"]), 1)
                self.assertTrue(bool(d3["assets"][0].get("last_dca_month")))
            finally:
                sd.DATA, sd.CFG = old_d, old_c

    def test_setup_init_fund_code_validation_and_recompute_hero_empty(self):
        import json
        import tempfile
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_p = root / "data.json"
            cfg_p = root / "config.json"
            data_p.write_text(json.dumps({"hero": {"debt": 0}, "assets": [{"name": "基金A", "key": "a", "category": "equity", "fund_code": "000311", "value": 1000}], "signal": {"equity_pct": 100.0, "target_pct": 60, "note": "old"}, "history": []}, ensure_ascii=False), encoding="utf-8")
            cfg_p.write_text(json.dumps({"targets": {"equity_ratio": 0.6}}, ensure_ascii=False), encoding="utf-8")
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA, sd.CFG = data_p, cfg_p
            try:
                with self.assertRaises(ValueError):
                    sd.setup_init({"assets": [{"name": "非法代码基金", "category": "equity", "fund_code": "000311&x=1", "value": 1000}]})
                d = {"hero": {"debt": 0}, "assets": [], "signal": {"equity_pct": 80.0, "target_pct": 60, "note": "stale"}}
                sd._recompute_hero(d, {"targets": {"equity_ratio": 0.6}})
                self.assertIsNone(d["signal"]["equity_pct"])
                self.assertEqual(d["signal"]["note"], "")
            finally:
                sd.DATA, sd.CFG = old_d, old_c

    def test_save_preferences_allows_age_over_60_when_not_fire(self):
        import json
        import tempfile
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_p = root / "data.json"
            cfg_p = root / "config.json"
            data_p.write_text(json.dumps({"hero": {"debt": 0}, "assets": [], "projection": {"start_age": 65, "end_age": 90}, "signal": {"target_pct": 60}}, ensure_ascii=False), encoding="utf-8")
            cfg_p.write_text(json.dumps({"targets": {"equity_ratio": 0.6}, "post_fi": {"switch_age": 60, "end_age": 85}, "preferences": {"goal_mode": "none", "enable_invest": True}}, ensure_ascii=False), encoding="utf-8")
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA, sd.CFG = data_p, cfg_p
            try:
                out = sd.save_preferences({"enable_invest": False})
                self.assertTrue(out["ok"])
                self.assertFalse(out["preferences"]["enable_invest"])
            finally:
                sd.DATA, sd.CFG = old_d, old_c

    def test_safeio_backup_isolation_and_fi_zero_income_and_quote_guards(self):
        import tempfile
        from unittest import mock
        import safeio

        with tempfile.TemporaryDirectory() as td:
            bdir = Path(td) / "backups"
            bdir.mkdir()
            old_f = Path(td) / "bond_10y.json"
            old_f.write_text("{}", encoding="utf-8")
            for day in range(1, 14):
                (bdir / f"bond_10y_202612{day:02d}.json").write_text("{}", encoding="utf-8")
            for day in range(1, 5):
                (bdir / f"bond_10y_latest_202612{day:02d}.json").write_text("{}", encoding="utf-8")
            safeio._backup_existing(old_f, backup_dir=bdir, keep=14)
            # 13 old + today(1) = 14 exact backups; bond_10y_latest_* must not evict bond_10y_20261201.json
            self.assertTrue((bdir / "bond_10y_20261201.json").exists())

            nb = Path(td) / "no_bak.json"
            with mock.patch.object(safeio, "_backup_existing") as m_bak:
                safeio.atomic_write_json(nb, {"a": 1}, backup=False)
                self.assertEqual(m_bak.call_count, 0)

        d = {"hero": {"fi_base": 0}, "projection": {"start_age": 76}, "assets": []}
        c = {"fi": {"annual_income": 0, "base_spend": 60000}, "post_fi": {}}
        safeio.recompute_fi_derived(d, c)
        self.assertEqual(d["milestones"][0]["target"], 0)
        self.assertGreaterEqual(d["projection"]["annual_save"], 0)
        self.assertGreaterEqual(c["post_fi"]["start_age"], 76)

        with self.assertRaises(ValueError):
            safeio.fetch_fund_lsjz("000311&x=1")

        # Single malformed quote line (empty chg) must not drop valid symbols
        raw = 'v_sh000300="1~沪深300~000300~4000.00~' + "~" * 28 + '0.50";\nv_usIXIC="1~纳斯达克~IXIC~18000.00~' + "~" * 28 + '";\n'
        with mock.patch.object(safeio, "_http_read_capped", return_value=raw.encode("gbk")):
            q = safeio.fetch_tencent_quotes(["sh000300", "usIXIC"])
        self.assertIn("sh000300", q)
        self.assertEqual(q["usIXIC"][0], 18000.0)
        self.assertEqual(q["usIXIC"][1], 0.0)

        # Single OTC fund timeout must not abort entire batch
        def _fake_read(req, timeout=8, max_bytes=2097152):
            if "050025" in req.full_url:
                raise TimeoutError("timed out")
            return b'{"Datas":{"SGZT":"\\u5f00\\u653e","MAXSG":"100"}}'
        with mock.patch.object(safeio, "_http_read_capped", side_effect=_fake_read):
            rows = safeio.fetch_sp500_otc_limits([("050025", "博时"), ("161125", "易方达")])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["code"], "161125")

    def test_multi_currency_safeio_fx_and_roundtrip_revaluation(self):
        import json
        import tempfile
        from unittest import mock
        import safeio
        import serve_dashboard as sd

        self.assertEqual(safeio.normalize_currency("usd"), "USD")
        self.assertEqual(safeio.normalize_currency("美元"), "USD")
        self.assertEqual(safeio.normalize_currency("港币"), "HKD")
        self.assertEqual(safeio.normalize_currency("RMB"), "CNY")
        self.assertEqual(safeio.normalize_currency("UNKNOWN_CODE"), "CNY")

        fx_cfg = {"fx": {"rates_to_cny": {"USD": 7.0, "HKD": 0.9}, "overrides": {"USD": 7.2}}}
        eff = safeio.effective_fx_to_cny(fx_cfg)
        self.assertAlmostEqual(eff["USD"], 7.2, places=6)
        self.assertAlmostEqual(eff["HKD"], 0.9, places=6)
        self.assertAlmostEqual(safeio.convert_amount(100.0, "USD", "CNY", fx_cfg), 720.0, places=2)
        self.assertAlmostEqual(safeio.convert_amount(720.0, "CNY", "USD", fx_cfg), 100.0, places=2)
        self.assertAlmostEqual(safeio.convert_amount(100.0, "USD", "HKD", fx_cfg), 800.0, places=2)

        # fetch_fx_rates primary (jsDelivr) and fallback (open.er-api.com)
        primary_body = json.dumps({"usd": {"cny": 7.1, "hkd": 7.8, "eur": 0.92, "gbp": 0.79, "jpy": 150.0, "sgd": 1.35, "aud": 1.5, "cad": 1.38, "twd": 32.0}}).encode("utf-8")
        with mock.patch.object(safeio, "_http_read_capped", return_value=primary_body):
            res = safeio.fetch_fx_rates()
        self.assertEqual(res["source"], "jsdelivr")
        self.assertAlmostEqual(res["rates_to_cny"]["USD"], 7.1, places=4)
        self.assertAlmostEqual(res["rates_to_cny"]["HKD"], 7.1 / 7.8, places=4)

        def _fail_primary(req, timeout=8, max_bytes=2097152):
            if "jsdelivr" in req.full_url:
                raise TimeoutError("cdn down")
            return json.dumps({"rates": {"CNY": 7.2, "HKD": 7.8, "EUR": 0.9, "GBP": 0.8, "JPY": 150.0, "SGD": 1.35, "AUD": 1.5, "CAD": 1.4, "TWD": 32.0}}).encode("utf-8")
        with mock.patch.object(safeio, "_http_read_capped", side_effect=_fail_primary):
            res_fb = safeio.fetch_fx_rates()
        self.assertEqual(res_fb["source"], "er-api")
        self.assertAlmostEqual(res_fb["rates_to_cny"]["USD"], 7.2, places=4)

        # Lossless round-trip CNY -> USD -> CNY revaluation & fx API helpers
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_p = root / "data.json"
            cfg_p = root / "config.json"
            data_p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 720.0},
                "assets": [
                    {"key": "eq1", "name": "美股指数", "category": "equity", "currency": "USD",
                     "value": 7200.0, "cost": 7200.0, "orig_value": 1000.0, "orig_cost": 1000.0, "pending": 0.0},
                    {"key": "cash", "name": "现金", "category": "cash", "currency": "CNY",
                     "value": 720.0, "cost": 720.0, "orig_value": 720.0, "orig_cost": 720.0, "pending": 0.0},
                ],
                "dca": {"day": 1, "items": []},
                "projection": {"start_age": 30, "end_age": 60},
                "signal": {"target_pct": 60},
            }, ensure_ascii=False), encoding="utf-8")
            cfg_p.write_text(json.dumps({
                "targets": {"equity_ratio": 0.6},
                "preferences": {"currency": "CNY", "enable_invest": True},
                "fx": {"rates_to_cny": {"USD": 7.2}},
                "fi": {"annual_income": 72000.0, "base_spend": 36000.0},
            }, ensure_ascii=False), encoding="utf-8")
            old_d, old_c = sd.DATA, sd.CFG
            sd.DATA, sd.CFG = data_p, cfg_p
            try:
                out_usd = sd.save_preferences({"currency": "USD"})
                self.assertTrue(out_usd["ok"])
                d_usd = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertAlmostEqual(d_usd["assets"][0]["value"], 1000.0, places=2)
                self.assertAlmostEqual(d_usd["assets"][1]["value"], 100.0, places=2)
                self.assertAlmostEqual(d_usd["hero"]["debt"], 100.0, places=2)

                out_cny = sd.save_preferences({"currency": "CNY"})
                self.assertTrue(out_cny["ok"])
                d_cny = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertAlmostEqual(d_cny["assets"][0]["value"], 7200.0, places=2)
                self.assertAlmostEqual(d_cny["assets"][1]["value"], 720.0, places=2)
                self.assertAlmostEqual(d_cny["hero"]["debt"], 720.0, places=2)

                ov = sd.save_fx_overrides({"overrides": {"USD": 7.5}})
                self.assertTrue(ov["ok"])
                self.assertAlmostEqual(sd.get_fx_state()["rates_to_base"]["USD"], 7.5, places=4)
                self.assertAlmostEqual(sd.get_fx_state()["fx"]["overrides"]["USD"], 7.5, places=4)
                d_ov = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertAlmostEqual(d_ov["assets"][0]["value"], 7500.0, places=2)
            finally:
                sd.DATA, sd.CFG = old_d, old_c

    def test_welcome_complete_with_usd_base_and_mixed_holdings(self):
        import json
        import tempfile
        import serve_dashboard as sd

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_p = root / "data.json"
            cfg_p = root / "config.json"
            rules_p = root / "rules.json"
            old_d, old_c, old_r = sd.DATA, sd.CFG, sd.ROOT
            sd.DATA, sd.CFG, sd.ROOT = data_p, cfg_p, root
            (root / "记账").mkdir()
            (root / "记账" / "rules.example.json").write_text(json.dumps({"spend_categories": ["餐饮"], "income_categories": ["工资"]}), encoding="utf-8")
            (root / "models").mkdir()
            (root / "models" / "config.example.json").write_text(json.dumps({
                "targets": {"equity_ratio": 0.6},
                "monthly": {"base_equity": 0, "bond": 0},
                "preferences": {"currency": "CNY", "enable_invest": True},
                "fx": {"rates_to_cny": {"USD": 7.0, "HKD": 0.9}},
            }), encoding="utf-8")
            try:
                res = sd.welcome_complete({
                    "mode": "full",
                    "currency": "USD",
                    "cash": 1000,
                    "debt": 200,
                    "assets": [
                        {"fund_code": "000311", "name": "沪深300", "category": "equity", "currency": "CNY", "value": 7000, "cost": 7000, "monthly_dca": 0},
                        {"fund_code": "", "name": "US ETF", "category": "equity", "currency": "USD", "value": 500, "cost": 400, "monthly_dca": 0},
                    ],
                })
                self.assertTrue(res["ok"])
                cfg_out = json.loads(cfg_p.read_text(encoding="utf-8"))
                self.assertEqual(cfg_out["preferences"]["currency"], "USD")
                d_out = json.loads(data_p.read_text(encoding="utf-8"))
                by_name = {a["name"]: a for a in d_out["assets"]}
                self.assertAlmostEqual(by_name["US ETF"]["value"], 500.0, places=2)
                self.assertAlmostEqual(by_name["沪深300"]["orig_value"], 7000.0, places=2)
                self.assertEqual(by_name["沪深300"]["currency"], "CNY")
                self.assertGreater(by_name["沪深300"]["value"], 0)
            finally:
                sd.DATA, sd.CFG, sd.ROOT = old_d, old_c, old_r

    def test_global_ticker_lookup_history_and_fx_valuation(self):
        import json
        import tempfile
        from unittest import mock
        import safeio
        import serve_dashboard as sd
        import update_market as um

        for good in ("000311", "VOO", "voo", "2800.HK", "BRK-B", "VWRA.L", "510300.SS"):
            self.assertTrue(safeio.is_valid_asset_code(good), msg=good)
        for bad in ("000311&x=1", "123", "../VOO", ".HK", "VOO..", "-AAPL"):
            self.assertFalse(safeio.is_valid_asset_code(bad), msg=bad)
        self.assertEqual(safeio.normalize_asset_code("voo"), "VOO")
        self.assertEqual(safeio.normalize_asset_code("000311"), "000311")
        self.assertEqual(safeio.infer_ticker_currency("000311"), "CNY")
        self.assertEqual(safeio.infer_ticker_currency("VOO"), "USD")
        self.assertEqual(safeio.infer_ticker_currency("2800.HK"), "HKD")
        self.assertEqual(safeio.infer_ticker_currency("VWRA.L"), "GBP")
        self.assertEqual(safeio.infer_ticker_currency("510300.SS"), "CNY")

        yahoo_voo = json.dumps({
            "chart": {"result": [{
                "meta": {"symbol": "VOO", "shortName": "Vanguard S&P 500 ETF", "currency": "USD", "instrumentType": "ETF"},
                "timestamp": [1798122600, 1798468200],
                "indicators": {"quote": [{"close": [500.0, 505.0]}]},
            }]}
        }).encode("utf-8")
        with mock.patch.object(safeio, "_http_read_capped", return_value=yahoo_voo):
            info = safeio.fetch_fund_info("voo")
            self.assertEqual(info["code"], "VOO")
            self.assertEqual(info["currency"], "USD")
            self.assertEqual(info["category"], "equity")
            self.assertEqual(info["index"], "usINX")
            hist = safeio.fetch_fund_lsjz("VOO")
            self.assertEqual(len(hist), 2)
            self.assertAlmostEqual(hist[-1][1], 505.0, places=2)

        # UK GBp pence must scale by 0.01 to GBP
        yahoo_gbp = json.dumps({
            "chart": {"result": [{
                "meta": {"symbol": "CSPX.L", "shortName": "iShares Core S&P 500", "currency": "GBp", "instrumentType": "ETF"},
                "timestamp": [1798468200],
                "indicators": {"quote": [{"close": [45000.0]}]},
            }]}
        }).encode("utf-8")
        with mock.patch.object(safeio, "_http_read_capped", return_value=yahoo_gbp):
            uk_info = safeio.fetch_fund_info("CSPX.L")
            self.assertEqual(uk_info["currency"], "GBP")
            self.assertEqual(uk_info["index"], "usINX")
            uk_hist = safeio.fetch_fund_lsjz("CSPX.L")
            self.assertAlmostEqual(uk_hist[-1][1], 450.0, places=2)

        # Tencent fallback when Yahoo fails
        def _fake_fb(req, timeout=8, max_bytes=2097152):
            if "yahoo" in req.full_url:
                raise TimeoutError("yahoo blocked")
            if "hk02800" in req.full_url:
                return ('v_hk02800="100~盈富基金~02800~22.80~22.50' + "~" * 26 + '2026/12/29 14:00:00";').encode("gbk")
            return ('v_usVOO="200~标普500ETF~VOO.AM~510.00~505.00' + "~" * 26 + '2026-12-28 16:00:00";').encode("gbk")
        with mock.patch.object(safeio, "_http_read_capped", side_effect=_fake_fb):
            h_voo = safeio.fetch_fund_lsjz("VOO")
            self.assertAlmostEqual(h_voo[-1][1], 510.0, places=2)
            h_hk = safeio.fetch_fund_lsjz("2800.HK")
            self.assertAlmostEqual(h_hk[-1][1], 22.8, places=2)

        self.assertEqual(safeio.infer_global_asset_index("QQQ", "Invesco QQQ Trust"), "usIXIC")
        self.assertEqual(safeio.infer_global_asset_index("2800.HK", "Tracker Fund of Hong Kong"), "hkHSI")
        self.assertEqual(safeio.infer_global_asset_index("510300.SS", ""), "sh000300")
        self.assertIsNone(safeio.infer_global_asset_index("AAPL", "Apple Inc."))
        self.assertIsNone(safeio.infer_global_asset_index("BND", "Vanguard Total Bond Market ETF"))
        self.assertIsNone(safeio.infer_global_asset_index("3033.HK", "CSOP Hang Seng TECH Index ETF"))

        # add_fund + ensure_shares + reconcile with foreign currency ticker VOO while base=CNY
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_p = root / "data.json"
            cfg_p = root / "config.json"
            data_p.write_text(json.dumps({
                "hero": {"gjj": 0, "debt": 0},
                "assets": [{"key": "cash", "name": "现金", "category": "cash", "value": 10000.0}],
                "dca": {"day": 1, "items": []},
                "projection": {"start_age": 30, "end_age": 60},
                "signal": {"target_pct": 60},
            }, ensure_ascii=False), encoding="utf-8")
            cfg_p.write_text(json.dumps({
                "targets": {"equity_ratio": 0.6},
                "preferences": {"currency": "CNY", "enable_invest": True},
                "fx": {"rates_to_cny": {"USD": 7.0}},
            }, ensure_ascii=False), encoding="utf-8")
            old_d, old_c = sd.DATA, sd.CFG
            old_um_cfg = um.CFG
            sd.DATA, sd.CFG = data_p, cfg_p
            um.CFG = {"preferences": {"currency": "CNY"}, "fx": {"rates_to_cny": {"USD": 7.0}}}
            try:
                with mock.patch.object(sd, "fetch_fund_info", return_value={"name": "Vanguard S&P 500 ETF", "currency": "USD", "category": "equity", "key": "overseas", "index": None, "fee_rate": 0.0, "fee_rate_pct": 0.0}), \
                     mock.patch.object(sd, "fetch_fund_lsjz", return_value=[("2026-12-27", 500.0), ("2026-12-28", 510.0)]):
                    sd.calibrate({"mode": "add_fund", "fund_code": "voo", "key": "overseas", "shares": 2, "cost": 1000, "pending": 0, "dca_amount": 0})
                    d_added = json.loads(data_p.read_text(encoding="utf-8"))
                    voo = next(x for x in d_added["assets"] if x.get("fund_code") == "VOO")
                    self.assertEqual(voo["currency"], "USD")
                    self.assertEqual(voo.get("index"), "usINX")
                    self.assertAlmostEqual(voo["orig_value"], 1020.0, places=2)
                    self.assertAlmostEqual(voo["value"], 7140.0, places=2)
                    self.assertAlmostEqual(voo["orig_cost"], 1000.0, places=2)
                    self.assertAlmostEqual(voo["cost"], 7000.0, places=2)
                    self.assertAlmostEqual(voo["yesterday_pnl"], 140.0, places=2)

                    # reconcile updates shares in native USD then converts value back to CNY
                    sd.calibrate({"mode": "reconcile", "fund_code": "VOO", "shares": 3, "cost": 10500})
                    d_rc = json.loads(data_p.read_text(encoding="utf-8"))
                    voo_rc = next(x for x in d_rc["assets"] if x.get("fund_code") == "VOO")
                    self.assertAlmostEqual(voo_rc["orig_value"], 1530.0, places=2)
                    self.assertAlmostEqual(voo_rc["value"], 10710.0, places=2)
                    self.assertAlmostEqual(voo_rc["orig_cost"], 1500.0, places=2)

                # ensure_shares converts CNY value to native USD before dividing by share price
                d_mig = {"assets": [{"name": "VOO", "key": "fund_VOO", "fund_code": "VOO", "currency": "USD", "value": 7000.0, "pending": 0.0}]}
                with mock.patch.object(um, "nav_pair", return_value=(500.0, 495.0, "2026-12-28", "2026-12-27")):
                    um.ensure_shares(d_mig)
                self.assertAlmostEqual(d_mig["assets"][0]["shares"], 2.0, places=4)
            finally:
                sd.DATA, sd.CFG = old_d, old_c
                um.CFG = old_um_cfg

    def test_language_preference_and_html_injection(self):
        import json
        import tempfile
        import safeio
        import serve_dashboard as sd

        self.assertEqual(safeio.normalize_preferences({})["language"], "en")
        self.assertEqual(safeio.normalize_language("en-US"), "en")
        self.assertEqual(safeio.normalize_language("zh-TW"), "zh-CN")
        self.assertEqual(safeio.normalize_language("fr-FR"), "en")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_p = root / "data.json"
            cfg_p = root / "config.json"
            (root / "models").mkdir()
            (root / "models" / "config.example.json").write_text(json.dumps({
                "targets": {"equity_ratio": 0.6},
                "monthly": {"base_equity": 0, "bond": 0},
                "preferences": {"currency": "CNY", "language": "en", "enable_invest": True},
            }), encoding="utf-8")
            old_d, old_c, old_r = sd.DATA, sd.CFG, sd.ROOT
            sd.DATA, sd.CFG, sd.ROOT = data_p, cfg_p, root
            try:
                res = sd.welcome_complete({"mode": "skip"})
                self.assertTrue(res["ok"])
                cfg_out = json.loads(cfg_p.read_text(encoding="utf-8"))
                self.assertEqual(cfg_out["preferences"]["language"], "en")

                html = sd._apply_html_prefs('<!doctype html><html lang="zh-CN"></html>', cfg_out["preferences"])
                self.assertIn('lang="en"', html)
                self.assertIn('data-lang="en"', html)

                sd.save_preferences({"language": "zh-CN"})
                cfg_zh = json.loads(cfg_p.read_text(encoding="utf-8"))
                self.assertEqual(cfg_zh["preferences"]["language"], "zh-CN")
                html_zh = sd._apply_html_prefs('<!doctype html><html lang="zh-CN"></html>', cfg_zh["preferences"])
                self.assertIn('lang="zh-CN"', html_zh)
                self.assertIn('data-lang="zh-CN"', html_zh)
            finally:
                sd.DATA, sd.CFG, sd.ROOT = old_d, old_c, old_r

    def test_v11_audit_fx_pending_dca_overrides_and_legacy_lang(self):
        import json
        import tempfile
        from datetime import date
        from unittest import mock
        import safeio
        import serve_dashboard as sd
        import update_market as um

        # Strict API validators reject substring aliases, unknown lang, and bools
        self.assertEqual(safeio.strict_currency("usd"), "USD")
        self.assertEqual(safeio.strict_currency("foo美元bar"), "")
        self.assertEqual(safeio.strict_currency(True), "")
        self.assertEqual(safeio.strict_language("en-US"), "en")
        self.assertEqual(safeio.strict_language("fr"), "")
        self.assertEqual(safeio.strict_language(False), "")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "models").mkdir()
            data_p = root / "data.json"
            cfg_p = root / "models" / "config.json"
            (root / "models" / "config.example.json").write_text(json.dumps({
                "targets": {"equity_ratio": 0.6},
                "monthly": {"base_equity": 0, "bond": 0},
                "preferences": {"currency": "CNY", "enable_invest": True},
                "fx": {"rates_to_cny": {"USD": 7.0, "EUR": 8.0}},
            }), encoding="utf-8")
            old_d, old_c, old_r, old_um_c = sd.DATA, sd.CFG, sd.ROOT, um.CFG
            sd.DATA, sd.CFG, sd.ROOT = data_p, cfg_p, root
            um.CFG = {"preferences": {"currency": "CNY"}, "fx": {"rates_to_cny": {"USD": 7.0, "EUR": 8.0}}}
            try:
                # 1) Legacy v1.0 config without `language` stays zh-CN
                cfg_p.write_text(json.dumps({
                    "targets": {"equity_ratio": 0.6},
                    "monthly": {"base_equity": 0, "bond": 0},
                    "preferences": {"currency": "CNY", "enable_invest": True},
                    "fx": {"rates_to_cny": {"USD": 7.0, "EUR": 8.0}},
                }), encoding="utf-8")
                data_p.write_text(json.dumps({"meta": {"as_of": "2026-12-01"}, "hero": {"debt": 0}, "assets": []}), encoding="utf-8")
                self.assertEqual(sd._current_prefs()["language"], "zh-CN")

                # 2) add_fund(VOO, pending=100 USD) stores base pending=700, orig_pending=100, pending_orders aligned
                with mock.patch.object(sd, "fetch_fund_info", return_value={"name": "VOO", "currency": "USD", "category": "equity", "key": "overseas", "index": "usINX", "fee_rate": 0.0, "fee_rate_pct": 0.0}), \
                     mock.patch.object(sd, "fetch_fund_lsjz", return_value=[("2026-12-27", 500.0), ("2026-12-28", 500.0)]):
                    sd.calibrate({"mode": "add_fund", "fund_code": "VOO", "key": "equity", "currency": "USD", "shares": 2, "cost": 1100, "pending": 100, "dca_amount": 50})
                d1 = json.loads(data_p.read_text(encoding="utf-8"))
                voo = next(a for a in d1["assets"] if a.get("fund_code") == "VOO")
                self.assertAlmostEqual(voo["pending"], 700.0, places=2)
                self.assertAlmostEqual(voo["orig_pending"], 100.0, places=2)
                self.assertAlmostEqual(voo["pending_orders"][0]["amount"], 700.0, places=2)
                self.assertAlmostEqual(voo["pending_orders"][0]["orig_amount"], 100.0, places=2)
                # DCA item converted from USD 50 -> CNY 350 with orig_amount preserved
                self.assertAlmostEqual(d1["dca"]["items"][0]["amount"], 350.0, places=2)
                self.assertAlmostEqual(d1["dca"]["items"][0]["orig_amount"], 50.0, places=2)

                # 3) settle_pending settles in native USD (100/500 = 0.2 shares) and clears orig_pending
                d1["pending_orders"] = None
                voo["pending_orders"][0]["until"] = "2020-01-02"
                voo["pending_orders"][0]["order_date"] = "2020-01-01"
                with mock.patch.object(um, "nav_since", return_value=(500.0, date(2020, 1, 1))):
                    um.settle_pending(d1, today=date(2026, 12, 29))
                self.assertAlmostEqual(voo["shares"], 2.2, places=4)
                self.assertEqual(voo["pending"], 0)
                self.assertNotIn("orig_pending", voo)
                data_p.write_text(json.dumps(d1), encoding="utf-8")

                # 4) setup_init repeated saves preserve orig_pending and do NOT multiply foreign DCA
                sd.calibrate({"mode": "trade", "fund_code": "VOO", "action": "buy", "amount": 700})
                for _ in range(2):
                    sd.setup_init({"assets": [{"name": "VOO", "fund_code": "VOO", "category": "equity", "currency": "USD", "value": 1200, "cost": 1200, "monthly_dca": 50}]})
                d2 = json.loads(data_p.read_text(encoding="utf-8"))
                voo2 = next(a for a in d2["assets"] if a.get("fund_code") == "VOO")
                self.assertAlmostEqual(voo2["orig_pending"], 100.0, places=2)
                self.assertAlmostEqual(d2["dca"]["items"][0]["amount"], 350.0, places=2)

                # 5) Switch CNY -> USD, edit emergency cash, save FX overrides -> cash MUST NOT revert & EUR unaffected by CNY edit
                sd.save_preferences({"currency": "USD"})
                sd.calibrate({"mode": "emergency", "cash": 5000})
                sd.save_fx_overrides({"overrides": {"CNY": 0.2, "EUR": 1.25}})
                cfg_ov = json.loads(cfg_p.read_text(encoding="utf-8"))
                d3 = json.loads(data_p.read_text(encoding="utf-8"))
                cash3 = next(a for a in d3["assets"] if a.get("category") == "cash")
                self.assertAlmostEqual(cash3["value"], 5000.0, places=2)
                self.assertAlmostEqual(cfg_ov["fx"]["overrides_to_base"]["USD"]["CNY"], 0.2, places=4)
                self.assertAlmostEqual(cfg_ov["fx"]["overrides_to_base"]["USD"]["EUR"], 1.25, places=4)
                # HKD must remain identical to auto rate (0.855/7.0) after overriding CNY under USD
                hkd_rate = safeio.fx_rate("HKD", "USD", cfg_ov)
                self.assertAlmostEqual(hkd_rate, safeio.DEFAULT_FX_TO_CNY["HKD"] / 7.0, places=5)

                # 6) Clearing CNY override when base=USD removes ONLY USD.CNY override, keeping USD.EUR intact
                sd.save_fx_overrides({"overrides": {"CNY": ""}})
                cfg_clr = json.loads(cfg_p.read_text(encoding="utf-8"))
                self.assertNotIn("CNY", (cfg_clr["fx"].get("overrides_to_base") or {}).get("USD", {}))
                self.assertAlmostEqual(safeio.fx_rate("EUR", "USD", cfg_clr), 1.25, places=4)

                # 7) _ensure_nav divides native value by native nav
                fake = {"name": "VOO", "fund_code": "VOO", "currency": "USD", "value": 7000.0, "orig_value": 1000.0, "pending": 0.0}
                d3["assets"].append(fake)
                data_p.write_text(json.dumps(d3), encoding="utf-8")
                with mock.patch.object(sd, "fetch_fund_lsjz", return_value=[("2026-12-28", 500.0)]):
                    # Reset base to CNY for native/base difference check
                    cfg_clr["preferences"]["currency"] = "CNY"
                    cfg_p.write_text(json.dumps(cfg_clr), encoding="utf-8")
                    sd.calibrate({"mode": "trade", "fund_code": "VOO", "action": "sell", "amount": 500})

                # 8) _is_local_request rejects same-site Sec-Fetch-Site and malformed Origin without raising
                class _FakeReq:
                    def __init__(self, headers):
                        self.headers = headers
                self.assertFalse(sd.Handler._is_local_request(_FakeReq({"Host": "127.0.0.1:8765", "Sec-Fetch-Site": "same-site"})))
                self.assertFalse(sd.Handler._is_local_request(_FakeReq({"Host": "127.0.0.1:8765", "Origin": "http://[::1"})))
                self.assertTrue(sd.Handler._is_local_request(_FakeReq({"Host": "127.0.0.1:8765", "Sec-Fetch-Site": "same-origin"})))

                # 9) compute_values infers USD for VOO lacking currency and clears stale nav_index
                um.CFG = {"preferences": {"currency": "CNY"}, "fx": {"rates_to_cny": {"USD": 7.0}}}
                d_cv = {"assets": [{"name": "VOO", "key": "overseas", "fund_code": "VOO", "shares": 2.0, "nav": 500.0, "nav_date": "2026-12-27", "nav_index": 5900.0, "cost": 7000.0, "pending": 0}]}
                with mock.patch.object(um, "nav_index_for", return_value=None):
                    um.compute_values(d_cv, {"overseas": (510.0, 500.0, "2026-12-28", "2026-12-27")}, {})
                self.assertEqual(d_cv["assets"][0]["currency"], "USD")
                self.assertAlmostEqual(d_cv["assets"][0]["value"], 7140.0, places=2)
                self.assertIsNone(d_cv["assets"][0]["nav_index"])

                # 9b) compute_values skips asset with shares=None instead of zeroing value
                d_none_sh = {"assets": [{"name": "VOO", "key": "overseas", "fund_code": "VOO", "shares": None, "value": 7000.0, "pending": 0}]}
                um.compute_values(d_none_sh, {"overseas": (510.0, 500.0, "2026-12-28", "2026-12-27")}, {})
                self.assertAlmostEqual(d_none_sh["assets"][0]["value"], 7000.0, places=2)

                # 10) revalue_data_for_fx converts pending_orders, dca.items, history, pnl, invalidates fi_mc, keeps hold_pnl aligned
                d_fx = {
                    "hero": {"debt": 700.0, "daily_pnl": 7.0},
                    "assets": [{
                        "name": "VOO", "key": "overseas", "fund_code": "VOO", "currency": "USD",
                        "shares": 2.0, "nav": 500.0, "value": 7000.0, "cost": 6300.0, "hold_pnl": 700.0,
                        "yesterday_pnl": 70.0,
                        "pending": 700.0, "orig_pending": 100.0,
                        "pending_orders": [{"amount": 700.0, "orig_amount": 100.0, "order_date": "2026-12-28", "until": "2026-12-29"}],
                    }],
                    "dca": {"day": 1, "items": [{"name": "VOO", "fund_code": "VOO", "amount": 350.0, "orig_amount": 50.0}]},
                    "history": [{"date": "2026-12-28", "net_worth": 6300.0, "fi_base": 7000.0, "debt": 700.0}],
                    "fi_mc": {"age_p50": 45},
                    "projection": {"balance": 6300.0, "start_age": 30, "end_age": 55},
                    "signal": {},
                }
                c_usd = {"preferences": {"currency": "USD"}, "fx": {"rates_to_cny": {"USD": 7.0}}, "monthly": {"base_equity": 350.0, "bond": 0.0}, "fi": {"repay_first_year": 7000.0}}
                safeio.revalue_data_for_fx(d_fx, c_usd, old_base="CNY")
                a_fx = d_fx["assets"][0]
                self.assertAlmostEqual(a_fx["pending"], 100.0, places=2)
                self.assertAlmostEqual(a_fx["pending_orders"][0]["amount"], 100.0, places=2)
                self.assertAlmostEqual(d_fx["dca"]["items"][0]["amount"], 50.0, places=2)
                self.assertAlmostEqual(d_fx["history"][0]["net_worth"], 900.0, places=2)
                self.assertAlmostEqual(a_fx["yesterday_pnl"], 10.0, places=2)
                self.assertAlmostEqual(d_fx["hero"]["daily_pnl"], 1.0, places=2)
                self.assertNotIn("fi_mc", d_fx)
                self.assertAlmostEqual(a_fx["hold_pnl"], round(a_fx["value"] - a_fx["cost"], 2), places=2)

                # 11) revalue_data_for_fx seeds CNY DCA orig_amount when switching CNY -> USD
                d_cny_dca = {
                    "hero": {"debt": 0},
                    "assets": [{"name": "HS300", "key": "hs300", "fund_code": "000311", "value": 7000.0, "cost": 7000.0}],
                    "dca": {"day": 1, "items": [{"name": "HS300", "fund_code": "000311", "amount": 1000.0}]},
                }
                safeio.revalue_data_for_fx(d_cny_dca, {"preferences": {"currency": "USD"}, "fx": {"rates_to_cny": {"USD": 7.0}}}, old_base="CNY")
                self.assertEqual(d_cny_dca["dca"]["items"][0]["currency"], "CNY")
                self.assertAlmostEqual(d_cny_dca["dca"]["items"][0]["orig_amount"], 1000.0, places=2)
                self.assertAlmostEqual(d_cny_dca["dca"]["items"][0]["amount"], 142.86, places=2)

                # 12) calibrate(trade buy) preserves existing value on foreign asset without shares/orig_value
                cfg_p.write_text(json.dumps({"preferences": {"currency": "CNY"}, "fx": {"rates_to_cny": {"USD": 7.0}}}), encoding="utf-8")
                data_p.write_text(json.dumps({"hero": {"debt": 0}, "assets": [{"name": "QQQ", "key": "qqq", "fund_code": "QQQ", "value": 7000.0, "cost": 7000.0, "pending": 0}]}), encoding="utf-8")
                sd.calibrate({"mode": "trade", "fund_code": "QQQ", "action": "buy", "amount": 700.0})
                d_q = json.loads(data_p.read_text(encoding="utf-8"))
                self.assertAlmostEqual(d_q["assets"][0]["orig_value"], 1100.0, places=2)
                self.assertAlmostEqual(d_q["assets"][0]["value"], 7700.0, places=2)

                # 13) save_radars rejects bool thresholds; welcome_complete rejects invalid row currency
                with self.assertRaises(ValueError):
                    sd.save_radars({"radars": [], "min_daily": True})
                with self.assertRaises(ValueError):
                    sd.welcome_complete({"mode": "full", "currency": "USD", "assets": [{"name": "X", "currency": "BTC", "value": 100}]})

                # 14) v1.0 upgrade with data.json ONLY (no config.json) stays zh-CN
                cfg_p.unlink(missing_ok=True)
                self.assertEqual(sd._current_prefs()["language"], "zh-CN")
                # Fresh install (neither cfg nor data) defaults to en
                data_p.unlink(missing_ok=True)
                self.assertEqual(sd._current_prefs()["language"], "en")
                self.assertIn('data-lang="en"', sd.render_welcome())

                # 15) welcome_complete does NOT double-scale an already-USD config
                cfg_p.write_text(json.dumps({
                    "preferences": {"currency": "USD", "language": "en", "custom_goal_amount": 100000},
                    "fi": {"annual_income": 80000, "base_spend": 40000},
                    "params": {"core_spend_alert_monthly": 2000},
                    "fx": {"rates_to_cny": {"USD": 7.0}},
                }), encoding="utf-8")
                sd.welcome_complete({"mode": "full", "currency": "USD", "assets": []})
                cfg_usd2 = json.loads(cfg_p.read_text(encoding="utf-8"))
                self.assertAlmostEqual(cfg_usd2["fi"]["annual_income"], 80000.0, places=2)
                self.assertAlmostEqual(cfg_usd2["params"]["core_spend_alert_monthly"], 2000.0, places=2)
            finally:
                sd.DATA, sd.CFG, sd.ROOT, um.CFG = old_d, old_c, old_r, old_um_c


if __name__ == "__main__":
    unittest.main()
