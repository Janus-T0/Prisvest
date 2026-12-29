# -*- coding: utf-8 -*-
"""投资看板与系统控制 API 路由（从 serve_dashboard.py 拆分）。"""
import json
import os
import re
import sys
import threading
from pathlib import Path
from urllib.parse import parse_qs

from safeio import file_lock, is_valid_asset_code, normalize_asset_code


def handle_get(handler, path, parsed, *, updater, frozen, fetch_tencent_quotes, fetch_fund_info=None, is_initialized=None, ledger=None, get_default_core_alert=None, get_fx_state=None):
    if path == "/api/ping":
        handler._json({"ok": True})
        return True

    if path == "/api/fx":
        if not callable(get_fx_state):
            handler._json({"ok": False, "err": "fx api unavailable"}, 503)
            return True
        try:
            handler._json(get_fx_state())
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:200]}, 500)
        return True

    if path == "/api/welcome/status":
        books_months = 0
        if ledger is not None and hasattr(ledger, "all_months"):
            try:
                books_months = len(ledger.all_months())
            except Exception:
                books_months = 0
        core_alert = 5000
        if callable(get_default_core_alert):
            try:
                core_alert = get_default_core_alert()
            except Exception:
                core_alert = 5000
        handler._json({
            "ok": True,
            "initialized": bool(is_initialized()) if callable(is_initialized) else True,
            "books_months": books_months,
            "default_core_alert": core_alert,
        })
        return True

    if path == "/api/fund_info":
        q = parse_qs(parsed.query)
        code = normalize_asset_code((q.get("code") or [""])[0])
        if not is_valid_asset_code(code):
            handler._json({"ok": False, "err": "代码格式无效（需为 6 位基金代码或股票/ETF 代码，如 VOO、2800.HK）"}, 400)
            return True
        if not callable(fetch_fund_info):
            handler._json({"ok": False, "err": "基金查询服务不可用"}, 503)
            return True
        try:
            info = fetch_fund_info(code, timeout=6)
            handler._json({"ok": True, "info": info})
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:200]}, 404)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:200]}, 502)
        return True

    if path == "/api/update/check":
        q = parse_qs(parsed.query)
        force = (q.get("force") or ["0"])[0] == "1"
        res = updater.check_update(force=force)
        res["frozen"] = frozen
        handler._json(res)
        return True

    if path == "/api/update/progress":
        handler._json({"ok": True, **updater.get_update_status()})
        return True

    if path == "/api/quotes":
        q = parse_qs(parsed.query)
        raw_codes = (q.get("codes") or [""])[0]
        codes = [c.strip() for c in raw_codes.split(",") if c.strip()]
        valid = [c for c in codes if re.fullmatch(r"[A-Za-z0-9_]{2,20}", c)][:30]
        if not valid:
            handler._json({"ok": True, "quotes": {}})
            return True
        try:
            raw_q = fetch_tencent_quotes(valid, timeout=6)
            out = {k: {"close": v[0], "chg": v[1]} for k, v in raw_q.items()}
            handler._json({"ok": True, "quotes": out})
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:200]}, 502)
        return True

    return False


def handle_post(
    handler,
    path,
    parsed,
    body,
    *,
    data_path,
    data_lock,
    run_refresh,
    on_wake,
    on_quit,
    updater,
    root,
    setup_init,
    save_radars,
    calibrate,
    load_json_with_example,
    atomic_write_json,
    build_dashboard_data=None,
    save_preferences=None,
    welcome_complete=None,
    dismiss_reconcile=None,
    refresh_fx=None,
    save_fx_overrides=None,
):
    if path == "/api/fx/refresh":
        if not callable(refresh_fx):
            handler._json({"ok": False, "err": "fx api unavailable"}, 503)
            return True
        try:
            handler._json(refresh_fx())
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 502)
        return True
    if path == "/api/fx/save":
        if not callable(save_fx_overrides):
            handler._json({"ok": False, "err": "fx api unavailable"}, 503)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            handler._json(save_fx_overrides(req))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True
    if path == "/api/reconcile/dismiss":
        if not callable(dismiss_reconcile):
            handler._json({"ok": False, "err": "reconcile dismiss api unavailable"}, 503)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            handler._json(dismiss_reconcile(req))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True
    if path == "/api/welcome/complete":
        if not callable(welcome_complete):
            handler._json({"ok": False, "err": "welcome api unavailable"}, 503)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            handler._json(welcome_complete(req))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True
    if path == "/api/refresh":
        q = parse_qs(parsed.query)
        auto = (q.get("auto") or ["0"])[0] == "1"

        def _snap():
            try:
                d = json.loads(data_path.read_text(encoding="utf-8"))
                return (
                    (d.get("market") or {}).get("updated"),
                    (d.get("hero") or {}).get("daily_pnl_date"),
                    (d.get("hero") or {}).get("fi_base"),
                )
            except Exception:
                return None

        with data_lock:
            before = _snap()
        ok, err, skipped = run_refresh(auto=auto)
        if ok:
            with data_lock:
                after = _snap()
                upd = after[0] if after else None
                changed = bool(not skipped and before != after)
                resp = {"ok": True, "updated": upd, "skipped": skipped, "changed": changed}
                if callable(build_dashboard_data) and (not skipped or not auto):
                    resp["data"] = build_dashboard_data()
            handler._json(resp)
        else:
            handler._json({"ok": False, "err": err}, 500)
        return True

    if path == "/api/wake":
        try:
            if callable(on_wake):
                on_wake()
            handler._json({"ok": True})
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/update/apply":
        try:
            app_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else root

            def _quit_soon():
                try:
                    if callable(on_quit):
                        on_quit()
                    else:
                        os._exit(0)
                except Exception:
                    os._exit(0)

            out = updater.start_update_job(app_dir, pid=os.getpid(), on_ready_quit=_quit_soon)
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/update/cancel":
        try:
            handler._json(updater.cancel_update())
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/setup":
        try:
            req = json.loads(body.decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError("请求体必须为 JSON 对象")
            handler._json(setup_init(req))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/radars":
        try:
            req = json.loads(body.decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError("请求体必须为 JSON 对象")
            handler._json(save_radars(req))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/preferences":
        if not callable(save_preferences):
            handler._json({"ok": False, "err": "preferences api unavailable"}, 503)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError("请求体必须为 JSON 对象")
            handler._json(save_preferences(req))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/calibrate":
        try:
            req = json.loads(body.decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError("请求体必须为 JSON 对象")
            handler._json(calibrate(req))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/checklist":
        try:
            req = json.loads(body.decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError("请求体必须为 JSON 对象")
            idx = int(req.get("index"))
            done = bool(req.get("done"))
            with data_lock:
                with file_lock(data_path):
                    data = load_json_with_example(data_path)
                    items = data.get("checklist") or []
                    if idx < 0 or idx >= len(items):
                        raise ValueError("清单索引越界")
                    items[idx]["status"] = "done" if done else "pending"
                    atomic_write_json(data_path, data)
            handler._json({"ok": True, "index": idx, "status": items[idx]["status"]})
        except (ValueError, TypeError) as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    return False
