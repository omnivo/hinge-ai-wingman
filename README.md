<div align="center">

<img src="docs/assets/logo.svg" width="84" alt="Hinge AI Wingman logo" />

# Hinge AI Wingman

**Cross-platform Hinge automation bot, multimodal AI wingman, and autonomous match chat assistant powered by Android ADB, `$0` UIAutomator XML checks, Claude Vision, and Ollama.**

[![CI](https://github.com/omnivo/hinge-ai-wingman/actions/workflows/ci.yml/badge.svg)](https://github.com/omnivo/hinge-ai-wingman/actions/workflows/ci.yml)
[![GitHub Stars](https://img.shields.io/github/stars/omnivo/hinge-ai-wingman?style=social)](https://github.com/omnivo/hinge-ai-wingman/stargazers)
[![GitHub Forks](https://img.shields.io/github/forks/omnivo/hinge-ai-wingman?style=social)](https://github.com/omnivo/hinge-ai-wingman/network/members)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue)
![Cross-Platform](https://img.shields.io/badge/OS-macOS%20%C2%B7%20Windows%20%C2%B7%20Linux-orange)
![Android ADB](https://img.shields.io/badge/Android-ADB%20%2B%20UIAutomator-green)
![Claude & Ollama Vision](https://img.shields.io/badge/AI-Claude%20Vision%20%C2%B7%20Ollama-purple)

[Why It Stands Out](#why-hinge-ai-wingman) · [Architecture](#architecture) · [Voice System](#voice--tone-system-voice) · [Cross-Platform Setup](#cross-platform-support-macos-windows-ubuntu-linux) · [Quick Start](#quick-start--installation) · [FAQ](#frequently-asked-questions-faq)

</div>

> [!WARNING]
> Automating Hinge violates Hinge's Terms of Service and carries a real risk of permanent account suspension. This repository is published strictly for educational and AI engineering research — use at your own risk on a test account.

---

**Hinge AI Wingman** (`hinge-ai-wingman`) drives the official Hinge Android app on an emulator using **Python**, **Android ADB**, **UIAutomator XML**, and **Claude Vision / Ollama**. Unlike naive auto-swipers, it bypasses Android `FLAG_SECURE` black screenshots on **macOS, Windows, and Ubuntu Linux (X11)**, ranks **5 opener/reply candidates** in your custom voice, taps the **exact photo or prompt heart** referenced by the opener, watches Matches at **$0 API cost**, remembers per-match personas, mirrors English or Hinglish naturally, and hands off to Instagram after a configured number of replies from your side (`10–15` by default).

---

## Why Hinge AI Wingman?

| Capability | How Hinge AI Wingman Handles It |
| --- | --- |
| **Cross-Platform `FLAG_SECURE` Bypass** | Uses native desktop window capture on **macOS** (Quartz `CGWindowListCreateImage`), **Windows** (Win32 `PrintWindow`), and **Ubuntu / Linux X11** (`xdotool` + ImageMagick `import`) scaled to `1080x2424`, with automatic `adb exec-out screencap` fallback. |
| **5-Candidate Banter & Unified `voice/`** | Generates and ranks 5 playful candidates per opener/reply via shared `voice/` modules (`reddit_banter.py`, `example_casual.py`, `example_polished.py`) exporting both `MESSAGE_VOICE` and `CHAT_VOICE`. |
| **Target-Specific Photo Liking** | Uses multi-frame vision (`target_frame` + `target_heart_position`) + thumbnail-similarity scrolling + multi-heart template matching (`find_all_hearts`) so likes land on the **exact photo** mentioned in the opener. |
| **Zero-Cost XML Filtering (`$0`)** | Reads Android UIAutomator XML (`_dump_ui_xml`) to skip inactive profiles (requiring `"Active today"` or `"Active now"`), halt immediately on Hinge+ / out-of-likes paywalls, and detect Matches notification badges without spending tokens. |
| **Autonomous Match Chat (`chat.py`)** | Polls Matches at `$0` cost, verifies `last_sender != "me"` deterministically in XML to prevent double-texting, ignores dry runs when counting sent messages, and transitions cleanly to Instagram after `10–15` messages from your side. |
| **Language Mirroring (English & Hinglish)** | Automatically replies in English or Romanized Hindi (Hinglish, plain ASCII) based on the match's messages and your persona's `languages`, preserving natural mixed sentence case. |
| **Evolving Per-Match Personas** | Stores each match's profile screenshots (`matches/<name>/profile/`), real chat transcript (`chat.md`, separated from `dry_runs.md`), and structured `persona.json` / `persona.md`. |
| **Humanized Pacing & Typing** | Randomized swipe paths (`±45 px` X, `±70 px` Y, variable duration), `±4 px` tap jitter, and character-by-character log-normal typing with natural `u` / `ur` abbreviations. |
| **24.5h Continuous Mode (`--continuous`)** | Clears pending unread chats first, runs Discover until daily limits hit, watches Matches for `24.5` hours at `$0`, and automatically resumes Discover. |

---

## Architecture

```text
+-----------------------------------------------------------------------+
|                    main.py --continuous (Unified Loop)                |
|  1. _ensure_hinge_foreground() & _reply_priority_chats()              |
|  2. $0 XML pre-checks: _is_paywall_screen(), _is_active_profile()     |
|  3. capture_profile() -> judge.py (Claude) or judge_ollama.py         |
|  4. do_like(): thumbnail match + find_all_hearts() + humanized type   |
|  5. On cap/paywall -> 24.5h chat.py watch loop ($0 UIAutomator poll)  |
+-----------------------------------------------------------------------+
           |                                          |
           v                                          v
  people/<idx>_<name>/                        matches/<name>/
  ├── profile.md                              ├── chat.md / dry_runs.md / chat_latest.png
  └── profile/frame_XX.png                    ├── persona.json / persona.md
                                              └── profile/frame_XX.png
```

---

## Project Structure

```text
hinge-ai-wingman/
├── main.py                  # Root CLI entrypoint -> wingman.runner
├── chat.py                  # Root CLI entrypoint -> wingman.chat
├── .github/                 # GitHub Actions CI + bug/feature issue & PR templates
├── AGENTS.md / CLAUDE.md    # AI coding-agent setup, guardrails & calibration guide
├── CONTRIBUTING.md          # Contribution workflow & privacy checklist
├── SECURITY.md              # Privacy guarantees & security reporting
├── pyproject.toml           # Package metadata, keywords, optional [ollama] & pytest config
├── requirements.txt         # Core Python dependencies (with darwin-only Quartz marker)
├── .env.example             # Config template (API keys, persona, mode, voice, IG handle)
├── wingman/                 # Core application package
│   ├── runner.py            # Discover loop, $0 XML checks & 24.5h continuous runner
│   ├── chat.py              # $0 XML Matches watcher, 5-candidate deepthink & IG handoff
│   ├── adb.py               # ADB wrapper, humanized swipes/typing & cross-OS capture
│   ├── vision.py            # Multi-heart template matching, Send Like & comment detection
│   ├── judge.py             # Anthropic / Claude Vision structured tool-calling backend
│   ├── judge_ollama.py      # Local / Cloud Ollama vision backend
│   ├── judge_common.py      # Prompt builder, voice/chat_voice resolvers & 5-candidate schema
│   ├── config.py            # Persona/mode/voice selection, COORDS, caps & timing config
│   ├── metrics.py           # Session JSONL analytics & cost estimator
│   └── filters.py / locations.py / matches_scan.py / scan_self.py
├── tools/                   # Calibration & capture helpers + example configs
│   ├── calibrate.py         # Discover tap coordinate reference screenshot
│   ├── calibrate_filters.py # Age filter slider calibration helper
│   ├── calibrate_matches.py # Matches tab coordinate calibration helper
│   ├── capture_full.py      # Full-profile stitched frame capture helper
│   └── examples/            # Example coordinate & location templates (*.example)
├── modes/                   # Discover preference rubrics (example_lenient, example_strict)
├── personas/                # User personas & IG handoff settings (personas/*.json gitignored)
├── voice/                   # Single source of truth for tone: MESSAGE_VOICE & CHAT_VOICE
│   ├── reddit_banter.py     # Default: playful, witty banter + 5-candidate ranking
│   ├── example_casual.py    # Dry, deadpan casual wit
│   └── example_polished.py  # Warm, grammatically clean banter
└── tests/                   # Offline unit & sanity test suite (pytest)
```

---

## Configuration Matrix

Everything user-specific can be switched via `.env` or JSON without editing code:

| Setting | Controlled By | Purpose |
| --- | --- | --- |
| **User identity & IG rules** | `HINGE_PERSONA` + `personas/<name>.json` | Your bio, languages (`English` / `Hinglish`), `instagram`, and `switch_to_ig_min_turns` / `max_turns` (`10–15` msgs from your side). |
| **Tone / personality** | `HINGE_VOICE` + `voice/<name>.py` | Shared tone rules for both Discover openers (`MESSAGE_VOICE`) and match replies (`CHAT_VOICE`). |
| **Discover rubric** | `HINGE_MODE` or `--mode` + `modes/<name>.py` | Profile filtering criteria, optional age band, and optional verbatim `PREMADES`. |
| **LLM backend & proxy** | `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL`, `JUDGE_BACKEND` | Supports Anthropic Cloud, local Anthropic-compatible proxies, or local/cloud Ollama (`qwen2.5-vl`). |
| **Device calibration** | `ANDROID_SERIAL`, `wingman/config.py` (`COORDS`) | Multi-device pinning and screen-resolution tap coordinates (`1080x2424` default). |

---

## Voice & Tone System (`voice/`)

Every prompt voice lives in `voice/<name>.py` and exports **both**:
- **`MESSAGE_VOICE`**: Rules for Discover photo/prompt openers (short single-sentence banter, never plain compliments).
- **`CHAT_VOICE`**: Rules for ongoing Matches conversations (playful push-pull, Hinglish/English mirroring, controlled IG transition).

Resolution priority:
- **Discover openers** (`wingman/judge_common.py`): `HINGE_VOICE` env var -> active mode's `MESSAGE_VOICE` -> `config.ACTIVE_VOICE` (`reddit_banter`).
- **Match chat** (`wingman/chat.py`): `HINGE_VOICE` env var -> active persona's `"voice"` field -> `config.ACTIVE_VOICE` (`reddit_banter`).

---

## Cross-Platform Support (macOS, Windows, Ubuntu Linux)

Hinge sets Android's `FLAG_SECURE`, which causes `adb exec-out screencap -p` to return black or empty PNGs on unrooted Android devices and Play Store system images. `wingman/adb.py` detects your desktop OS automatically:

| Platform | Capture Method | Requirements & Caveats |
| --- | --- | --- |
| **macOS** | Quartz `CGWindowListCreateImage` (`_macos_emulator_screenshot`) | Installed automatically via `pyobjc-framework-quartz`. Grant **Screen Recording** permission to your terminal/IDE and keep the emulator window unminimized (can sit behind other windows). |
| **Windows** | Win32 `PrintWindow` via `ctypes` (`_windows_emulator_screenshot`) | Zero extra Python packages (`ctypes` uses `user32` / `gdi32` with `PW_CLIENTONLY \| PW_RENDERFULLCONTENT`). Keep the Android Emulator window unminimized. |
| **Ubuntu / Linux** | X11 `xdotool` + ImageMagick `import` (`_linux_emulator_screenshot`) | Install system tools once: `sudo apt update && sudo apt install xdotool imagemagick`. Works on X11 (or XWayland). |
| **Wayland / Headless / Rooted** | `adb exec-out screencap -p` fallback | Pure Wayland blocks arbitrary cross-window capture (`import -window`). Run the emulator under X11/XWayland (`QT_QPA_PLATFORM=xcb emulator ...`), or use a rooted image with `DisableFlagSecure`. |

---

## Prerequisites

- **Python 3.11+** (recommended: [uv](https://docs.astral.sh/uv/))
- **Android SDK Platform Tools (`adb`)** and **Android Emulator** (API 34 Google Play image, `1080x2424` Pixel 9/10 profile)
- **LLM Backend:**
  - `ANTHROPIC_API_KEY` (or an Anthropic-compatible `ANTHROPIC_BASE_URL` proxy), **or**
  - Local / Cloud **Ollama** (`qwen2.5-vl`)

---

## Quick Start & Installation

### 1. Clone and Install Dependencies

**macOS / Ubuntu Linux:**
```bash
git clone https://github.com/omnivo/hinge-ai-wingman.git
cd hinge-ai-wingman
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/omnivo/hinge-ai-wingman.git
cd hinge-ai-wingman
uv venv
.venv\Scripts\Activate.ps1
uv pip install -r requirements.txt
```

*(If using Ollama instead of Anthropic, also run `uv pip install ollama>=0.4.0`. On Ubuntu Linux, also run `sudo apt install xdotool imagemagick`.)*

### 2. Configure Environment Variables

```bash
cp .env.example .env
```

Edit `.env` (no code edits needed to swap accounts, personas, modes, or tones):
```env
ANTHROPIC_API_KEY=your-key-here
# Optional: custom Anthropic-compatible proxy URL
# ANTHROPIC_BASE_URL=http://127.0.0.1:31415
# Optional: pin ADB serial if multiple devices are attached
# ANDROID_SERIAL=emulator-5554

# Optional: switch active persona, mode, tone, or IG handle via .env
# HINGE_PERSONA=example
# HINGE_MODE=example_lenient
# HINGE_VOICE=reddit_banter
# HINGE_INSTAGRAM=your_ig_handle
```

### 3. Configure Your Persona & Preferences

1. Copy the persona template:
   ```bash
   cp personas/example.json personas/myname.json
   ```
   Fill in `name`, `instagram`, `voice`, `switch_to_ig_min_turns` / `switch_to_ig_max_turns` (`10–15` from your side), `languages`, `city`, `job`, `hobbies`, and `about_me`.
2. Select your persona via `.env` (`HINGE_PERSONA=myname`), CLI (`--persona myname`), or `ACTIVE_PERSONA` in `wingman/config.py`.
3. Choose or customize a Discover rubric in `modes/` (`example_lenient.py`, `example_strict.py`, or `modes/template.py.example`) via `HINGE_MODE` or `ACTIVE_MODE`.
4. Tune `MAX_LIKES_PER_SESSION`, `REQUIRE_ACTIVE_TODAY`, `DRY_RUN`, and `JUDGE_BACKEND` in `wingman/config.py`.

### 4. Start the Android Emulator & Open Hinge

1. Boot an Android Studio **Pixel 9 / Pixel 10 (API 34 Google Play)** emulator at `1080x2424`.
2. Keep the emulator window **unminimized** (it can stay behind other windows on macOS).
3. Install Hinge from Google Play, sign in, and open the **Discover** tab.
4. Confirm `adb devices` lists `emulator-5554   device`.
5. *(Optional)* Run `python tools/calibrate.py` if your resolution differs from `1080x2424`.

---

## Usage

### Unified Continuous Mode (Discover + Priority Chat + 24.5h Auto-Retry)
```bash
python -u main.py --continuous
```

### Single Discover Session & Flags
```bash
python -u main.py                          # single session, stops on cap/paywall
python -u main.py --mode example_strict    # override rubric for one run
python -u main.py --persona myname         # override persona for one run
python -u main.py --list-personas          # show available personas
python -u main.py --retry-hours 24.5       # customize retry wait hours
```

### Standalone Match Chat Responder
```bash
python -u chat.py --dry-run                # preview replies (logged to dry_runs.md, never chat.md)
python -u chat.py --send                   # reply once to all "Your turn" chats
python -u chat.py --watch --send           # poll Matches every 60s at $0 cost
python -u chat.py --match alex --dry-run   # inspect a specific match
python -u chat.py --persona myname --send
```

### Profile Self-Audit, Calibration & Tests
```bash
python -m wingman.scan_self                # AI audit of your own Hinge profile
python tools/calibrate.py                  # capture 1080x2424 reference screenshot
pytest -v                                  # run offline unit & sanity tests
```

---

## Frequently Asked Questions (FAQ)

### Does Hinge AI Wingman work when Hinge blocks screenshots (`FLAG_SECURE`)?
Yes. Hinge sets Android's `FLAG_SECURE`, which makes `adb exec-out screencap` return black or empty frames on unrooted devices and Play Store emulators. `wingman/adb.py` automatically captures the emulator window externally on **macOS** (Quartz `CGWindowListCreateImage`), **Windows** (Win32 `PrintWindow`), and **Ubuntu / Linux X11** (`xdotool` + ImageMagick `import`), bypassing `FLAG_SECURE` without root. On pure Wayland, launch the emulator under X11/XWayland (`QT_QPA_PLATFORM=xcb`) or use a rooted image with `DisableFlagSecure`.

### How does it compare to reverse-engineered API bots?
Reverse-engineered API SDKs call Hinge's private endpoints directly without running the official app, which tends to break on app updates and carries a higher ban risk. Hinge AI Wingman drives the real Hinge Android app via ADB with randomized touch coordinates, delays, and character-by-character typing, while keeping all vision and reply logic inspectable and customizable.

### How does it avoid double-texting matches?
`wingman/chat.py` uses two deterministic `$0` checks via Android UIAutomator XML: it filters for Hinge's `"Your turn"` section on the Matches tab, and inside the chat thread it inspects message `content-desc` attributes (`"You: ..."` vs `"<Name> : ..."`) so it never sends a second message if `last_sender == "me"`.

### How does it save LLM costs while running continuously?
All monitoring checks — `Active today`/`Active now` filtering, Hinge+ paywall detection, Matches notification-badge detection, and Matches polling — run locally through `adb shell uiautomator dump` at **$0 API cost**. Vision models are only called when an active Discover profile needs evaluation or a match sends a new message.

### How does target-specific photo liking work?
During profile evaluation, the judge picks the best opener out of 5 ranked candidates and returns both `target_frame` (the screenshot index containing the referenced photo) and `target_heart_position` (`upper` or `lower`). `do_like()` scrolls back to the matching frame via thumbnail similarity, locates all heart buttons with `wingman/vision.py` `find_all_hearts()`, and taps the exact corresponding heart.

### Can it reply in Hindi / Hinglish and transition to Instagram?
Yes. Configure `languages`, `voice`, `instagram`, and `switch_to_ig_min_turns`–`switch_to_ig_max_turns` (`10–15` messages from your side) in `personas/<name>.json` (or `HINGE_INSTAGRAM` in `.env`). When a match writes in Hindi or Hinglish, `wingman/chat.py` mirrors their style in plain-ASCII Romanized Hindi (preserving natural mixed capitalization), excludes dry runs from counting, and shares your Instagram handle only within your configured window (and never twice).

---

## Contributing & Community

Contributions, new `voice/` presets, device profiles, and bug fixes are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) before opening a PR.

If this project helped you explore multimodal Android agents or UIAutomator automation, **consider giving the repository a Star on GitHub**!

---

## Privacy & Git Hygiene

Personal credentials, profiles, and chat histories are excluded by `.gitignore`:
- `.env`
- `personas/*.json` (except `personas/example.json`)
- `matches/` (saved match profiles, chat logs, and match personas)
- `people/` (Discover profile archives)
- `debug/`, `screenshots/`, `*.png`, `*_coords.json`

---

## License

[MIT](LICENSE) — Copyright (c) 2026 Om Swarup Pani
