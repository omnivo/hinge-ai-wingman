# Agent instructions

You are assisting a user who cloned **Hinge AI Wingman** (`hinge-ai-wingman`) and wants to configure, calibrate, run, or extend it. Work interactively — walk through setup phase by phase and confirm each phase works before moving on, rather than dumping everything at once. Validate changes with tests or device checks instead of guessing coordinates or selectors.

This file is read by Claude Code, Codex CLI, Cursor, Aider, and other coding agents that follow the `AGENTS.md` convention.

## What this project is

A vision-driven Hinge automation and match chat assistant. An Android emulator (or rooted device) runs Hinge; this repo drives it via ADB + UIAutomator XML (`$0` checks) and Claude Vision (or Ollama):
1. Checks Matches (`wingman/chat.py`) or monitors Discover (`wingman/runner.py`).
2. Captures profiles externally via desktop window APIs on macOS, Windows, and Ubuntu X11 to bypass Android `FLAG_SECURE`, falling back to `adb exec-out screencap`.
3. Screens inactive profiles (`Active today` / `Active now`) and paywalls at `$0` via UIAutomator XML.
4. Evaluates multi-frame profiles with structured 5-candidate opener ranking (`wingman/judge_common.py`) and likes the exact `target_frame` + `target_heart_position` (`wingman/vision.py`).
5. Watches Matches in 24.5h `--continuous` mode, updates per-match personas (`matches/<name>/persona.json` + `.md`), and transitions cleanly to Instagram within the configured turn window.

## Hard constraints

1. **Hinge Terms of Service:** Automating Hinge violates Hinge's ToS and carries real account-ban risk with no appeal. Keep the ToS warning in `README.md` and advise running only on a test account.
2. **Understand `DRY_RUN` vs. live queue impact:**
   - Setting `DRY_RUN = True` in `wingman/config.py` force-skips every `"would-like"` profile during Discover — **no like is spent, but every skipped profile is still removed from the live queue** (`chat.py` uses `--dry-run` by default and does not send messages).
   - On **free Hinge** (~8 likes/day cap, resets around 4am local), do a quick `DRY_RUN = True` pass (or check a couple of profiles) to confirm the rubric behaves sensibly before flipping `DRY_RUN = False`.
   - On **Hinge+** (unlimited likes), iterate with `DRY_RUN = False` and a low cap (`MAX_LIKES_PER_SESSION = 5`), watching live decisions and pressing `Ctrl-C` early if anything looks off.
3. **Never commit secrets or user data:** `.env`, `personas/*.json` (except `personas/example.json`), `matches/`, `people/`, `debug/`, `*.png`, and `*_coords.json` must stay gitignored. Never hardcode personal handles, names, or secrets in tracked files — read them from `.env` or `personas/<name>.json`.
4. **Never guess ADB selectors or tap coords:** Always verify against `adb shell uiautomator dump` XML or a fresh screenshot via `wingman.adb.screenshot()`.

## Architecture orientation

- `main.py` / `chat.py` — root CLI shims calling `wingman.runner:main` and `wingman.chat:main`.
- `wingman/runner.py` — Discover loop, `_dump_ui_xml()` (`$0` active/paywall/badge checks), target-photo liking, and `--continuous` 24.5h retry + match-chat loop.
- `wingman/chat.py` — `$0` Matches tab watcher (`"Your turn"` detection, `last_sender == "me"` double-text guard), deep-think chat responder, IG handoff tracker, and per-match persona memory.
- `wingman/adb.py` — Cross-platform `FLAG_SECURE` window capture (`_macos_emulator_screenshot`, `_windows_emulator_screenshot`, `_linux_emulator_screenshot`), fallback `screencap`, humanized taps/swipes, and mixed-case `humanize_text()`.
- `wingman/vision.py` — Multi-heart template matching (`find_all_hearts`, `find_first_heart`), Send Like pill detection (`find_send_like`), and comment input detection.
- `wingman/judge_common.py` — Structured 5-candidate `Decision` schema, `build_system_prompt()`, `resolve_voice()`, `resolve_chat_voice()`, and backend loader (`load_backend()`).
- `wingman/judge.py` / `wingman/judge_ollama.py` — Anthropic API / FreeLLMAPI proxy (`ANTHROPIC_BASE_URL`) and local/cloud Ollama backends.
- `wingman/config.py` — Single source of truth for `COORDS`, `DRY_RUN`, `ACTIVE_PERSONA` (`HINGE_PERSONA`), `ACTIVE_MODE` (`HINGE_MODE`), `ACTIVE_VOICE` (`HINGE_VOICE`), caps, and timings. Loads `.env` automatically.
- `wingman/filters.py` / `wingman/locations.py` — Optional in-app filter/location automation requiring calibrated `*_coords.json`.
- `wingman/metrics.py` — Session analytics & cost logging (`debug/session_log.jsonl`).
- `wingman/matches_scan.py` / `wingman/scan_self.py` — Matches-tab analytics scraper and standalone self-profile audit.
- `modes/` — Discover preference rubrics (`example_lenient.py`, `example_strict.py`, `template.py.example`).
- `voice/` — Single source of truth for opener (`MESSAGE_VOICE`) and chat (`CHAT_VOICE`) tone templates (`reddit_banter.py`, `example_casual.py`, `example_polished.py`).
- `personas/` — User profile & IG handoff configs (`personas/example.json` tracked; user JSONs gitignored).
- `tools/` — Calibration & capture utilities (`calibrate.py`, `calibrate_filters.py`, `calibrate_matches.py`, `capture_full.py`) + `tools/examples/*.example`.
- `tests/` — Offline pytest sanity & unit test suite (`pytest -v`).

## Setup flow (walk through phase by phase)

### Phase 1 — Environment & Backend
1. Confirm Python 3.11+ (`python --version`).
2. Create venv & install deps (`uv venv && uv pip install -r requirements.txt`). For Ollama users, also run `uv pip install ollama>=0.4.0`.
3. Confirm `adb version` works (Android SDK Platform Tools on `PATH`).
4. Help configure `.env` from `.env.example`:
   - `ANTHROPIC_API_KEY` (and optional `ANTHROPIC_BASE_URL` for local proxies such as FreeLLMAPI), or set `JUDGE_BACKEND = "ollama"` in `wingman/config.py`.
   - `HINGE_PERSONA`, `HINGE_MODE`, `HINGE_VOICE`, `HINGE_INSTAGRAM`.

### Phase 2 — Cross-Platform Emulator & `FLAG_SECURE`
1. Boot a **Pixel 9 / Pixel 10 (API 34 Google Play)** emulator at `1080x2424`, install Hinge from Google Play, sign in on a test account, open Discover, and verify `adb devices` shows `emulator-5554   device`.
2. Verify desktop capture permissions for `FLAG_SECURE`:
   - **macOS:** Grant **Screen Recording** permission to Terminal/IDE; keep emulator unminimized (Quartz captures even behind other windows).
   - **Windows:** Keep the Android Emulator window unminimized (Win32 `PrintWindow` captures client area cleanly; no extra packages required).
   - **Ubuntu / Linux:** Use an X11 session (or launch emulator on XWayland via `QT_QPA_PLATFORM=xcb`) with `sudo apt install xdotool imagemagick`. Pure Wayland without X11 capture falls back to `adb screencap`, which requires a rooted image with `DisableFlagSecure`.

### Phase 3 — Calibration (when resolution != `1080x2424` or taps miss)
1. With Hinge open on Discover, run `python tools/calibrate.py` (saves `calibrate.png`).
2. Have the user inspect pixel coordinates in Preview ("Show Inspector" on macOS), Paint (Windows), or GIMP/image viewer (Ubuntu) for: skip button, photo 1 heart, Send Like button, comment input, and scroll start/end.
3. Update `COORDS` in `wingman/config.py` and **show the user the diff before writing**.
4. For `--set-filters`, `--location`, or `--rotate`, also see `tools/calibrate_filters.py`, `tools/calibrate_matches.py`, and templates in `tools/examples/`.

### Phase 4 — Persona, Mode & Voice
1. Copy `personas/example.json` to `personas/<name>.json` and set `HINGE_PERSONA=<name>` in `.env`.
2. Show `modes/example_lenient.py` vs `modes/example_strict.py` and copy the closer fit to `modes/<custom>.py`.
   - **Ask the user's preferences rather than inventing taste or demographic rules.** Only write rules they explicitly ask for.
3. Choose a shared tone preset under `voice/` (`reddit_banter`, `example_casual`, `example_polished`) via `HINGE_VOICE` or persona `"voice"`, plus optional `PREMADES` in the mode file.
4. Set `HINGE_MODE=<custom>` in `.env` (or `ACTIVE_MODE` in `wingman/config.py`).

### Phase 5 — Health Check, Verification & Live Run
1. Run offline sanity tests: `.venv/bin/pytest -v`.
2. Run a ToS-safe self-profile review first (`python -m wingman.scan_self` → writes `debug/self_scan_<ts>.md`), which also verifies capture/coordinates without touching live profiles.
3. Preview match replies safely: `python -u chat.py --dry-run`.
4. Start live Discover (`python -u main.py` or `python -u main.py --continuous`), watch initial decisions live (`Ctrl-C` early if a rubric or opener looks off), and review `debug/session_log.jsonl` together before raising `MAX_LIKES_PER_SESSION`.

## Self-correcting calibration drift

If a tap lands on the wrong UI element or does nothing, confirm with screenshots and UIAutomator XML rather than guessing:

1. **Confirm by screenshot + XML:** Because `adb exec-out screencap` returns black frames under Hinge's `FLAG_SECURE`, capture via `wingman.adb.screenshot()` and inspect element bounds via XML:
   ```bash
   .venv/bin/python -c "from wingman import adb; open('/tmp/before.png','wb').write(adb.screenshot())"
   adb shell uiautomator dump /sdcard/ui.xml && adb shell cat /sdcard/ui.xml
   ```
2. **Patterns by element type** (`1080x2424` reference, inspectable with `wingman.vision` or PIL + numpy + scipy):
   - **Bottom-nav icons:** 5 evenly spaced slots around `y ≈ 2270` (`screen_width / 5 * (slot_index + 0.5)`).
   - **Heart on photo 1:** White `~126x126` circle in the right half (`x > 800`); confirm with `vision.find_first_heart` / `vision.find_all_hearts`.
   - **Send Like button:** Peach pill (`R > 220`, `G 190-235`, `B 170-220`), `~595x109`; confirm with `vision.find_send_like`.
   - **Filter chips (top row):** Dark text on white pill outlines around `y = 225`.
   - **Back arrows / close X:** `30-50 px` dark icons in the top-left (`x < 150`, `y ≈ 200`).
3. **Verify & patch:** Tap the candidate coord, capture `/tmp/after.png` via `adb.screenshot()` to confirm the UI transitioned, then show the `wingman/config.py` diff before writing and run `pytest -v`.

### Things NOT to auto-patch
- Multi-drag gestures (such as Age slider thumbs) — delegate to `tools/calibrate_filters.py`.
- Location picker flows whose screen transitions depend on account state — walk the user through `tools/examples/location_coords.json.example` and `wingman/locations.py`.

## Things to push back on

- Running against a user's primary real-life Hinge account (advise test accounts only).
- Removing the ToS warning, or setting `MAX_LIKES_PER_SESSION` excessively high (`>50`) without understanding throttling/quota risks.
- Scaling beyond one account (running across friends' accounts or rotating multiple logins).
- Writing taste or demographic filtering rules the user did not explicitly ask for.
- Detection-evasion or binary-patching requests beyond human-like input pacing and external window capture.

## Things to be proactive about

- Flag if `wingman.config.COORDS` looks mismatched for the user's emulator resolution before running live.
- Flag if `MAX_LIKES_PER_SESSION > 8` while the user is on free Hinge (excess likes won't send).
- Flag internal contradictions in `PREFERENCES` (e.g., default LIKE alongside an exhaustive skip list) or inconsistent opener patterns seen in `debug/session_log.jsonl`.
