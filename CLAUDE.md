# Claude / Agent Instructions

See [AGENTS.md](./AGENTS.md) for the canonical repository guide and setup workflow.

- Default backend: `JUDGE_BACKEND = "anthropic"` in `wingman/config.py` (supports `ANTHROPIC_API_KEY` and `ANTHROPIC_BASE_URL` in `.env`).
- Personas, modes, and tones are selectable via `HINGE_PERSONA`, `HINGE_MODE`, and `HINGE_VOICE` in `.env` or CLI flags.
- Never commit `.env`, `personas/*.json` (except `personas/example.json`), `matches/`, `people/`, or `debug/`.
- Validate UI selectors and coordinates with `adb shell uiautomator dump` before changing tap or parse logic, and run `pytest -v` after edits.
