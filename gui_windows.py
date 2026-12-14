"""Windows backend: live Proteus 8.6 window control, simulation control, and screenshot capture."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import time
from typing import Any

from PIL import Image
import pyautogui
import pygetwindow as gw
import pyperclip
import win32gui
import win32ui

from env import find_proteus_home
from gui_common import backup_pdsprj, capture_region, save_screenshot  # noqa: F401 (re-exported)

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.05

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _get_process_name(hwnd: int) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(handle)
    return ""


def list_proteus_windows() -> list[dict[str, Any]]:
    """List all visible top-level windows belonging to Proteus (main window, Oscilloscope, Virtual Terminal, dialogs)."""
    out: list[dict[str, Any]] = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        proc = _get_process_name(hwnd)
        if proc not in {"pds.exe", "isis.exe"}:
            return
        title = win32gui.GetWindowText(hwnd).strip()
        if not title:
            return
        cls = win32gui.GetClassName(hwnd)
        l, t, r, b = win32gui.GetWindowRect(hwnd)
        if r - l <= 0 or b - t <= 0:
            return
        out.append({
            "hwnd": hwnd,
            "title": title,
            "class": cls,
            "left": l,
            "top": t,
            "width": r - l,
            "height": b - t,
        })

    win32gui.EnumWindows(cb, None)
    out.sort(key=lambda w: w["width"] * w["height"], reverse=True)
    return out


def _find_proteus_window(window_filter: str = "") -> gw.Win32Window:
    wf = window_filter.strip().lower()
    candidates: list[tuple[int, gw.Win32Window]] = []
    for win in gw.getAllWindows():
        title = (win.title or "").strip()
        if not title:
            continue
        hwnd = getattr(win, "_hWnd", 0)
        proc = _get_process_name(hwnd) if hwnd else ""
        is_pds = proc in {"pds.exe", "isis.exe"}
        tl = title.lower()
        if wf:
            if wf in tl and (is_pds or "proteus" in tl):
                area = max(0, win.width) * max(0, win.height)
                candidates.append(((10_000_000 if is_pds else 0) + area, win))
            continue
        is_proteus_title = (
            ("proteus 8" in tl or "isis" in tl)
            and "antigravity" not in tl
            and "visual studio" not in tl
            and "powershell" not in tl
        )
        if is_pds or is_proteus_title:
            area = max(0, win.width) * max(0, win.height)
            candidates.append(((10_000_000 if is_pds else 0) + area, win))
    if not candidates:
        raise RuntimeError(
            "Proteus window not found." + (f" (filter={window_filter!r})" if wf else " Make sure PDS.EXE is running.")
        )
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def _bring_to_front(win: gw.Win32Window, maximize: bool = False) -> None:
    hwnd = getattr(win, "_hWnd", 0)
    if win.isMinimized:
        win.restore()
        time.sleep(0.15)
    if maximize and not win.isMaximized:
        win.maximize()
        time.sleep(0.18)

    fg_hwnd = user32.GetForegroundWindow()
    if fg_hwnd and _get_process_name(fg_hwnd) in {"pds.exe", "isis.exe"} and not maximize:
        return

    target_hwnd = user32.GetLastActivePopup(hwnd) if hwnd else 0
    if not target_hwnd:
        target_hwnd = hwnd
    if target_hwnd:
        if user32.IsIconic(target_hwnd):
            user32.ShowWindow(target_hwnd, 9)
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)
            user32.SetForegroundWindow(target_hwnd)
            user32.AttachThreadInput(cur_tid, fg_tid, False)
        else:
            user32.SetForegroundWindow(target_hwnd)
    else:
        try:
            win.activate()
        except Exception:
            pass
    time.sleep(0.15)


def launch_proteus(project_path: str = "", wait_ready: bool = True, timeout_sec: float = 15.0) -> dict[str, Any]:
    """Launch Proteus 8 (PDS.EXE), optionally opening a .pdsprj file and waiting for Schematic Capture."""
    home = find_proteus_home()
    pds_exe = home / "BIN" / "PDS.EXE"
    if not pds_exe.exists():
        raise FileNotFoundError(f"PDS.EXE not found at {pds_exe}")

    args = [str(pds_exe)]
    expected_stem = ""
    if project_path.strip():
        proj = Path(project_path.strip()).resolve()
        if not proj.exists():
            raise FileNotFoundError(f"Project file not found: {proj}")
        args.append(str(proj))
        expected_stem = proj.stem.lower()

    proc = subprocess.Popen(
        args,
        cwd=str(pds_exe.parent),
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )

    ready = False
    windows: list[dict[str, Any]] = []
    if wait_ready:
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            time.sleep(0.4)
            windows = list_proteus_windows()
            if expected_stem:
                if any(expected_stem in w["title"].lower() and "schematic capture" in w["title"].lower() for w in windows):
                    ready = True
                    time.sleep(0.8)
                    break
            else:
                if any("proteus 8" in w["title"].lower() for w in windows):
                    ready = True
                    time.sleep(0.8)
                    break
        windows = list_proteus_windows()

    dialogs = [w for w in windows if w["class"] == "#32770"]
    return {
        "pid": proc.pid,
        "args": args,
        "ready": ready,
        "windows": windows,
        "dialogs": dialogs,
    }


def close_proteus(save: bool = False) -> dict[str, Any]:
    """Close running Proteus 8 windows cleanly (optionally saving with Ctrl+S first)."""
    wins = list_proteus_windows()
    if not wins:
        return {"closed": False, "reason": "No running Proteus windows found."}
    if save:
        try:
            win = _find_proteus_window()
            _bring_to_front(win)
            pyautogui.hotkey("ctrl", "s")
            time.sleep(0.8)
        except Exception:
            pass
    # Send WM_CLOSE to main window first, then fallback to taskkill if still alive
    for w in wins:
        try:
            win32gui.PostMessage(w["hwnd"], 0x0010, 0, 0)  # WM_CLOSE
        except Exception:
            pass
    time.sleep(0.8)
    remaining = list_proteus_windows()
    if remaining:
        subprocess.run(["taskkill", "/F", "/IM", "PDS.EXE"], capture_output=True)
    return {"closed": True, "saved": save, "forced": bool(remaining)}


def focus_proteus(maximize: bool = True, window_filter: str = "") -> dict[str, Any]:
    win = _find_proteus_window(window_filter)
    _bring_to_front(win, maximize=maximize)
    win = _find_proteus_window(window_filter)
    return {
        "title": win.title,
        "left": int(win.left),
        "top": int(win.top),
        "width": int(win.width),
        "height": int(win.height),
    }


def _capture_printwindow(hwnd: int, width: int, height: int) -> Image.Image:
    hwnd_dc = win32gui.GetWindowDC(hwnd)
    mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
    save_dc = mfc_dc.CreateCompatibleDC()
    save_bmp = win32ui.CreateBitmap()
    save_bmp.CreateCompatibleBitmap(mfc_dc, width, height)
    save_dc.SelectObject(save_bmp)
    try:
        res = user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 2)
        if not res:
            user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 0)
        bmpinfo = save_bmp.GetInfo()
        bmpstr = save_bmp.GetBitmapBits(True)
        img = Image.frombuffer(
            "RGB",
            (bmpinfo["bmWidth"], bmpinfo["bmHeight"]),
            bmpstr,
            "raw",
            "BGRX",
            0,
            1,
        )
        return img.convert("RGBA")
    finally:
        win32gui.DeleteObject(save_bmp.GetHandle())
        save_dc.DeleteDC()
        mfc_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hwnd_dc)


def screenshot_proteus(
    out_path: str = "",
    with_grid: bool = False,
    grid_step: int = 50,
    window_filter: str = "",
) -> dict[str, Any]:
    """Capture a live Proteus window (or simulation popup like Oscilloscope/Virtual Terminal)."""
    win = _find_proteus_window(window_filter)
    _bring_to_front(win, maximize=(not window_filter.strip()))
    win = _find_proteus_window(window_filter)
    left, top, width, height = int(win.left), int(win.top), int(win.width), int(win.height)
    if width <= 0 or height <= 0:
        raise RuntimeError(f"Invalid window size: {width}x{height}")

    method = "mss"
    try:
        canvas = capture_region(left, top, width, height)
    except Exception:
        method = "printwindow"
        canvas = _capture_printwindow(getattr(win, "_hWnd", 0), width, height)

    dst = save_screenshot(canvas, out_path, with_grid, grid_step)
    return {
        "path": str(dst),
        "method": method,
        "title": win.title,
        "width": width,
        "height": height,
        "with_grid": with_grid,
    }


def sim_control(action: str) -> dict[str, Any]:
    """Control Proteus VSM simulation: 'play' (F12), 'pause' (Pause), 'stop' (Shift+F12), 'step' (F10)."""
    import win32con

    act = action.strip().lower()
    vk_map = {
        "play": (win32con.VK_F12, False),
        "run": (win32con.VK_F12, False),
        "start": (win32con.VK_F12, False),
        "pause": (win32con.VK_PAUSE, False),
        "stop": (win32con.VK_F12, True),
        "step": (win32con.VK_F10, False),
    }
    if act not in vk_map:
        raise ValueError(f"Unknown action {action!r}. Choose one of: play, pause, stop, step.")
    win = _find_proteus_window()
    _bring_to_front(win)
    vk, need_shift = vk_map[act]
    # Use Win32 keybd_event directly (immune to mouse-corner PyAutoGUI FailSafe!)
    KEYEVENTF_KEYUP = 0x0002
    if need_shift:
        user32.keybd_event(win32con.VK_SHIFT, 0, 0, 0)
        time.sleep(0.03)
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.04)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
    if need_shift:
        time.sleep(0.03)
        user32.keybd_event(win32con.VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.6)
    return {
        "action": act,
        "windows": list_proteus_windows(),
    }


def gui_click(x: int, y: int, button: str = "left", clicks: int = 1, window_filter: str = "") -> dict[str, Any]:
    btn = button.lower().strip()
    if btn not in {"left", "right", "middle"}:
        raise ValueError("button must be 'left', 'right', or 'middle'")
    win = _find_proteus_window(window_filter)
    _bring_to_front(win)
    left, top, width, height = int(win.left), int(win.top), int(win.width), int(win.height)
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError(f"Coordinates ({x}, {y}) outside window ({width}x{height}).")
    sx, sy = left + x, top + y
    pyautogui.moveTo(sx, sy, duration=0.06)
    pyautogui.click(x=sx, y=sy, clicks=clicks, interval=0.08, button=btn)
    return {"clicked_relative": [x, y], "clicked_screen": [sx, sy], "button": btn, "window": win.title}


def gui_keys(keys: str, window_filter: str = "") -> dict[str, Any]:
    win = _find_proteus_window(window_filter)
    _bring_to_front(win)
    aliases = {"esc": "escape", "del": "delete", "ret": "enter", "return": "enter", "control": "ctrl"}
    parts = [aliases.get(p.strip().lower(), p.strip().lower()) for p in keys.split("+") if p.strip()]
    if not parts:
        raise ValueError("keys must not be empty")
    if len(parts) == 1:
        pyautogui.press(parts[0])
    else:
        pyautogui.hotkey(*parts)
    return {"keys": parts, "window": win.title}


def gui_type(text: str, use_clipboard: bool = True, window_filter: str = "") -> dict[str, Any]:
    win = _find_proteus_window(window_filter)
    _bring_to_front(win)
    if use_clipboard:
        pyperclip.copy(text)
        time.sleep(0.05)
        pyautogui.hotkey("ctrl", "v")
    else:
        pyautogui.write(text, interval=0.02)
    return {"length": len(text), "window": win.title}
