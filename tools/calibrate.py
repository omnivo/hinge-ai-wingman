"""Saves a screenshot so you can read pixel coords for config.COORDS.

Open the resulting PNG in any image viewer that shows cursor position
(MS Paint, IrfanView, etc.) and hover over each UI element you need
to record.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wingman import adb
from wingman import config


def main() -> None:
    adb.check_device()
    path = config.BASE_DIR / "calibrate.png"
    path.write_bytes(adb.screenshot())
    print(f"Saved: {path}")
    print()
    print("Open the file and read pixel coords for:")
    print("  1. Skip (X) button         -> COORDS['skip_button']")
    print("  2. Heart on first photo    -> COORDS['heart_photo_1']")
    print("     (scroll Hinge to the top before screenshotting)")
    print("  3. 'Send Like' button      -> COORDS['send_like_button']")
    print("     (tap a heart first to open compose, then re-run this script)")
    print()
    print("Then edit config.py.")


if __name__ == "__main__":
    main()
