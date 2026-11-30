"""Thin wrapper around `adb` commands."""

import io
import platform
import random
import re
import shlex
import subprocess
import time

from PIL import Image

from wingman import config


def _run(args: list[str], capture: bool = False) -> bytes | None:
    cmd = ["adb"] + args
    if capture:
        result = subprocess.run(cmd, capture_output=True, check=True)
        return result.stdout
    subprocess.run(cmd, check=True)
    return None


def check_device() -> str:
    """Raise if no device is connected. Return the serial of the first device."""
    out = _run(["devices"], capture=True).decode()
    lines = [l for l in out.splitlines()[1:] if l.strip() and "\tdevice" in l]
    if not lines:
        raise RuntimeError(
            "No ADB device found. Start your emulator and run `adb devices`."
        )
    return lines[0].split("\t")[0]


def _fit_screen(im: Image.Image) -> bytes:
    if im.size != (config.SCREEN_WIDTH, config.SCREEN_HEIGHT):
        im = im.resize((config.SCREEN_WIDTH, config.SCREEN_HEIGHT), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()


def _macos_emulator_screenshot() -> bytes | None:
    """Capture the Android emulator window via macOS Quartz (bypasses FLAG_SECURE)."""
    try:
        import Cocoa
        import Quartz
    except ImportError:
        return None

    wins = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID
    )
    emu_wins = [
        w for w in wins
        if "qemu" in (w.get("kCGWindowOwnerName") or "").lower()
        and (w.get("kCGWindowBounds") or {}).get("Width", 0) > 150
    ]
    if not emu_wins:
        return None

    emu = max(
        emu_wins,
        key=lambda w: w["kCGWindowBounds"]["Width"] * w["kCGWindowBounds"]["Height"],
    )
    cgimg = Quartz.CGWindowListCreateImage(
        Quartz.CGRectNull,
        Quartz.kCGWindowListOptionIncludingWindow,
        emu["kCGWindowNumber"],
        Quartz.kCGWindowImageBoundsIgnoreFraming,
    )
    if not cgimg:
        return None

    rep = Cocoa.NSBitmapImageRep.alloc().initWithCGImage_(cgimg)
    png_bytes = bytes(
        rep.representationUsingType_properties_(Cocoa.NSBitmapImageFileTypePNG, None)
    )
    im = Image.open(io.BytesIO(png_bytes))
    # Crop macOS title bar (28pt; scaled 2x on Retina when width > bounds width).
    bounds_w = emu["kCGWindowBounds"]["Width"]
    scale = im.width / bounds_w if bounds_w else 1.0
    title_px = round(28 * scale)
    return _fit_screen(im.crop((0, title_px, im.width, im.height)))


def _windows_emulator_screenshot() -> bytes | None:
    """Capture the Android emulator client area on Windows via Win32 PrintWindow."""
    import ctypes
    from ctypes import wintypes

    u32, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd, _lp):
        if u32.IsWindowVisible(hwnd):
            n = u32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                u32.GetWindowTextW(hwnd, buf, n + 1)
                if "android emulator" in buf.value.lower():
                    found.append(hwnd)
        return True

    u32.EnumWindows(_enum, 0)
    if not found:
        return None

    hwnd = found[0]
    if u32.IsIconic(hwnd):
        return None
    rect = wintypes.RECT()
    u32.GetClientRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w <= 150 or h <= 150:
        return None

    wdc = u32.GetDC(hwnd)
    mdc = gdi.CreateCompatibleDC(wdc)
    bmp = gdi.CreateCompatibleBitmap(wdc, w, h)
    old = gdi.SelectObject(mdc, bmp)
    try:
        u32.PrintWindow(hwnd, mdc, 3)  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
        header = (ctypes.c_uint32 * 10)(40, w, (-h) & 0xFFFFFFFF, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(header), 0)
    finally:
        gdi.SelectObject(mdc, old)
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(mdc)
        u32.ReleaseDC(hwnd, wdc)

    im = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    return _fit_screen(im)


def _linux_emulator_screenshot() -> bytes | None:
    """Capture the Android emulator window on Linux/Ubuntu X11 via xdotool + ImageMagick."""
    try:
        wids = subprocess.run(
            ["xdotool", "search", "--onlyvisible", "--name", "Android Emulator"],
            capture_output=True, text=True, check=True,
        ).stdout.split()
        if not wids:
            return None
        best_wid = wids[0]
        best_area = 0
        for wid in wids:
            geo = subprocess.run(
                ["xdotool", "getwindowgeometry", "--shell", wid],
                capture_output=True, text=True,
            )
            if geo.returncode != 0:
                continue
            vals = dict(line.split("=", 1) for line in geo.stdout.splitlines() if "=" in line)
            w, h = int(vals.get("WIDTH", 0)), int(vals.get("HEIGHT", 0))
            if w > 150 and h > 150 and w * h > best_area:
                best_wid, best_area = wid, w * h
        png = subprocess.run(
            ["import", "-window", best_wid, "png:-"],
            capture_output=True, check=True,
        ).stdout
        return _fit_screen(Image.open(io.BytesIO(png)))
    except Exception:
        return None


def _desktop_emulator_screenshot() -> bytes | None:
    """Capture emulator window externally on macOS, Windows, or Linux (bypasses FLAG_SECURE)."""
    sys_name = platform.system()
    if sys_name == "Darwin":
        return _macos_emulator_screenshot()
    if sys_name == "Windows":
        return _windows_emulator_screenshot()
    if sys_name == "Linux":
        return _linux_emulator_screenshot()
    return None


def screenshot() -> bytes:
    """Return PNG bytes of the current screen."""
    desktop_png = _desktop_emulator_screenshot()
    if desktop_png is not None:
        return desktop_png
    return _run(["exec-out", "screencap", "-p"], capture=True)


def tap(x: int, y: int) -> None:
    jx = x + random.randint(-4, 4)
    jy = y + random.randint(-4, 4)
    _run(["shell", "input", "tap", str(jx), str(jy)])


def humanize_text(text: str) -> str:
    """Apply casual texting abbreviations (u/ur) while preserving sentence case."""
    def _repl(word_lower: str):
        return lambda m: word_lower.capitalize() if m.group(0)[0].isupper() else word_lower

    t = re.sub(r"\byou['’]?re\b", _repl("ur"), text, flags=re.IGNORECASE)
    t = re.sub(r"\byour\b", _repl("ur"), t, flags=re.IGNORECASE)
    t = re.sub(r"\byou\b", _repl("u"), t, flags=re.IGNORECASE)
    return t


def input_text(text: str) -> None:
    """Type `text` character-by-character with human-like timing.

    Each character is sent individually via `adb shell input text` with
    random inter-key delays that mimic real thumb-typing: faster for
    common letters, occasional micro-pauses at word boundaries, and
    rare longer "thinking" pauses mid-sentence.
    """
    import math
    text = humanize_text(text)
    for i, ch in enumerate(text):
        quoted = shlex.quote(ch)
        _run(["shell", f"input text {quoted}"])

        # Word boundary (space): longer pause like lifting thumb
        if ch == " ":
            time.sleep(random.uniform(0.15, 0.45))
        # Punctuation: slight pause as if reaching for key
        elif ch in ".,!?;:'":
            time.sleep(random.uniform(0.12, 0.35))
        # Normal character: log-normal distribution mimics real typing
        else:
            time.sleep(random.lognormvariate(math.log(0.08), 0.4))

        # Occasional longer "thinking" pause (~8% chance, 0.4-1.2s)
        if random.random() < 0.08 and i > 0 and i < len(text) - 1:
            time.sleep(random.uniform(0.4, 1.2))


def swipe(x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
    _run(["shell", "input", "swipe",
          str(x1), str(y1), str(x2), str(y2), str(duration_ms)])


def _humanized_swipe(x1: int, y1: int, x2: int, y2: int, duration_ms: int) -> None:
    """Jitter start/end coordinates and duration so no two swipes are identical."""
    sx1 = x1 + random.randint(-45, 45)
    sy1 = y1 + random.randint(-70, 70)
    sx2 = x2 + random.randint(-45, 45)
    sy2 = y2 + random.randint(-70, 70)
    dur = max(200, duration_ms + random.randint(-70, 120))
    swipe(sx1, sy1, sx2, sy2, dur)


def scroll_down() -> None:
    c = config.COORDS
    _humanized_swipe(*c["scroll_from"], *c["scroll_to"], c["scroll_duration_ms"])


def scroll_up() -> None:
    c = config.COORDS
    _humanized_swipe(*c["scroll_to"], *c["scroll_from"], c["scroll_duration_ms"])


def jitter_sleep(key: str) -> None:
    lo, hi = config.DELAYS[key]
    time.sleep(random.uniform(lo, hi))
