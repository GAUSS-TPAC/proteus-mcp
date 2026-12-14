"""Platform-independent helpers shared by the Windows and Linux GUI backends."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import shutil
from typing import Any

import mss
from PIL import Image, ImageDraw, ImageFont

from env import PACKAGE_ROOT

DEFAULT_SCREENSHOT = PACKAGE_ROOT / "screen.png"


def capture_region(left: int, top: int, width: int, height: int) -> Image.Image:
    """Grab a screen rectangle; the part outside the virtual screen is left black."""
    with mss.mss() as sct:
        vmon = sct.monitors[0]
        v_left, v_top = int(vmon["left"]), int(vmon["top"])
        v_right = v_left + int(vmon["width"])
        v_bottom = v_top + int(vmon["height"])

        g_left = max(left, v_left)
        g_top = max(top, v_top)
        g_right = min(left + width, v_right)
        g_bottom = min(top + height, v_bottom)
        g_width = max(1, g_right - g_left)
        g_height = max(1, g_bottom - g_top)

        raw = sct.grab({"left": g_left, "top": g_top, "width": g_width, "height": g_height})
        captured = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 255))
    canvas.paste(captured.convert("RGBA"), (g_left - left, g_top - top))
    return canvas


def draw_grid(canvas: Image.Image, grid_step: int) -> Image.Image:
    """Overlay a labelled pixel grid so click coordinates can be read off the screenshot."""
    width, height = canvas.size
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = ImageFont.load_default()
    for x in range(0, width, grid_step):
        draw.line([(x, 0), (x, height)], fill=(255, 0, 128, 85), width=1)
        label = str(x)
        draw.rectangle([x + 2, 2, x + 2 + len(label) * 6 + 4, 14], fill=(0, 0, 0, 165))
        draw.text((x + 4, 3), label, fill=(255, 255, 0, 235), font=font)
    for y in range(0, height, grid_step):
        draw.line([(0, y), (width, y)], fill=(255, 0, 128, 85), width=1)
        if y > 0:
            label = str(y)
            draw.rectangle([2, y + 2, 2 + len(label) * 6 + 4, y + 14], fill=(0, 0, 0, 165))
            draw.text((4, y + 3), label, fill=(255, 255, 0, 235), font=font)
    return Image.alpha_composite(canvas.convert("RGBA"), overlay)


def save_screenshot(canvas: Image.Image, out_path: str, with_grid: bool, grid_step: int) -> Path:
    if with_grid and grid_step >= 10:
        canvas = draw_grid(canvas, grid_step)
    dst = Path(out_path).resolve() if out_path.strip() else DEFAULT_SCREENSHOT
    dst.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(dst, format="PNG")
    return dst


def backup_pdsprj(path: str) -> dict[str, Any]:
    src = Path(path).resolve()
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f"Project file not found: {src}")
    backup_dir = src.parent / "_backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = backup_dir / f"{src.stem}_{stamp}{src.suffix}"
    shutil.copy2(src, dst)
    return {"source": str(src), "backup": str(dst), "size_bytes": dst.stat().st_size}
