#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Prisvest —— 桌面应用入口（源码运行 / 打包 exe 通用）。

在本地起一个只读渲染服务（127.0.0.1），再用原生窗口（Edge WebView2 / pywebview）打开。
打包后的目录约定：app\\FinanceBoard\\FinanceBoard.exe
数据保存在项目根目录下，通过 FINANCE_ROOT 定位。
"""
import ctypes
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
_T_BOOT = time.monotonic()
import traceback
import urllib.request
from datetime import datetime
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)

def _resolve_frozen_root(exe_path):
    """兼容仓库内 app\\FinanceBoard\\*.exe 与独立免安装 <DIR>\\Prisvest.exe 两种布局。"""
    exe_dir = Path(exe_path).resolve().parent
    if exe_dir.parent.name.lower() == "app":
        return exe_dir.parent.parent
    return exe_dir


if FROZEN:
    CODE_DIR = Path(sys._MEIPASS)
    _default_root = _resolve_frozen_root(sys.executable)
else:
    CODE_DIR = Path(__file__).resolve().parent
    _default_root = CODE_DIR.parent

ROOT = Path(os.environ.get("FINANCE_ROOT") or _default_root)
os.environ.setdefault("FINANCE_ROOT", str(ROOT))
WEBVIEW2_ARGS = (
    "--proxy-bypass-list=<-loopback>;localhost;127.0.0.1 "
    "--disable-backgrounding-occluded-windows "
    "--disable-renderer-backgrounding "
    "--disable-background-timer-throttling "
    "--disable-features=CalculateNativeWinOcclusion"
)
os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", WEBVIEW2_ARGS)
sys.path.insert(0, str(CODE_DIR))
sys.path.insert(0, str(ROOT / "记账"))

LOCAL = Path(os.environ.get("LOCALAPPDATA", str(CODE_DIR))) / "FinanceModel"
LOG = LOCAL / "app.log"
STATE = LOCAL / "window.json"
INSTANCE_FILE = LOCAL / "instance.json"
ICON = (Path(sys._MEIPASS) if FROZEN else ROOT) / "icon.ico"
APP_TITLE = "Prisvest"

_MUTEX = None


def log(msg):
    try:
        LOCAL.mkdir(parents=True, exist_ok=True)
        if LOG.exists() and LOG.stat().st_size > 200 * 1024:
            tail = LOG.read_text(encoding="utf-8", errors="replace")[-60000:]
            LOG.write_text(tail, encoding="utf-8")
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except OSError:
        pass


class _AppLogHandler(logging.Handler):
    def emit(self, record):
        log(f"pywebview.{record.levelname}: {self.format(record)}")


logging.getLogger("pywebview").setLevel(logging.INFO)
logging.getLogger("pywebview").addHandler(_AppLogHandler())


def _query_win_processes(pid=None, exe_name=None):
    """通过 PowerShell Get-CimInstance 查询进程路径与创建时间（兼容已移除 wmic 的 Windows）。"""
    if os.name != "nt":
        return []
    if pid is not None:
        flt = f"ProcessId = {int(pid)}"
    elif exe_name:
        safe_name = str(exe_name).replace("'", "''")
        flt = f"Name = '{safe_name}'"
    else:
        return []
    ps = (
        f'Get-CimInstance Win32_Process -Filter "{flt}" | '
        "Select-Object ProcessId,ExecutablePath,@{N='Created';E={if($_.CreationDate){([DateTimeOffset]$_.CreationDate).ToUnixTimeSeconds()}else{0}}} | "
        "ConvertTo-Json -Compress"
    )
    r = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    raw = (r.stdout or "").strip()
    if not raw:
        return []
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, list) else [parsed]


def _kill_zombie_exes():
    """清理无窗口残留的本实例僵尸进程（按 PID + 可执行路径/创建时间核验身份后再终止）。"""
    if os.name != "nt":
        return
    my_pid = os.getpid()
    my_exe = str(Path(sys.executable).resolve()).lower()
    target_pid = None
    target_exe = None
    target_created = None
    try:
        if INSTANCE_FILE.exists():
            info = json.loads(INSTANCE_FILE.read_text(encoding="utf-8"))
            pid_v = int(info.get("pid") or 0)
            if pid_v > 0 and pid_v != my_pid:
                target_pid = pid_v
                target_exe = str(info.get("exe") or "").strip().lower() or my_exe
                target_created = info.get("created_at")
    except Exception:
        target_pid = None
    try:
        if target_pid:
            procs = _query_win_processes(pid=target_pid)
            for p in procs:
                proc_path = str(p.get("ExecutablePath") or "").strip().lower()
                if not proc_path or proc_path != target_exe:
                    continue
                if target_created is not None:
                    proc_ts = float(p.get("Created") or 0)
                    if proc_ts > 0 and abs(proc_ts - float(target_created)) > 30:
                        continue
                log(f"kill verified zombie pid={target_pid} exe={proc_path}")
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(target_pid)],
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            return
        if not FROZEN:
            return
        exe_name = Path(sys.executable).name
        for p in _query_win_processes(exe_name=exe_name):
            pid = int(p.get("ProcessId") or 0)
            proc_path = str(p.get("ExecutablePath") or "").strip().lower()
            if pid > 0 and pid != my_pid and proc_path == my_exe:
                log(f"kill zombie {exe_name} pid={pid}")
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid)],
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
    except Exception as e:
        log(f"kill zombie failed: {e}")


def _default_bg_color():
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as k:
                val, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
                if val == 0:
                    return "#000000"
        except Exception:
            pass
    return "#EFEFEF"


def _find_main_window():
    if os.name != "nt":
        return 0
    try:
        u32 = ctypes.windll.user32
        u32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        u32.FindWindowW.restype = ctypes.c_void_p
        return int(u32.FindWindowW(None, APP_TITLE) or 0)
    except Exception:
        return 0


def _activate_hwnd(hwnd):
    if not hwnd or os.name != "nt":
        return
    try:
        u32 = ctypes.windll.user32
        u32.IsIconic.argtypes = [ctypes.c_void_p]
        u32.IsIconic.restype = ctypes.c_bool
        u32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u32.ShowWindow.restype = ctypes.c_bool
        u32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        u32.SetForegroundWindow.restype = ctypes.c_bool
        h = ctypes.c_void_p(hwnd)
        u32.ShowWindow(h, 9 if u32.IsIconic(h) else 5)
        u32.SetForegroundWindow(h)
    except Exception:
        pass


def _write_instance(port):
    try:
        LOCAL.mkdir(parents=True, exist_ok=True)
        INSTANCE_FILE.write_text(
            json.dumps({
                "port": int(port),
                "pid": os.getpid(),
                "exe": str(Path(sys.executable).resolve()),
                "created_at": round(time.time(), 2),
            }),
            encoding="utf-8",
        )
    except Exception:
        pass


def _clear_instance():
    try:
        if INSTANCE_FILE.exists():
            info = json.loads(INSTANCE_FILE.read_text(encoding="utf-8"))
            if info.get("pid") == os.getpid():
                INSTANCE_FILE.unlink()
    except Exception:
        pass


def _try_wake_existing(timeout=1.5):
    try:
        if not INSTANCE_FILE.exists():
            return "missing", None
        info = json.loads(INSTANCE_FILE.read_text(encoding="utf-8"))
        port = int(info.get("port") or 0)
        if not port:
            return "missing", None
    except Exception:
        return "missing", None
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/wake",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req, timeout=timeout) as resp:
            if resp.status == 200 and json.loads(resp.read().decode("utf-8")).get("ok"):
                return "woke", port
    except Exception:
        pass
    return "unresponsive", port


def single_instance():
    """同一时间只允许一个窗口；已有实例时唤醒并切到前台，若卡死/无窗口则自动清理重启。"""
    global _MUTEX
    if os.name != "nt":
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    _MUTEX = k32.CreateMutexW(None, False, "Local\\FinanceBoardApp")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        status, port = _try_wake_existing()
        hwnd = _find_main_window()
        if status == "woke":
            if hwnd:
                _activate_hwnd(hwnd)
            log(f"single_instance: woke existing hwnd={hwnd} port={port}")
            return False
        if status == "unresponsive":
            log(f"single_instance: existing instance unresponsive (port={port}, hwnd={hwnd}), restarting")
            k32.CloseHandle(_MUTEX)
            _MUTEX = None
            _kill_zombie_exes()
            try:
                if INSTANCE_FILE.exists():
                    INSTANCE_FILE.unlink()
            except OSError:
                pass
            time.sleep(0.6)
            _MUTEX = k32.CreateMutexW(None, False, "Local\\FinanceBoardApp")
            return True
        if not hwnd:
            time.sleep(1.5)
            hwnd = _find_main_window()
        if hwnd:
            _activate_hwnd(hwnd)
            log(f"single_instance: activated existing hwnd={hwnd}")
            return False
        log("mutex exists but no window found, cleaning zombie")
        k32.CloseHandle(_MUTEX)
        _MUTEX = None
        _kill_zombie_exes()
        time.sleep(0.8)
        _MUTEX = k32.CreateMutexW(None, False, "Local\\FinanceBoardApp")
    return True


def _enable_high_dpi():
    """Enable Windows Per-Monitor V2 DPI awareness before creating any window."""
    if os.name != "nt":
        return
    try:
        u32 = ctypes.windll.user32
        u32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        u32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
        if u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _get_primary_scale():
    if os.name != "nt":
        return 1.0
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem()
        return dpi / 96.0 if dpi else 1.0
    except Exception:
        return 1.0


def _get_window_hwnd(window=None):
    if os.name != "nt":
        return 0
    try:
        if window is not None and getattr(window, "native", None) is not None:
            return int(window.native.Handle.ToInt64())
    except Exception:
        pass
    try:
        u32 = ctypes.windll.user32
        u32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        u32.FindWindowW.restype = ctypes.c_void_p
        return int(u32.FindWindowW(None, APP_TITLE) or 0)
    except Exception:
        return 0


def _on_screen(x, y):
    try:
        u32 = ctypes.windll.user32
        xv, yv = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)
        wv, hv = u32.GetSystemMetrics(78), u32.GetSystemMetrics(79)
        return xv - 60 <= x <= xv + wv - 120 and yv - 60 <= y <= yv + hv - 120
    except Exception:
        return True


def load_geometry():
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        w, h = int(d["width"]), int(d["height"])
        if w < 900 or h < 600:
            return {}
        physical = bool(d.get("physical"))
        scale = _get_primary_scale() if physical else 1.0
        geo = {
            "width": max(900, int(round(w / scale))),
            "height": max(600, int(round(h / scale))),
        }
        if d.get("x") is not None and d.get("y") is not None:
            x, y = int(d["x"]), int(d["y"])
            if x > -5000 and y > -5000 and _on_screen(x, y):
                geo.update(x=int(round(x / scale)), y=int(round(y / scale)))
                if physical:
                    geo["_phys"] = (x, y, w, h)
        return geo
    except Exception:
        return {}


def write_geometry(window=None, *args):
    if window is None or getattr(window, "_custom_maximized", False):
        return
    try:
        hwnd = _get_window_hwnd(window)
        if hwnd and os.name == "nt":
            u32 = ctypes.windll.user32
            u32.IsIconic.argtypes = [ctypes.c_void_p]
            u32.IsIconic.restype = ctypes.c_bool
            if u32.IsIconic(ctypes.c_void_p(hwnd)):
                return
            import ctypes.wintypes as wt
            rect = wt.RECT()
            u32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.RECT)]
            u32.GetWindowRect.restype = ctypes.c_bool
            if u32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)):
                x, y = int(rect.left), int(rect.top)
                w, h = int(rect.right - rect.left), int(rect.bottom - rect.top)
                if w < 900 or h < 600 or x <= -5000 or y <= -5000:
                    return
                geo = {"x": x, "y": y, "width": w, "height": h, "physical": True}
                LOCAL.mkdir(parents=True, exist_ok=True)
                STATE.write_text(json.dumps(geo), encoding="utf-8")
                return
        x, y, w, h = int(window.x), int(window.y), int(window.width), int(window.height)
        if w < 900 or h < 600 or x <= -5000 or y <= -5000:
            return
        geo = {"x": x, "y": y, "width": w, "height": h}
        LOCAL.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(geo), encoding="utf-8")
    except Exception:
        pass


_save_timer = None


def schedule_save(window=None, *args):
    global _save_timer
    if _save_timer is not None:
        _save_timer.cancel()
    _save_timer = threading.Timer(0.6, write_geometry, args=(window,))
    _save_timer.daemon = True
    _save_timer.start()


def _load_runtime():
    try:
        import webview  # noqa: E402
        import serve_dashboard as srv  # noqa: E402
        import ledger  # noqa: E402
        return webview, srv, ledger
    except Exception:  # pragma: no cover
        log("import failed:\n" + traceback.format_exc())
        raise


def selftest():
    """打包后自检：确认 openpyxl/pypdf 等懒加载依赖和解析器可用。"""
    out = {}
    try:
        import importers
        base = ROOT / "记账" / "原始账单"
        files = sorted(p for p in base.rglob("*")
                       if p.suffix.lower() in (".xlsx", ".csv", ".pdf"))
        for f in files:
            try:
                platform, rows = importers.parse_file(str(f))
                out[f.name] = f"{platform}:{len(rows)}"
            except Exception as e:
                out[f.name] = "ERR:" + repr(e)
    except Exception as e:
        out["importers"] = "ERR:" + repr(e)
    log("selftest " + json.dumps(out, ensure_ascii=False))


_WNDPROC_REF = None
_ORIG_WNDPROC = None


def _enable_taskbar_minimize(hwnd):
    """为 frameless 窗口补回原生窗口样式并拦截 WM_NCCALCSIZE，保留无边框外观同时恢复任务栏最小化/还原与 DWM 动画。"""
    global _WNDPROC_REF, _ORIG_WNDPROC
    if not hwnd or os.name != "nt":
        return
    try:
        import ctypes.wintypes as wt
        u32 = ctypes.windll.user32
        is64 = ctypes.sizeof(ctypes.c_void_p) == 8
        get_ptr = u32.GetWindowLongPtrW if is64 else u32.GetWindowLongW
        set_ptr = u32.SetWindowLongPtrW if is64 else u32.SetWindowLongW
        get_ptr.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_ptr.restype = ctypes.c_ssize_t
        set_ptr.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_ptr.restype = ctypes.c_ssize_t
        u32.CallWindowProcW.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
        ]
        u32.CallWindowProcW.restype = ctypes.c_ssize_t
        u32.SetWindowPos.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
        ]
        u32.SetWindowPos.restype = ctypes.c_bool

        h = ctypes.c_void_p(hwnd)
        if _WNDPROC_REF is None:
            WNDPROC = ctypes.WINFUNCTYPE(
                ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
            )
            _ORIG_WNDPROC = get_ptr(h, -4)  # GWLP_WNDPROC

            def _wndproc(h_win, msg, wp, lp):
                if msg == 0x0083 and wp:  # WM_NCCALCSIZE: 去掉原生标题栏与边框，仅保留客户端区域
                    return 0
                return u32.CallWindowProcW(ctypes.c_void_p(_ORIG_WNDPROC), h_win, msg, wp, lp)

            _WNDPROC_REF = WNDPROC(_wndproc)
            set_ptr(h, -4, ctypes.cast(_WNDPROC_REF, ctypes.c_void_p).value)

        style = get_ptr(h, -16)  # GWL_STYLE
        # WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU
        want = 0x00C00000 | 0x00040000 | 0x00020000 | 0x00010000 | 0x00080000
        new_style = style | want
        if new_style != style:
            set_ptr(h, -16, new_style)

        try:
            class _MARGINS(ctypes.Structure):
                _fields_ = [("left", wt.INT), ("right", wt.INT), ("top", wt.INT), ("bottom", wt.INT)]
            dwm = ctypes.windll.dwmapi
            dwm.DwmExtendFrameIntoClientArea.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MARGINS)]
            dwm.DwmExtendFrameIntoClientArea.restype = ctypes.c_long
            m = _MARGINS(0, 0, 0, 1)
            dwm.DwmExtendFrameIntoClientArea(h, ctypes.byref(m))
        except Exception:
            pass

        u32.SetWindowPos(h, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
    except Exception:
        pass


def _set_dwm_corners(hwnd, rounded=True):
    if not hwnd or os.name != "nt":
        return
    try:
        dwm = ctypes.windll.dwmapi
        dwm.DwmSetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        pref = ctypes.c_int(2 if rounded else 1)
        dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(pref), 4)
        border = ctypes.c_uint(0xFFFFFFFF if rounded else 0xFFFFFFFE)
        dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 34, ctypes.byref(border), 4)
    except Exception:
        pass


class Api:
    """暴露给页面 JS 的原生能力（只在 pywebview 窗口里可用）。"""

    def __init__(self, webview_mod, srv_mod, ledger_mod):
        self._webview = webview_mod
        self._srv = srv_mod
        self._ledger = ledger_mod
        self._is_max = False
        self._pre_max_rect = None
        self._resize_state = None
        self._allowed_import_paths = set()
        self._last_backup_path = None

    def _win_form(self):
        win = self._webview.windows[0] if self._webview.windows else None
        if win is None:
            return None, None, 0
        return win, getattr(win, "native", None), _get_window_hwnd(win)

    @staticmethod
    def _set_rect(hwnd, x, y, w, h):
        if not hwnd or os.name != "nt":
            return
        u32 = ctypes.windll.user32
        u32.SetWindowPos.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
        ]
        u32.SetWindowPos.restype = ctypes.c_bool
        u32.SetWindowPos(ctypes.c_void_p(hwnd), None, int(x), int(y), int(w), int(h), 0x0004 | 0x0010)

    @staticmethod
    def _get_rect(hwnd):
        import ctypes.wintypes as wt
        u32 = ctypes.windll.user32
        rect = wt.RECT()
        u32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.RECT)]
        u32.GetWindowRect.restype = ctypes.c_bool
        if u32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)):
            return (int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top))
        return None

    @staticmethod
    def _get_cursor():
        import ctypes.wintypes as wt
        pt = wt.POINT()
        u32 = ctypes.windll.user32
        u32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
        u32.GetCursorPos.restype = ctypes.c_bool
        u32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)

    def win_minimize(self):
        _, form, _ = self._win_form()
        if form is None:
            return
        import System.Windows.Forms as WinForms
        form.BeginInvoke(WinForms.MethodInvoker(lambda: setattr(form, "WindowState", WinForms.FormWindowState.Minimized)))

    def win_toggle_max(self):
        win, form, hwnd = self._win_form()
        if form is None or not hwnd:
            return {"maximized": self._is_max}
        import System.Windows.Forms as WinForms
        target_max = not self._is_max

        def _apply():
            if target_max:
                self._pre_max_rect = self._get_rect(hwnd)
                wa = WinForms.Screen.FromHandle(form.Handle).WorkingArea
                self._is_max = True
                win._custom_maximized = True
                _set_dwm_corners(hwnd, rounded=False)
                self._set_rect(hwnd, wa.X, wa.Y, wa.Width, wa.Height)
            else:
                self._is_max = False
                win._custom_maximized = False
                _set_dwm_corners(hwnd, rounded=True)
                if self._pre_max_rect:
                    self._set_rect(hwnd, *self._pre_max_rect)

        form.BeginInvoke(WinForms.MethodInvoker(_apply))
        return {"maximized": target_max}

    def win_close(self):
        _, form, _ = self._win_form()
        if form is None:
            return
        import System.Windows.Forms as WinForms
        form.BeginInvoke(WinForms.MethodInvoker(form.Close))

    def win_drag(self):
        win, form, hwnd = self._win_form()
        if form is None or not hwnd or os.name != "nt":
            return
        import System.Windows.Forms as WinForms

        def _do():
            if self._is_max and self._pre_max_rect:
                _, _, w, h = self._pre_max_rect
                cx, cy = self._get_cursor()
                self._is_max = False
                win._custom_maximized = False
                _set_dwm_corners(hwnd, rounded=True)
                self._set_rect(hwnd, cx - w // 2, cy - 16, w, h)
                try:
                    win.evaluate_js("window._syncWinMax && window._syncWinMax(false)")
                except Exception:
                    pass
            u32 = ctypes.windll.user32
            u32.ReleaseCapture()
            u32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            u32.SendMessageW.restype = ctypes.c_ssize_t
            u32.SendMessageW(ctypes.c_void_p(hwnd), 0x00A1, ctypes.c_void_p(2), ctypes.c_void_p(0))

        form.BeginInvoke(WinForms.MethodInvoker(_do))

    def win_resize_begin(self, edge):
        if self._is_max:
            return False
        _, _, hwnd = self._win_form()
        rect = self._get_rect(hwnd) if hwnd else None
        if not rect:
            return False
        self._resize_state = (str(edge), self._get_cursor(), rect)
        return True

    def win_resize_move(self):
        if not self._resize_state or self._is_max:
            return
        _, _, hwnd = self._win_form()
        if not hwnd:
            return
        edge, (sx, sy), (rx, ry, rw, rh) = self._resize_state
        cx, cy = self._get_cursor()
        dx, dy = cx - sx, cy - sy
        nx, ny, nw, nh = rx, ry, rw, rh
        min_w, min_h = 960, 640
        if "e" in edge:
            nw = max(min_w, rw + dx)
        if "s" in edge:
            nh = max(min_h, rh + dy)
        if "w" in edge:
            nw = max(min_w, rw - dx)
            nx = rx + (rw - nw)
        if "n" in edge:
            nh = max(min_h, rh - dy)
            ny = ry + (rh - nh)
        self._set_rect(hwnd, nx, ny, nw, nh)

    def pick_and_import(self):
        win = self._webview.windows[0]
        paths = win.create_file_dialog(
            self._webview.OPEN_DIALOG,
            allow_multiple=True,
            file_types=("账单文件 (*.csv;*.xlsx;*.zip;*.pdf)", "所有文件 (*.*)"),
        )
        if not paths:
            return {"ok": False, "canceled": True}
        plist = list(paths)
        for p in plist:
            try:
                self._allowed_import_paths.add(str(Path(p).resolve()))
            except OSError:
                self._allowed_import_paths.add(str(p))
        try:
            rep = self._ledger.import_files(plist)
            if rep.get("ok") and rep.get("added"):
                self._srv.sync_cashflow_actual()
            return rep
        except Exception as e:
            log("import failed:\n" + traceback.format_exc())
            return {"ok": False, "err": str(e)[:300]}

    def import_paths(self, paths, passwords=None):
        if not isinstance(paths, list) or not paths:
            return {"ok": False, "err": "未指定导入文件"}
        if passwords is not None and not isinstance(passwords, dict):
            return {"ok": False, "err": "密码参数格式无效"}
        valid_paths = []
        for p in paths:
            try:
                rp = str(Path(p).resolve())
            except OSError:
                return {"ok": False, "err": "文件路径无效"}
            if rp not in self._allowed_import_paths and str(p) not in self._allowed_import_paths:
                return {"ok": False, "err": "文件路径未授权"}
            valid_paths.append(str(p))
        try:
            rep = self._ledger.import_files(valid_paths, passwords=passwords or {})
            if rep.get("ok") and rep.get("added"):
                self._srv.sync_cashflow_actual()
            return rep
        except Exception as e:
            log("import failed:\n" + traceback.format_exc())
            return {"ok": False, "err": str(e)[:300]}

    def export_backup(self):
        win = self._webview.windows[0] if self._webview.windows else None
        if win is None:
            return {"ok": False, "err": "主窗口未就绪"}
        fname = f"prisvest_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
        desktop = Path.home() / "Desktop"
        default_dir = str(desktop) if desktop.exists() else str(Path.home())
        try:
            picked = win.create_file_dialog(
                self._webview.SAVE_DIALOG,
                directory=default_dir,
                save_filename=fname,
                file_types=("ZIP 备份文件 (*.zip)", "所有文件 (*.*)"),
            )
        except Exception as e:
            log("export_backup dialog failed:\n" + traceback.format_exc())
            return {"ok": False, "err": f"无法打开保存窗口：{str(e)[:200]}"}
        if not picked:
            return {"ok": False, "canceled": True}
        target = picked[0] if isinstance(picked, (list, tuple)) else str(picked)
        if not target:
            return {"ok": False, "canceled": True}
        dest = Path(target)
        if dest.suffix.lower() != ".zip":
            dest = dest.with_suffix(".zip")
        try:
            import routes_books as _rb
            mail_cfg_p = None
            try:
                import mail_sync as _ms
                if hasattr(_ms, "config_path"):
                    mail_cfg_p = _ms.config_path()
            except Exception:
                pass
            zip_bytes = _rb.build_sanitized_backup_zip(
                self._srv.DATA.parent, self._ledger, mail_cfg_path=mail_cfg_p
            )
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(zip_bytes)
            resolved = str(dest.resolve())
            self._last_backup_path = resolved
            return {"ok": True, "path": resolved, "name": dest.name, "size": len(zip_bytes)}
        except Exception as e:
            log("export_backup failed:\n" + traceback.format_exc())
            return {"ok": False, "err": str(e)[:300]}

    def reveal_backup(self):
        p = self._last_backup_path
        if not p or not Path(p).exists():
            return {"ok": False, "err": "未找到最近导出的备份文件"}
        try:
            if os.name == "nt":
                subprocess.Popen(["explorer", "/select,", str(p)])
            else:
                subprocess.Popen(["open", "-R", str(p)])
            return {"ok": True}
        except Exception as e:
            log("reveal_backup failed:\n" + traceback.format_exc())
            return {"ok": False, "err": str(e)[:200]}


def start_server(srv):
    httpd = srv.create_server(0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    for _ in range(20):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.05)
    return httpd, port


def main():
    _enable_high_dpi()
    if not single_instance():
        return
    t0 = time.monotonic()
    webview, srv, ledger = _load_runtime()
    t_imp = time.monotonic() - t0
    t_srv0 = time.monotonic()
    httpd, port = start_server(srv)
    t_srv = time.monotonic() - t_srv0
    _write_instance(port)
    url = f"http://127.0.0.1:{port}/"
    geo = load_geometry()
    phys_rect = geo.pop("_phys", None)
    kwargs = dict(
        width=geo.get("width", 1460),
        height=geo.get("height", 940),
        min_size=(1020, 680),
        frameless=True,
        easy_drag=False,
        background_color=_default_bg_color(),
        js_api=Api(webview, srv, ledger),
    )
    if "x" in geo:
        kwargs.update(x=geo["x"], y=geo["y"])
    window = webview.create_window(APP_TITLE, url, **kwargs)

    loaded_ev = threading.Event()
    closed_ev = threading.Event()
    last_active_ts = [time.monotonic()]
    process_failed = [False]
    was_minimized = [False]
    wv_hooks_attached = [False]
    reload_times = []
    sys_hooks = []

    def _recover_webview(reason, allow_reload=False):
        if closed_ev.is_set():
            return
        form = getattr(window, "native", None)
        if form is None:
            return
        try:
            import System.Windows.Forms as WinForms

            def _run():
                if closed_ev.is_set():
                    return
                try:
                    wv = getattr(form, "webview", None)
                    if reason == "wake":
                        if form.WindowState == WinForms.FormWindowState.Minimized:
                            form.WindowState = WinForms.FormWindowState.Normal
                        form.Show()
                        form.Activate()
                    if wv is not None:
                        wv.Visible = False
                        wv.Visible = True
                        core = getattr(wv, "CoreWebView2", None)
                        if process_failed[0] or allow_reload:
                            process_failed[0] = False
                            if core is not None:
                                core.Reload()
                            else:
                                window.load_url(url)
                            log(f"webview recovered ({reason}): reload")
                        else:
                            wv.Focus()
                            log(f"webview recovered ({reason}): repaint")
                    last_active_ts[0] = time.monotonic()
                except Exception as e:
                    log(f"webview recover ({reason}) failed: {e}")

            form.BeginInvoke(WinForms.MethodInvoker(_run))
        except Exception as e:
            log(f"webview recover invoke ({reason}) failed: {e}")

    def _attach_webview_hooks():
        if wv_hooks_attached[0] or os.name != "nt":
            return
        form = getattr(window, "native", None)
        if form is None:
            return
        wv_hooks_attached[0] = True
        try:
            import System.Windows.Forms as WinForms
            from Microsoft.Win32 import SystemEvents

            def _on_process_failed(sender, args):
                kind = str(getattr(args, "ProcessFailedKind", "unknown"))
                log(f"webview ProcessFailed: {kind}")
                process_failed[0] = True
                now = time.monotonic()
                reload_times[:] = [t for t in reload_times if now - t < 60.0]
                if len(reload_times) < 3:
                    reload_times.append(now)
                    threading.Timer(0.3, _recover_webview, args=("process_failed", True)).start()

            def _on_resize(sender, args):
                try:
                    is_min = form.WindowState == WinForms.FormWindowState.Minimized
                    if was_minimized[0] and not is_min:
                        was_minimized[0] = False
                        _recover_webview("restore", allow_reload=(time.monotonic() - last_active_ts[0] > 300))
                    else:
                        was_minimized[0] = is_min
                except Exception:
                    pass

            def _on_activated(sender, args):
                last_active_ts[0] = time.monotonic()

            def _on_power(sender, args):
                if str(getattr(args, "Mode", "")) == "Resume":
                    _recover_webview("power_resume", allow_reload=process_failed[0])

            def _on_session(sender, args):
                if str(getattr(args, "Reason", "")) == "SessionUnlock":
                    _recover_webview("session_unlock", allow_reload=process_failed[0])

            wv = getattr(form, "webview", None)
            core = getattr(wv, "CoreWebView2", None) if wv is not None else None
            if core is not None:
                core.ProcessFailed += _on_process_failed
            form.Resize += _on_resize
            form.Activated += _on_activated
            SystemEvents.PowerModeChanged += _on_power
            SystemEvents.SessionSwitch += _on_session
            sys_hooks.append(("PowerModeChanged", _on_power))
            sys_hooks.append(("SessionSwitch", _on_session))
        except Exception as e:
            log(f"attach_webview_hooks failed: {e}")

    def _detach_sys_hooks():
        if not sys_hooks or os.name != "nt":
            return
        try:
            from Microsoft.Win32 import SystemEvents
            for name, handler in sys_hooks:
                try:
                    if name == "PowerModeChanged":
                        SystemEvents.PowerModeChanged -= handler
                    elif name == "SessionSwitch":
                        SystemEvents.SessionSwitch -= handler
                except Exception:
                    pass
            sys_hooks.clear()
        except Exception:
            pass

    srv.ON_WAKE = lambda: _recover_webview("wake", allow_reload=(time.monotonic() - last_active_ts[0] > 60))
    srv.ON_QUIT = lambda: window.destroy()

    def _on_loaded(*_):
        if not loaded_ev.is_set():
            loaded_ev.set()
            _attach_webview_hooks()
            log(
                f"first page loaded in {time.monotonic() - t0:.2f}s "
                f"(boot={time.monotonic() - _T_BOOT:.2f}s, import={t_imp:.2f}s, server={t_srv:.2f}s)"
            )
        else:
            log("page navigated")

    def _on_closed(*_):
        closed_ev.set()
        srv.ON_WAKE = None
        srv.ON_QUIT = None
        _detach_sys_hooks()
        _clear_instance()
        write_geometry(window)
        threading.Timer(1.5, os._exit, args=(0,)).start()

    def _watchdog():
        if not loaded_ev.wait(4.0) and not closed_ev.is_set():
            log("watchdog: page not loaded after 4s, retrying load_url")
            try:
                window.load_url(url)
            except Exception as e:
                log(f"watchdog retry1 failed: {e}")
        if not loaded_ev.wait(5.0) and not closed_ev.is_set():
            log("watchdog: page still not loaded after 9s, retrying load_url")
            try:
                window.load_url(url)
            except Exception as e:
                log(f"watchdog retry2 failed: {e}")

    shown_applied = [False]

    def _on_shown(*_):
        if os.name == "nt" and not shown_applied[0]:
            shown_applied[0] = True
            hwnd = _get_window_hwnd(window)
            if hwnd:
                _enable_taskbar_minimize(hwnd)
                _set_dwm_corners(hwnd, rounded=True)
                if phys_rect:
                    try:
                        Api._set_rect(hwnd, phys_rect[0], phys_rect[1], phys_rect[2], phys_rect[3])
                    except Exception:
                        pass

    window.events.shown += _on_shown
    window.events.loaded += _on_loaded
    window.events.resized += schedule_save
    window.events.moved += schedule_save
    window.events.closing += lambda *_: write_geometry(window)
    window.events.closed += _on_closed
    threading.Thread(target=_watchdog, daemon=True).start()

    webview.start(
        icon=str(ICON) if ICON.exists() else None,
        private_mode=False,
        storage_path=str(LOCAL / "webview"),
    )
    srv.ON_WAKE = None
    _detach_sys_hooks()
    _clear_instance()
    try:
        httpd.server_close()
    except Exception:
        pass
    if _MUTEX and os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle.restype = ctypes.c_int
            k32.CloseHandle(ctypes.c_void_p(_MUTEX))
        except Exception:
            pass
    os._exit(0)


def _check_bundle():
    """打包冒烟自检：验证桌面端与行情刷新所需依赖均可导入。"""
    mods = (
        "webview", "serve_dashboard", "routes_invest", "routes_books", "routes_mail",
        "ledger", "ledger_classify", "ledger_analytics", "importers", "mail_sync",
        "openpyxl", "pypdf", "cryptography.hazmat.primitives.ciphers",
        "update_market", "market_data", "pandas", "akshare",
    )
    missing = []
    for name in mods:
        try:
            __import__(name)
        except Exception as e:
            missing.append(f"{name}:{e!r}")
    if missing:
        log("check_bundle FAILED " + "; ".join(missing))
        if sys.stdout is not None:
            print("BUNDLE_FAIL " + "; ".join(missing))
        sys.exit(1)
    log("check_bundle BUNDLE_OK")
    if sys.stdout is not None:
        print("BUNDLE_OK")


def _run_embedded_update_market():
    """内置子进程入口：在独立 exe 内直接运行 update_market.py，无需本机 Python/venv。"""
    os.environ.setdefault("FINANCE_ROOT", str(ROOT))
    sys.argv = [sys.argv[0]] + [a for a in sys.argv[1:] if a != "--update-market"]
    import update_market  # noqa: E402
    update_market.main()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    if "--check-bundle" in sys.argv:
        _check_bundle()
        sys.exit(0)
    if "--update-market" in sys.argv:
        try:
            _run_embedded_update_market()
            sys.exit(0)
        except Exception:
            log("update-market failed:\n" + traceback.format_exc())
            raise
    log("start %s frozen=%s" % (__file__, FROZEN))
    try:
        main()
    except Exception:
        log("unhandled:\n" + traceback.format_exc())
        raise
