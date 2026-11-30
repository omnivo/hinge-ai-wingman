# Contributing to Hinge AI Wingman

Contributions are welcome — especially cross-platform ADB/window-capture fixes, vision detector improvements, new `voice/` tone presets, and offline unit tests.

## Development Setup

```bash
git clone https://github.com/omnivo/hinge-ai-wingman.git
cd hinge-ai-wingman
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt pytest
pytest -v
```

## Ideas for High-Impact PRs

- **New voice presets (`voice/<name>.py`):** Export both `MESSAGE_VOICE` and `CHAT_VOICE` templates with multi-candidate ranking rules. Keep examples generic with zero hardcoded handles.
- **Vision & UIAutomator robustness (`wingman/vision.py`, `wingman/chat.py`, `wingman/runner.py`):** Improve heart/button localization or XML parsing across new Hinge Android updates.
- **Cross-platform capture (`wingman/adb.py`):** Improve Linux Wayland compatibility or multi-monitor DPI scaling on Windows/macOS.
- **Device profiles (`tools/examples/`):** Add anonymized coordinate templates for non-`1080x2424` emulators.

## Privacy & PR Hygiene Checklist

Before opening a pull request:
1. Run `pytest -v` and confirm all tests pass.
2. Verify `git status` contains **no** `.env`, personal `personas/*.json`, `matches/`, `people/`, `debug/`, or `*.png` screenshots.
3. Keep personal preferences/names/handles out of tracked code — read user settings from `.env` or `personas/<name>.json`.
