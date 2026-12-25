# -*- coding: utf-8 -*-
"""交易日收盘后自动刷新行情与净值。

基金净值一般在 20:00 之后才公布，所以每隔 10 分钟重跑一次 update_market.py，
直到当天净值写入 data.json 为止（最晚到 23:40）。非交易日直接退出。
"""
import json
import os
import socket
import subprocess
import sys
import time
from datetime import date, datetime, time as dtime
from pathlib import Path

BASE = Path(__file__).resolve().parent
_root_env = os.environ.get("FINANCE_ROOT")
ROOT = Path(_root_env) if _root_env else BASE.parent
DATA = ROOT / "data.json"
CFG_PATH = ROOT / "models" / "config.json"
UPDATE = BASE / "update_market.py"
LOG = (Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
       / "FinanceModel" / "update.log")
INTERVAL = 600  # 秒
DEADLINE = dtime(23, 40)


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def is_trading_day(day):
    try:
        if socket.getdefaulttimeout() is None:
            socket.setdefaulttimeout(15)
        import akshare as ak
        fn = getattr(ak, "calendar_trade_date_hist_sina", None) \
            or getattr(ak, "tool_trade_date_hist_sina")
        df = fn()
        return str(day) in set(df.iloc[:, 0].astype(str))
    except Exception as e:  # 日历查不到时按工作日处理
        log(f"交易日历查询失败（按工作日处理）: {e}")
        return day.weekday() < 5


def is_primary_writer():
    try:
        cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return True
    host = (cfg.get("primary_writer_host") or "").strip().lower()
    return not host or socket.gethostname().strip().lower() == host


def run_update():
    try:
        r = subprocess.run(
            [sys.executable, "-I", str(UPDATE), "--auto"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=180,
        )
    except subprocess.TimeoutExpired:
        log("update_market 超时（>180 秒）")
        return False
    if r.returncode != 0:
        tail = ((r.stderr or "") + (r.stdout or "")).strip()[-500:]
        log(f"update_market 失败: {tail}")
        return False
    return True


def nav_ready(day_iso):
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
    except Exception as e:
        log(f"读取 data.json 失败: {e}")
        return False
    funds = [
        a for a in data.get("assets", [])
        if a.get("fund_code") and (a.get("shares") or 0) > 0
        and a.get("settlement_days", 1) <= 1
    ]
    return bool(not funds) or all(a.get("nav_date") == day_iso for a in funds)


def main():
    if not DATA.exists():
        log("尚未初始化（缺少 data.json），跳过自动刷新")
        return
    if not is_primary_writer():
        log(f"当前主机 {socket.gethostname()} 不是主写机，跳过")
        return
    today = date.today()
    if not is_trading_day(today):
        log(f"{today} 非交易日，跳过")
        return
    today_iso = today.isoformat()
    deadline = datetime.combine(today, DEADLINE)

    while True:
        ok = run_update()
        if ok and nav_ready(today_iso):
            log(f"完成：{today_iso} 净值已写入")
            return
        if datetime.now() >= deadline:
            log(f"放弃：{today_iso} 净值到 {DEADLINE:%H:%M} 仍未出")
            return
        log(f"{today_iso} 净值未出，{INTERVAL // 60} 分钟后重试")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
