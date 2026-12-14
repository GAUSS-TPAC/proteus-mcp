"""Linux backend: drive Proteus 8 running under Wine / PlayOnLinux on an X11 session.

Windows are found and driven with `xdotool` (apt install xdotool); screenshots use mss.
Same public functions as gui_windows, so server.py does not know which one it uses.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any

from env import find_proteus_home, find_wine_prefix, to_proteus_path
from gui_common import backup_pdsprj, capture_region, save_screenshot  # noqa: F401 (re-exported)

_PROTEUS_CLASSES = ("pds.exe", "isis.exe")
_KEY_ALIASES = {
    "esc": "Escape", "escape": "Escape", "del": "Delete", "delete": "Delete",
    "ret": "Return", "return": "Return", "enter": "Return", "control": "ctrl",
    "tab": "Tab", "space": "space", "backspace": "BackSpace", "pause": "Pause",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next",
}
_SIM_KEYS = {
    "play": "F12", "run": "F12", "start": "F12",
    "pause": "Pause", "stop": "shift+F12", "step": "F10",
}
_BUTTONS = {"left": "1", "middle": "2", "right": "3"}


@dataclass(frozen=True)
class _Window:
    wid: int
    title: str
    wm_class: str
    left: int
    top: int
    width: int
    height: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "hwnd": self.wid, "title": self.title, "class": self.wm_class,
            "left": self.left, "top": self.top, "width": self.width, "height": self.height,
        }


# ---------------------------------------------------------------------------
# xdotool plumbing
# ---------------------------------------------------------------------------

def _xdotool(*args: str, check: bool = True) -> str:
    exe = shutil.which("xdotool")
    if exe is None:
        raise RuntimeError("xdotool is required to drive Proteus on Linux: sudo apt install xdotool")
    r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=15)
    if check and r.returncode != 0:
        raise RuntimeError(f"xdotool {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def _window_info(wid: int, wm_class: str) -> _Window | None:
    title = _xdotool("getwindowname", str(wid), check=False).strip()
    geo = dict(
        line.split("=", 1)
        for line in _xdotool("getwindowgeometry", "--shell", str(wid), check=False).splitlines()
        if "=" in line
    )
    try:
        width, height = int(geo["WIDTH"]), int(geo["HEIGHT"])
        left, top = int(geo["X"]), int(geo["Y"])
    except (KeyError, ValueError):
        return None
    if not title or width <= 1 or height <= 1:
        return None
    return _Window(wid, title, wm_class, left, top, width, height)


def _proteus_windows() -> list[_Window]:
    found: dict[int, _Window] = {}
    for cls in _PROTEUS_CLASSES:
        out = _xdotool("search", "--onlyvisible", "--classname", f"^{cls}$", check=False)
        for line in out.split():
            wid = int(line)
            if wid not in found:
                win = _window_info(wid, cls)
                if win is not None:
                    found[wid] = win
    return sorted(found.values(), key=lambda w: w.width * w.height, reverse=True)


def list_proteus_windows() -> list[dict[str, Any]]:
    """Visible Proteus windows (main window, Oscilloscope, Virtual Terminal, dialogs)."""
    if shutil.which("xdotool") is None:
        return []
    return [w.as_dict() for w in _proteus_windows()]


def _find_proteus_window(window_filter: str = "") -> _Window:
    wf = window_filter.strip().lower()
    wins = _proteus_windows()
    if wf:
        wins = [w for w in wins if wf in w.title.lower()]
    if not wins:
        raise RuntimeError(
            "Proteus window not found." + (f" (filter={window_filter!r})" if wf else " Launch it with proteus_launch.")
        )
    return wins[0]


def _bring_to_front(win: _Window, maximize: bool = False) -> _Window:
    _xdotool("windowactivate", "--sync", str(win.wid), check=False)
    if maximize:
        _xdotool("windowmove", str(win.wid), "0", "0", check=False)
        _xdotool("windowsize", str(win.wid), "100%", "100%", check=False)
        time.sleep(0.3)
    time.sleep(0.15)
    return _window_info(win.wid, win.wm_class) or win


# ---------------------------------------------------------------------------
# Launch / close
# ---------------------------------------------------------------------------

def _pds_running() -> bool:
    return subprocess.run(["pgrep", "-f", r"BIN[\\/]PDS\.EXE"], capture_output=True).returncode == 0


def _playonlinux_shortcut() -> str | None:
    """Name of the PlayOnLinux shortcut that starts PDS.EXE, if there is one."""
    shortcuts = Path.home() / ".PlayOnLinux" / "shortcuts"
    if not shortcuts.is_dir() or shutil.which("playonlinux") is None:
        return None
    for f in sorted(shortcuts.iterdir()):
        try:
            if f.is_file() and "PDS.EXE" in f.read_text(errors="ignore"):
                return f.name
        except OSError:
            continue
    return None


def _launch_command(pds_exe: Path, extra: list[str]) -> tuple[list[str], dict[str, str]]:
    """PlayOnLinux shortcut by default (keeps the user's Wine settings, e.g. HiDPI tweaks);
    PROTEUS_LAUNCH=wine forces a direct `wine PDS.EXE` in the Proteus prefix."""
    env = os.environ.copy()
    shortcut = None if os.environ.get("PROTEUS_LAUNCH", "").lower() == "wine" else _playonlinux_shortcut()
    if shortcut:
        return ["playonlinux", "--run", shortcut, *extra], env
    wine = shutil.which("wine")
    if wine is None:
        raise RuntimeError("wine not found: install Wine or PlayOnLinux to run Proteus.")
    prefix = find_wine_prefix()
    if prefix is not None:
        env["WINEPREFIX"] = str(prefix)
    env.setdefault("WINEDEBUG", "-all")
    return [wine, str(pds_exe), *extra], env


def launch_proteus(project_path: str = "", wait_ready: bool = True, timeout_sec: float = 15.0) -> dict[str, Any]:
    """Start Proteus 8 under Wine, optionally opening a .pdsprj, and wait for Schematic Capture."""
    pds_exe = find_proteus_home() / "BIN" / "PDS.EXE"
    if not pds_exe.exists():
        raise FileNotFoundError(f"PDS.EXE not found at {pds_exe}")
    if _pds_running():
        # Under Wine a second PDS.EXE hangs instead of handing the file to the first one.
        raise RuntimeError(
            "Proteus is already running. Close it first (proteus_close), "
            "or open the project from Proteus with File > Open."
        )

    extra: list[str] = []
    expected_stem = ""
    if project_path.strip():
        proj = Path(project_path.strip()).expanduser().resolve()
        if not proj.exists():
            raise FileNotFoundError(f"Project file not found: {proj}")
        extra.append(to_proteus_path(proj))
        expected_stem = proj.stem.lower()

    args, env = _launch_command(pds_exe, extra)
    proc = subprocess.Popen(
        args, cwd=str(pds_exe.parent), env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    ready = False
    windows: list[dict[str, Any]] = []
    if wait_ready:
        # Wine start-up is slower than native Windows: allow at least 40 s.
        deadline = time.time() + max(timeout_sec, 40.0)
        while time.time() < deadline:
            time.sleep(0.5)
            titles = [w["title"].lower() for w in list_proteus_windows()]
            if expected_stem:
                ready = any(expected_stem in t and "schematic capture" in t for t in titles)
            else:
                ready = any("proteus 8" in t for t in titles)
            if ready:
                time.sleep(0.8)
                break
        windows = list_proteus_windows()

    dialogs = [w for w in windows if "proteus" not in w["title"].lower()]
    return {"pid": proc.pid, "args": args, "ready": ready, "windows": windows, "dialogs": dialogs}


def close_proteus(save: bool = False) -> dict[str, Any]:
    """Close Proteus (optionally Ctrl+S first); force-kill PDS.EXE if it does not exit."""
    wins = _proteus_windows() if shutil.which("xdotool") else []
    if not wins:
        return {"closed": False, "reason": "No running Proteus windows found."}
    main = wins[0]
    _bring_to_front(main)
    if save:
        _xdotool("key", "--clearmodifiers", "ctrl+s", check=False)
        time.sleep(0.8)
    _xdotool("key", "--clearmodifiers", "alt+F4", check=False)
    time.sleep(1.5)
    remaining = list_proteus_windows()
    if remaining:
        subprocess.run(["pkill", "-f", "PDS.EXE"], capture_output=True)
    return {"closed": True, "saved": save, "forced": bool(remaining)}


def focus_proteus(maximize: bool = True, window_filter: str = "") -> dict[str, Any]:
    win = _bring_to_front(_find_proteus_window(window_filter), maximize=maximize)
    return {"title": win.title, "left": win.left, "top": win.top, "width": win.width, "height": win.height}


# ---------------------------------------------------------------------------
# Screenshot / input
# ---------------------------------------------------------------------------

def screenshot_proteus(
    out_path: str = "",
    with_grid: bool = False,
    grid_step: int = 50,
    window_filter: str = "",
) -> dict[str, Any]:
    """Capture a live Proteus window (or a simulation popup like Oscilloscope/Virtual Terminal)."""
    win = _bring_to_front(_find_proteus_window(window_filter), maximize=not window_filter.strip())
    canvas = capture_region(win.left, win.top, win.width, win.height)
    dst = save_screenshot(canvas, out_path, with_grid, grid_step)
    return {
        "path": str(dst), "method": "mss", "title": win.title,
        "width": win.width, "height": win.height, "with_grid": with_grid,
    }


def _press(keys: str) -> None:
    _xdotool("key", "--clearmodifiers", keys)


def sim_control(action: str) -> dict[str, Any]:
    """Control Proteus VSM simulation: 'play' (F12), 'pause' (Pause), 'stop' (Shift+F12), 'step' (F10)."""
    act = action.strip().lower()
    if act not in _SIM_KEYS:
        raise ValueError(f"Unknown action {action!r}. Choose one of: play, pause, stop, step.")
    _bring_to_front(_find_proteus_window())
    _press(_SIM_KEYS[act])
    time.sleep(0.6)
    return {"action": act, "windows": list_proteus_windows()}


def gui_click(x: int, y: int, button: str = "left", clicks: int = 1, window_filter: str = "") -> dict[str, Any]:
    btn = button.lower().strip()
    if btn not in _BUTTONS:
        raise ValueError("button must be 'left', 'right', or 'middle'")
    win = _bring_to_front(_find_proteus_window(window_filter))
    if not (0 <= x < win.width and 0 <= y < win.height):
        raise ValueError(f"Coordinates ({x}, {y}) outside window ({win.width}x{win.height}).")
    sx, sy = win.left + x, win.top + y
    _xdotool("mousemove", "--sync", str(sx), str(sy))
    _xdotool("click", "--repeat", str(max(1, clicks)), "--delay", "80", _BUTTONS[btn])
    return {"clicked_relative": [x, y], "clicked_screen": [sx, sy], "button": btn, "window": win.title}


def gui_keys(keys: str, window_filter: str = "") -> dict[str, Any]:
    win = _bring_to_front(_find_proteus_window(window_filter))
    parts = [p.strip() for p in keys.split("+") if p.strip()]
    if not parts:
        raise ValueError("keys must not be empty")
    xparts = [_KEY_ALIASES.get(p.lower(), p if len(p) > 1 else p.lower()) for p in parts]
    _press("+".join(xparts))
    return {"keys": xparts, "window": win.title}


def gui_type(text: str, use_clipboard: bool = True, window_filter: str = "") -> dict[str, Any]:
    """Type text into Proteus. Wine handles synthetic keystrokes reliably, so the clipboard is not used."""
    win = _bring_to_front(_find_proteus_window(window_filter))
    _xdotool("type", "--clearmodifiers", "--delay", "20", text)
    return {"length": len(text), "window": win.title}
