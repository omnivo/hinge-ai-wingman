"""Image-based detection for UI elements whose position varies per profile.

The compose box (Send Like button + comment input) anchors to whichever
element's heart was tapped, so its absolute y coordinate shifts based on
photo height and scroll state. Static COORDS in config don't survive
across profiles — we have to find these elements at tap-time.
"""

import io
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import label, find_objects

from wingman import config

_HEART_TEMPLATE_PATH = config.BASE_DIR / "heart_template.png"


def _png_to_array(png: bytes) -> np.ndarray:
    return np.array(Image.open(io.BytesIO(png)).convert("RGB"))


def find_send_like(png: bytes) -> tuple[int, int] | None:
    """Locate the peach 'Send Like' button. Returns (x, y) center or None.

    The button is a wide peach pill (~595x109) sitting on the right side
    of the compose card. Some peach-toned prompt bubbles look similar in
    color and size, so we filter on:
      - width 500-700, height 80-130, area > 30000 (size of the pill)
      - x_center > 500 (Send Like is right-aligned; prompt pills are
        often left-aligned)
    When multiple candidates pass, pick the topmost — the compose card
    sits above any prompt elements visible below it.
    """
    arr = _png_to_array(png)
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    peach = (
        (r > 220) & (g > 190) & (g < 235) & (b > 170) & (b < 220)
        & (r > g) & (g > b)
    )
    labeled, _ = label(peach)
    candidates = []
    for i, sl in enumerate(find_objects(labeled), 1):
        if sl is None:
            continue
        y0, y1 = sl[0].start, sl[0].stop
        x0, x1 = sl[1].start, sl[1].stop
        h, w = y1 - y0, x1 - x0
        area = (labeled[sl] == i).sum()
        if not (500 < w < 700 and 80 < h < 130 and area > 30000):
            continue
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        if cx <= 500:
            continue
        candidates.append((cy, cx))
    if not candidates:
        return None
    candidates.sort()
    cy, cx = candidates[0]
    return (cx, cy)


def _find_hearts_template(png: bytes) -> list[tuple[int, int]]:
    """Locate all dark-circle heart icons in x~938 strip, sorted top-to-bottom."""
    if not _HEART_TEMPLATE_PATH.exists():
        return []
    tpl = np.asarray(Image.open(_HEART_TEMPLATE_PATH).convert("L"), dtype=np.float32)
    # Crop inner 96x96 so photo background outside the circle does not affect score.
    pad = 16
    tpl = tpl[pad:-pad, pad:-pad]
    th, tw = tpl.shape
    t = (tpl - tpl.mean()) / (tpl.std() + 1e-6)

    arr = np.asarray(Image.open(io.BytesIO(png)).convert("L"), dtype=np.float32)
    x0 = 938 - tw // 2
    strip = arr[:, x0:x0 + tw]
    peaks: list[tuple[int, float]] = []
    for y in range(250, min(2150, arr.shape[0] - th), 2):
        patch = strip[y:y + th, :]
        std = patch.std()
        if std < 1e-3:
            continue
        score = float((((patch - patch.mean()) / std) * t).mean())
        if score > 0.70:
            if peaks and abs(y - peaks[-1][0]) <= 40:
                if score > peaks[-1][1]:
                    peaks[-1] = (y, score)
            else:
                peaks.append((y, score))
    return [(938, y + th // 2) for y, _ in peaks]


def find_all_hearts(png: bytes) -> list[tuple[int, int]]:
    """Locate all heart icons on screen, sorted top-to-bottom."""
    tpl_hits = _find_hearts_template(png)
    if tpl_hits:
        return tpl_hits

    arr = _png_to_array(png)
    white_mask = (arr[..., 0] > 235) & (arr[..., 1] > 235) & (arr[..., 2] > 235)
    dark_mask = (
        (arr[..., 0] < 65) & (arr[..., 1] < 65) & (arr[..., 2] < 65)
        & (np.abs(arr[..., 0].astype(int) - arr[..., 2].astype(int)) < 15)
    )
    hearts = []
    for mask in (dark_mask, white_mask):
        labeled, _ = label(mask)
        for i, sl in enumerate(find_objects(labeled), 1):
            if sl is None:
                continue
            y0, y1 = sl[0].start, sl[0].stop
            x0, x1 = sl[1].start, sl[1].stop
            h, w = y1 - y0, x1 - x0
            area = (labeled[sl] == i).sum()
            if not (100 < h < 140 and 100 < w < 140):
                continue
            if abs(w - h) >= 15:
                continue
            if area < 8500 or area > 12000:
                continue
            cx = (x0 + x1) // 2
            if cx <= 800:
                continue
            cy = (y0 + y1) // 2
            hearts.append((cy, cx))
    hearts.sort()
    return [(cx, cy) for cy, cx in hearts]


def find_first_heart(png: bytes) -> tuple[int, int] | None:
    """Locate the heart icon on photo 1 (topmost heart in current view)."""
    hearts = find_all_hearts(png)
    return hearts[0] if hearts else None


def comment_field_text_pixels(png: bytes, send_like_xy: tuple[int, int]) -> int:
    """Count dark (text) pixels in the comment input area above Send Like.

    Empty field shows only faint grey placeholder ('Add a comment') — very
    few dark pixels. A filled field has many dark pixels from typed text.
    Used to verify that `adb shell input text` actually landed before
    Send Like fires (events can drop under host CPU contention).
    """
    arr = _png_to_array(png)
    sx, sy = send_like_xy
    y0 = max(0, sy - 230)
    y1 = max(0, sy - 60)
    x0 = max(0, sx - 350)
    x1 = min(arr.shape[1], sx + 350)
    region = arr[y0:y1, x0:x1]
    if region.size == 0:
        return 0
    dark = (region.max(axis=-1) < 130).sum()
    return int(dark)


def find_comment_input(send_like_xy: tuple[int, int]) -> tuple[int, int]:
    """Comment input sits at a fixed offset above the Send Like button.

    Measured offset across two profiles: ~171px above, x ~540 (centered
    in the compose card, not aligned with Send Like). Stable because the
    compose card's internal layout is fixed; only the whole card shifts.
    """
    _, send_y = send_like_xy
    return (540, send_y - 171)
