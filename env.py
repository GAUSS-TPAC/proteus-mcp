"""Environment discovery for Proteus 8.x and Arduino CLI.

Works on Windows (registry + usual install folders) and on Linux, where Proteus
runs under Wine / PlayOnLinux. On Linux, paths handed to Proteus itself (project
files, PROGRAM=firmware.hex, ...) must be Windows paths: see `to_proteus_path`.
"""
from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath
import shutil
import sys

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    import winreg

PACKAGE_ROOT = Path(__file__).resolve().parent
TEMPLATES_DIR = PACKAGE_ROOT / "templates"
BLANK_TEMPLATE = TEMPLATES_DIR / "blank_default.pdsprj"      # Proteus 8.6 (FILEVER 814)
BLANK_TEMPLATE_84 = TEMPLATES_DIR / "blank_8.4.pdsprj"       # Proteus 8.4 (FILEVER 805)

_PROTEUS_SUBDIR = Path("Labcenter Electronics") / "Proteus 8 Professional"


# ---------------------------------------------------------------------------
# Proteus installation
# ---------------------------------------------------------------------------

def _read_registry_proteus_install() -> Path | None:
    if not IS_WINDOWS:
        return None
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, name) as entry:
                            disp, _ = winreg.QueryValueEx(entry, "DisplayName")
                            if "proteus" in str(disp).lower():
                                loc, _ = winreg.QueryValueEx(entry, "InstallLocation")
                                p = Path(str(loc).strip())
                                if (p / "BIN" / "PDS.EXE").exists():
                                    return p
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def _wine_prefix_candidates() -> list[Path]:
    """Wine prefixes to search, most specific first."""
    out: list[Path] = []
    if os.environ.get("WINEPREFIX"):
        out.append(Path(os.environ["WINEPREFIX"]).expanduser())
    pol = Path.home() / ".PlayOnLinux" / "wineprefix"
    if pol.is_dir():
        # A prefix named like "proteus*" comes first.
        prefixes = sorted(pol.iterdir(), key=lambda p: ("proteus" not in p.name.lower(), p.name))
        out.extend(p for p in prefixes if p.is_dir())
    out.append(Path.home() / ".wine")
    return out


def _linux_candidates() -> list[Path]:
    out: list[Path] = []
    for prefix in _wine_prefix_candidates():
        drive_c = prefix / "drive_c"
        out.append(drive_c / "Program Files (x86)" / _PROTEUS_SUBDIR)
        out.append(drive_c / "Program Files" / _PROTEUS_SUBDIR)
    return out


def _windows_candidates() -> list[Path]:
    return [
        Path(r"C:\Program Files (x86)\Labcenter Electronics\Proteus 8 Professional"),
        Path(r"C:\Program Files\Labcenter Electronics\Proteus 8 Professional"),
        Path(r"D:\Proteus 8 Professional"),
    ]


def find_proteus_home() -> Path:
    candidates: list[Path] = []
    env_home = os.environ.get("PROTEUS_HOME", "").strip()
    if env_home:
        candidates.append(Path(env_home).expanduser())

    reg_home = _read_registry_proteus_install()
    if reg_home is not None:
        candidates.append(reg_home)

    candidates.extend(_windows_candidates() if IS_WINDOWS else _linux_candidates())
    for cand in candidates:
        if (cand / "BIN" / "PDS.EXE").exists():
            return cand
    raise FileNotFoundError(
        "Proteus 8 installation not found. Set PROTEUS_HOME to the directory containing BIN/PDS.EXE"
        + ("." if IS_WINDOWS else " (inside the Wine prefix), or WINEPREFIX to the prefix holding Proteus.")
    )


def find_wine_prefix(proteus_home: Path | None = None) -> Path | None:
    """Wine prefix holding Proteus (the parent of its drive_c), or None on Windows."""
    if IS_WINDOWS:
        return None
    home = (proteus_home or find_proteus_home()).resolve()
    for parent in home.parents:
        if parent.name == "drive_c":
            return parent.parent
    return None


def installed_file_version(proteus_home: Path | None = None) -> int | None:
    """Design file version written by the installed Proteus (814 = 8.6, 805 = 8.4), read from the header of
    its own default design template; None if it cannot be read."""
    from proteus_lib.dsn import FILEVER_AT, file_version
    try:
        dtf = (proteus_home or find_proteus_home()) / "TEMPLATES" / "DEFAULT.DTF"
        data = dtf.read_bytes()
    except OSError:
        return None
    return file_version(data) if len(data) > FILEVER_AT + 2 else None


def blank_template() -> Path:
    """Blank project in the installed Proteus's file format: an 8.6 file does not open in Proteus 8.4."""
    from proteus_lib.dsn import FILEVER_86
    try:
        ver = installed_file_version()
    except FileNotFoundError:
        ver = None
    if ver is not None and ver < FILEVER_86 and BLANK_TEMPLATE_84.exists():
        return BLANK_TEMPLATE_84
    return BLANK_TEMPLATE


def find_library_dirs(proteus_home: Path | None = None) -> list[Path]:
    home = proteus_home or find_proteus_home()
    candidates = [home / "LIBRARY", home / "DATA" / "LIBRARY"]
    if IS_WINDOWS:
        candidates.append(Path(r"C:\ProgramData\Labcenter Electronics\Proteus 8 Professional\LIBRARY"))
    else:
        prefix = find_wine_prefix(home)
        if prefix is not None:
            candidates.append(prefix / "drive_c" / "ProgramData" / _PROTEUS_SUBDIR / "LIBRARY")
    seen: set[Path] = set()
    out: list[Path] = []
    for d in candidates:
        if d.exists() and d.is_dir():
            r = d.resolve()
            if r not in seen:
                seen.add(r)
                out.append(d)
    return out


# ---------------------------------------------------------------------------
# Paths seen by Proteus
# ---------------------------------------------------------------------------

def to_proteus_path(path: str | Path) -> str:
    """Translate a host path into the path Proteus sees.

    Windows: unchanged. Linux: a file inside the Wine prefix becomes C:\\...,
    any other absolute path becomes Z:\\... (Wine maps Z: to /).
    """
    if IS_WINDOWS:
        return str(path)
    p = Path(path).expanduser().resolve()
    prefix = find_wine_prefix()
    if prefix is not None:
        drive_c = (prefix / "drive_c").resolve()
        if p.is_relative_to(drive_c):
            return str(PureWindowsPath("C:\\", *p.relative_to(drive_c).parts))
    return "Z:" + str(p).replace("/", "\\")


def is_host_absolute_path(value: str) -> bool:
    """True for a POSIX absolute path on Linux (a value Proteus could not open as is)."""
    return not IS_WINDOWS and value.startswith(("/", "~/"))


def proteus_property_value(value: str) -> str:
    """Property values that are Linux file paths (PROGRAM=..., ...) are rewritten for Wine."""
    return to_proteus_path(value) if is_host_absolute_path(value) else value


# ---------------------------------------------------------------------------
# Arduino CLI
# ---------------------------------------------------------------------------

def _arduino_cli_candidates() -> list[Path]:
    if IS_WINDOWS:
        return [
            Path(r"C:\Program Files\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"),
            Path(os.environ.get("LOCALAPPDATA", "")) / r"Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe",
        ]
    return [
        Path.home() / "bin" / "arduino-cli",
        Path.home() / ".local" / "bin" / "arduino-cli",
        Path("/opt/arduino-ide/resources/app/lib/backend/resources/arduino-cli"),
    ]


def _arduino_data_candidates() -> list[Path]:
    if IS_WINDOWS:
        return [Path(os.environ.get("LOCALAPPDATA", "")) / "Arduino15"]
    return [Path.home() / ".arduino15"]


def find_arduino_cli() -> tuple[Path | None, Path | None]:
    """Return (arduino_cli_exe, arduino_data_dir)."""
    cli_candidates = []
    if os.environ.get("ARDUINO_CLI"):
        cli_candidates.append(Path(os.environ["ARDUINO_CLI"]).expanduser())
    cli_candidates.extend(_arduino_cli_candidates())
    cli_exe = next((p for p in cli_candidates if p.exists() and p.is_file()), None)
    if cli_exe is None:
        w = shutil.which("arduino-cli")
        if w:
            cli_exe = Path(w)

    data_candidates = []
    if os.environ.get("ARDUINO_DIRECTORIES_DATA"):
        data_candidates.append(Path(os.environ["ARDUINO_DIRECTORIES_DATA"]).expanduser())
    data_candidates.extend(_arduino_data_candidates())
    data_dir = next(
        (d for d in data_candidates if d.exists() and (d / "packages").exists()),
        None,
    )
    return cli_exe, data_dir
