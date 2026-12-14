"""Arduino sketch compilation via local arduino-cli to produce Proteus-ready .hex firmware."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
from typing import Any

from env import find_arduino_cli, find_proteus_home


def _find_arduino_library_dirs(data_dir: Path | None) -> list[Path]:
    candidates: list[Path] = []
    if data_dir is not None:
        candidates.append(data_dir / "libraries")
    candidates.extend([
        Path.home() / "Arduino" / "libraries",  # Linux sketchbook
        Path.home() / "Documents" / "Arduino" / "libraries",
        Path.home() / "OneDrive" / "Documents" / "Arduino" / "libraries",
    ])
    try:
        candidates.append(find_proteus_home() / "Tools" / "ARDUINO" / "libraries")
    except Exception:
        pass
    seen: set[Path] = set()
    out: list[Path] = []
    for d in candidates:
        if d.exists() and d.is_dir():
            r = d.resolve()
            if r not in seen:
                seen.add(r)
                out.append(d)
    return out


def _arduino_env(data_dir: Path | None) -> dict[str, str]:
    env = os.environ.copy()
    if data_dir is not None:
        env["ARDUINO_DIRECTORIES_DATA"] = str(data_dir)
        env.setdefault("ARDUINO_DIRECTORIES_DOWNLOADS", str(data_dir / "staging"))
    return env


def list_cores() -> dict[str, Any]:
    cli, data_dir = find_arduino_cli()
    if cli is None:
        return {"installed": False, "error": "arduino-cli not found on this machine."}
    r = subprocess.run(
        [str(cli), "core", "list"],
        capture_output=True,
        text=True,
        env=_arduino_env(data_dir),
        timeout=30,
    )
    return {
        "installed": True,
        "arduino_cli": str(cli),
        "data_dir": str(data_dir) if data_dir else None,
        "returncode": r.returncode,
        "stdout": r.stdout.strip(),
        "stderr": r.stderr.strip(),
    }


def compile_sketch(
    sketch_path: str = "",
    code: str = "",
    sketch_name: str = "firmware",
    out_dir: str = "",
    fqbn: str = "arduino:avr:uno",
) -> dict[str, Any]:
    """Compile an Arduino .ino sketch (existing file or inline C++ code) to a .hex file for Proteus."""
    cli, data_dir = find_arduino_cli()
    if cli is None:
        raise FileNotFoundError("arduino-cli not found. Install Arduino IDE 2.x or arduino-cli, or set ARDUINO_CLI.")

    if sketch_path.strip():
        sp = Path(sketch_path).resolve()
        if sp.is_file() and sp.suffix.lower() == ".ino":
            sketch_dir = sp.parent
            # Arduino CLI requires folder name == sketch stem
            if sketch_dir.name != sp.stem:
                target_dir = sp.parent / sp.stem
                target_dir.mkdir(parents=True, exist_ok=True)
                target_ino = target_dir / sp.name
                target_ino.write_text(sp.read_text(encoding="utf-8"), encoding="utf-8")
                sketch_dir = target_dir
        elif sp.is_dir():
            sketch_dir = sp
        else:
            raise FileNotFoundError(f"Sketch path not found: {sketch_path}")
        build_out = Path(out_dir).resolve() if out_dir.strip() else (sketch_dir / "build")
    elif code.strip():
        safe_name = "".join(c if (c.isalnum() or c == "_") else "_" for c in sketch_name.strip()) or "firmware"
        base = Path(out_dir).resolve() if out_dir.strip() else Path.cwd() / safe_name
        sketch_dir = base if base.name == safe_name else (base / safe_name)
        sketch_dir.mkdir(parents=True, exist_ok=True)
        ino_file = sketch_dir / f"{safe_name}.ino"
        ino_file.write_text(code, encoding="utf-8")
        build_out = sketch_dir / "build"
    else:
        raise ValueError("Provide either `sketch_path` or `code`.")

    build_out.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(cli),
        "compile",
        "--fqbn",
        fqbn,
        "--output-dir",
        str(build_out),
    ]
    for lib_dir in _find_arduino_library_dirs(data_dir):
        cmd.extend(["--libraries", str(lib_dir)])
    cmd.append(str(sketch_dir))
    r = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=_arduino_env(data_dir),
        timeout=120,
    )
    if r.returncode != 0:
        raise RuntimeError(
            f"Arduino compile failed (rc={r.returncode}):\n{r.stderr.strip() or r.stdout.strip()}"
        )

    hex_files = sorted(build_out.glob("*.ino.hex"))
    if not hex_files:
        hex_files = sorted(build_out.glob("*.hex"))
    # Prefer plain .ino.hex over .with_bootloader.hex for Proteus VSM!
    plain_hex = next((f for f in hex_files if "bootloader" not in f.name.lower()), None)
    chosen_hex = plain_hex or (hex_files[0] if hex_files else None)
    elf_files = sorted(build_out.glob("*.elf"))

    return {
        "ok": True,
        "fqbn": fqbn,
        "sketch_dir": str(sketch_dir),
        "output_dir": str(build_out),
        "hex_path": str(chosen_hex) if chosen_hex else None,
        "elf_path": str(elf_files[0]) if elf_files else None,
        "all_hex_files": [str(f) for f in hex_files],
        "compiler_output": r.stdout.strip(),
    }
