"""Open a .pdsprj in the real Proteus, report its message boxes, optionally run the simulation, then close
the Proteus it started.  Linux (Wine) only; needs xdotool.  Refuses to run if Proteus is already open
(under Wine a second instance hangs).

    python tests/check_in_proteus.py PROJECT.pdsprj [--simulate SECONDS] [--out DIR] [--keep]

Exit code 0 when the project opens with no message box, 1 otherwise.  Screenshots (main window, each
message box, the simulation after SECONDS) are written to --out for a person, or Claude, to look at.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PROTEUS_LAUNCH", "wine")   # no PlayOnLinux shortcut: it changes the screen resolution

import gui_linux as gui  # noqa: E402
from gui_common import capture_region  # noqa: E402


def _wait_until_settled(timeout: float) -> list[dict]:
    """Wait until the set of Proteus windows stops changing (Wine start-up and loading take 20-40 s)."""
    start, last, stable = time.time(), None, 0
    windows: list[dict] = []
    while time.time() - start < timeout:
        time.sleep(2)
        windows = gui.list_proteus_windows()
        key = [(w["hwnd"], w["title"]) for w in windows]
        stable = stable + 1 if key and key == last else 0
        last = key
        if stable >= 4 and time.time() - start > 20:
            break
    return windows


def _capture(window: dict, path: Path) -> Path:
    wid = str(window["hwnd"])
    subprocess.run(["xdotool", "windowactivate", wid], capture_output=True)
    time.sleep(1)
    if shutil.which("import"):
        subprocess.run(["import", "-window", wid, str(path)], capture_output=True)
    if not path.exists():
        capture_region(window["left"], window["top"], window["width"], window["height"]).save(path)
    return path


def _proteus_pids() -> list[str]:
    out = subprocess.run(["pgrep", "-f", r"BIN[\\/]PDS\.EXE"], capture_output=True, text=True).stdout
    return out.split()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--simulate", type=float, default=0, metavar="SECONDS", help="press F12 and wait")
    ap.add_argument("--out", default="proteus-check", help="folder for the screenshots")
    ap.add_argument("--timeout", type=float, default=90)
    ap.add_argument("--keep", action="store_true", help="leave Proteus open")
    args = ap.parse_args()

    project = Path(args.project).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    before = set(_proteus_pids())
    gui.launch_proteus(str(project), wait_ready=False)   # raises if Proteus is already running
    try:
        windows = _wait_until_settled(args.timeout)
        main_windows = [w for w in windows if project.stem.lower() in w["title"].lower()]
        dialogs = [w for w in windows if w not in main_windows]
        for i, w in enumerate(dialogs):
            print(f"MESSAGE {i}: {w['title']!r} -> {_capture(w, out / f'message{i}.png')}")
        if not main_windows:
            print("FAIL: the project window did not open")
            return 1
        print(f"OPENED: {main_windows[0]['title']}")
        if "demonstration" in main_windows[0]["title"].lower():
            print("NOTE: Proteus runs as Demonstration (licence not found)")
        if dialogs:
            return 1
        if args.simulate > 0:
            gui.sim_control("play")
            time.sleep(args.simulate)
            shot = gui.screenshot_proteus(str(out / "simulation.png"))
            others = [w for w in gui.list_proteus_windows() if w["hwnd"] != main_windows[0]["hwnd"]]
            for i, w in enumerate(others):
                print(f"SIMULATION WINDOW {i}: {w['title']!r} -> {_capture(w, out / f'sim_window{i}.png')}")
            print(f"SIMULATED {args.simulate:g} s -> {shot['path']}")
            gui.sim_control("stop")
        else:
            print(f"SCREENSHOT -> {gui.screenshot_proteus(str(out / 'opened.png'))['path']}")
        return 0
    finally:
        if not args.keep:
            for pid in set(_proteus_pids()) - before:   # only the Proteus started here
                subprocess.run(["kill", pid])


if __name__ == "__main__":
    sys.exit(main())
