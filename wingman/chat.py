"""Hinge AI Wingman — Match Chat responder & zero-cost watcher.

Navigates to the Matches tab, uses Android UIAutomator XML ($0 / no LLM calls)
to poll for "Your turn" matches and verify the bottom-most message in the
thread is NOT from us ("You: ..."), saves per-match profile image + chat log
under `matches/<name>/`, and uses vision only when a new reply is needed.

Usage:
  python chat.py --dry-run                 # one-shot preview
  python chat.py --send                    # one-shot live replies
  python chat.py --watch --send            # poll every 60s at $0 until new msg
  python chat.py --match alex --dry-run    # inspect & log a specific match
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from wingman import adb
from wingman import config
from wingman.judge_common import resolve_chat_voice

load_dotenv()

MATCHES_DIR = config.BASE_DIR / "matches"
PERSONAS_DIR = config.BASE_DIR / "personas"


def _load_persona(persona_name: str | None = None) -> dict:
    path = config.get_persona_path(persona_name)
    return json.loads(path.read_text(encoding="utf-8"))


def _build_chat_system_prompt(turns_count: int, ig_already_shared: bool) -> str:
    p = _load_persona()
    voice_template = resolve_chat_voice(os.environ.get("HINGE_VOICE") or p.get("voice"))
    lines = [f"- Name: {p.get('name') or 'User'}"]
    if p.get("full_name"):
        lines.append(f"- Full name: {p['full_name']}")
    if p.get("age"):
        lines.append(f"- Age: {p['age']}")
    if p.get("religion"):
        lines.append(f"- Religion: {p['religion']}")
    if p.get("city"):
        lines.append(f"- City: {p['city']}")
    if p.get("upcoming_trip"):
        lines.append(f"- Upcoming travel: {p['upcoming_trip']}")
    if p.get("job"):
        lines.append(f"- Job: {p['job']}")
    if p.get("languages"):
        langs = ", ".join(p["languages"]) if isinstance(p["languages"], list) else p["languages"]
        lines.append(f"- Languages: {langs}")
    if p.get("hobbies"):
        lines.append(f"- Hobbies: {', '.join(p['hobbies']) if isinstance(p['hobbies'], list) else p['hobbies']}")
    if p.get("vibe"):
        lines.append(f"- Vibe: {p['vibe']}")
    if p.get("about_me"):
        lines.append(f"- About me: {p['about_me']}")
    persona_block = "User persona (use naturally if relevant, don't force it):\n" + "\n".join(lines)

    ig = (os.environ.get("HINGE_INSTAGRAM") or p.get("instagram") or "").strip().lstrip("@")
    min_t = int(p.get("switch_to_ig_min_turns") or 10)
    max_t = int(p.get("switch_to_ig_max_turns") or 15)
    if not ig:
        instagram_block = ""
    elif ig_already_shared:
        instagram_block = (
            f"Instagram rule: u already shared @{ig} earlier in this chat. "
            "Do NOT repeat ur handle again unless she explicitly asks."
        )
    elif turns_count >= max_t:
        instagram_block = (
            f"Instagram transition (ACTIVE — {turns_count} msgs from ur side): "
            f"Smoothly move the convo to Instagram now! Drop ur handle '{ig}' "
            f"(e.g. \"Let's move to ig, barely on here - {ig}\" or \"Hmu on ig {ig}, I miss notifs here\") "
            "or ask for hers while sharing urs casually. Don't sound pushy."
        )
    elif turns_count >= min_t:
        instagram_block = (
            f"Instagram transition (OPTIONAL WINDOW — {turns_count}/{max_t} msgs from ur side): "
            f"If the vibe feels playful and natural, u can casually suggest moving to Instagram and share '{ig}' "
            "(or ask for hers). If the topic isn't ready yet, banter one more turn or share immediately if she asks."
        )
    else:
        instagram_block = (
            f"Instagram rule: Do NOT share ur Instagram handle before {min_t} messages from ur side "
            f"unless she explicitly asks for ur instagram/socials/number (if she asks, share '{ig}' casually). "
            f"Otherwise keep bantering on Hinge for now ({turns_count}/{min_t}-{max_t} msgs from ur side before switching)."
        )

    return voice_template.format(persona_block=persona_block, instagram_block=instagram_block).strip()

REPLY_TOOL = {
    "name": "submit_reply",
    "description": "Submit the drafted reply and updated match persona notes.",
    "input_schema": {
        "type": "object",
        "properties": {
            "should_reply": {"type": "boolean"},
            "reason": {"type": "string"},
            "reply_candidates": {
                "type": "array",
                "items": {"type": "string"},
                "description": "5 distinct short (<95 chars), funny/flirty/quirky reply options ranked from best (#1) to #5.",
            },
            "reply": {"type": "string", "description": "The #1 best short reply chosen from reply_candidates."},
            "persona_update": {
                "type": "object",
                "description": "Updated profile/chat observations about this match.",
                "properties": {
                    "basics": {"type": "string", "description": "Age, city, job, religion, intent, etc."},
                    "language": {"type": "string", "description": "Language she uses in chat (e.g. English, Hinglish, Hindi)."},
                    "engagement_level": {"type": "string", "enum": ["high", "medium", "low"]},
                    "likes": {"type": "array", "items": {"type": "string"}},
                    "dislikes": {"type": "array", "items": {"type": "string"}},
                    "pros": {"type": "array", "items": {"type": "string"}},
                    "cons": {"type": "array", "items": {"type": "string"}},
                    "topics_covered": {"type": "array", "items": {"type": "string"}, "description": "Topics/jokes already used so we don't repeat."},
                    "next_hook": {"type": "string", "description": "Best next callback/angle for the conversation."},
                    "notes": {"type": "string", "description": "Gradual takeaways and vibe summary."},
                },
                "required": ["basics", "language", "engagement_level", "likes", "dislikes", "pros", "cons", "topics_covered", "next_hook", "notes"],
            },
        },
        "required": ["should_reply", "reason", "reply_candidates", "reply", "persona_update"],
    },
}

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


def _parse_bounds(bounds: str) -> tuple[int, int, int, int] | None:
    m = _BOUNDS_RE.match(bounds)
    if not m:
        return None
    return tuple(int(g) for g in m.groups())  # type: ignore[return-value]


def _center(b: tuple[int, int, int, int]) -> tuple[int, int]:
    return ((b[0] + b[2]) // 2, (b[1] + b[3]) // 2)


def _slug(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return cleaned or "unknown"


_CHAT_LINE_RE = re.compile(r"^- \*\*\[[^\]]+\] (me(?: \(sent\))?|her):\*\* (.+)$")


def _norm_msg_text(text: str) -> str:
    """Normalize message text so scraped UI bubbles match logged sent lines cleanly."""
    return re.sub(r"\s+", " ", text.strip().rstrip(".!?").lower()).strip()


def _parse_real_chat_lines(chat_log: str) -> list[tuple[str, str]]:
    """Extract only real Hinge messages from chat.md (ignores dry-run drafts, dedupes sent+scraped repeats)."""
    parsed: list[tuple[str, str]] = []
    me_block_norms: set[str] = set()
    for line in chat_log.splitlines():
        m = _CHAT_LINE_RE.match(line.strip())
        if not m:
            continue
        raw_role, text = m.group(1), m.group(2).strip()
        role = "her" if raw_role == "her" else "me"
        if role == "her":
            me_block_norms.clear()
            parsed.append((role, text))
            continue
        norm = _norm_msg_text(text)
        if norm and norm in me_block_norms:
            continue
        if norm:
            me_block_norms.add(norm)
        parsed.append((role, text))
    return parsed


def _count_my_sent_messages(chat_log: str) -> int:
    """Count real outgoing messages from my side (excludes dry-runs, her msgs, and re-scraped dupes)."""
    return sum(1 for role, _ in _parse_real_chat_lines(chat_log) if role == "me")


def _log_match_event(name: str, role: str, text: str, filename: str = "chat.md") -> Path:
    mdir = MATCHES_DIR / _slug(name)
    mdir.mkdir(parents=True, exist_ok=True)
    log_path = mdir / filename
    if not log_path.exists():
        title = f"# {name.strip()}" if filename == "chat.md" else f"# {name.strip()} — Dry Runs"
        log_path.write_text(f"{title}\n\n", encoding="utf-8")
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with log_path.open("a", encoding="utf-8") as f:
        f.write(f"- **[{ts}] {role}:** {text}\n")
    return mdir


def _dump_ui_xml() -> ET.Element:
    subprocess.run(
        ["adb", "shell", "uiautomator", "dump", "/sdcard/hinge_ui.xml"],
        capture_output=True,
        check=True,
    )
    out = subprocess.run(
        ["adb", "shell", "cat", "/sdcard/hinge_ui.xml"],
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8", errors="replace")
    return ET.fromstring(out)


def _image_block(png: bytes) -> dict:
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/png",
            "data": base64.standard_b64encode(png).decode("utf-8"),
        },
    }


def _load_match_persona(mdir: Path) -> dict:
    p = mdir / "persona.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


def _save_match_persona(mdir: Path, name: str, update: dict) -> None:
    if not isinstance(update, dict):
        return
    cur = _load_match_persona(mdir)
    for k in ("likes", "dislikes", "pros", "cons", "topics_covered"):
        merged = list(dict.fromkeys([*(cur.get(k) or []), *(update.get(k) or [])]))
        cur[k] = [x for x in merged if str(x).strip()]
    for k in ("basics", "language", "engagement_level", "next_hook", "notes"):
        if update.get(k):
            cur[k] = update[k]
    cur["updated_at"] = datetime.now().isoformat(timespec="seconds")

    (mdir / "persona.json").write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")
    md_lines = [
        f"# {name.strip()} — Match Persona",
        "",
        f"**Basics:** {cur.get('basics', '')}",
        f"**Language:** {cur.get('language', 'English')} | **Engagement:** {cur.get('engagement_level', 'medium')}",
        "",
        "## Likes",
        *[f"- {x}" for x in cur.get("likes", [])],
        "",
        "## Dislikes",
        *[f"- {x}" for x in cur.get("dislikes", [])],
        "",
        "## Pros",
        *[f"- {x}" for x in cur.get("pros", [])],
        "",
        "## Cons",
        *[f"- {x}" for x in cur.get("cons", [])],
        "",
        "## Topics Covered",
        *[f"- {x}" for x in cur.get("topics_covered", [])],
        "",
        "## Next Hook",
        cur.get("next_hook", ""),
        "",
        "## Notes",
        cur.get("notes", ""),
        "",
    ]
    (mdir / "persona.md").write_text("\n".join(md_lines), encoding="utf-8")


def _draft_reply(
    name: str,
    chat_png: bytes,
    last_msg: str,
    mdir: Path,
    turns_count: int = 0,
    ig_already_shared: bool = False,
) -> dict:
    client = anthropic.Anthropic()
    profile_frames = [
        p.read_bytes()
        for p in sorted((mdir / "profile").glob("frame_*.png"))[:5]
    ]
    match_persona = _load_match_persona(mdir)
    raw_chat = (mdir / "chat.md").read_text(encoding="utf-8") if (mdir / "chat.md").exists() else ""
    chat_history = "\n".join(f"- {role}: {txt}" for role, txt in _parse_real_chat_lines(raw_chat))
    content = [_image_block(f) for f in [*profile_frames, chat_png]]
    content.append({
        "type": "text",
        "text": (
            f"The first {len(profile_frames)} image(s) are {name}'s Hinge profile screenshots; "
            f"the final image is the current Hinge chat with {name}.\n"
            f"Prior chat log:\n{chat_history[-2500:]}\n"
            f"Existing match persona notes: {json.dumps(match_persona, ensure_ascii=False)}.\n"
            f"Latest visible message: {last_msg!r}.\n"
            "Use deep thinking to craft a personalized, intelligent, impressive, flirty reply "
            "that connects her profile + chat history (matching her language: English or Hinglish if she uses Hindi), "
            "and return an updated persona_update."
        ),
    })
    resp = client.messages.create(
        model=config.MODEL,
        max_tokens=1500,
        output_config={"effort": "high"},
        system=_build_chat_system_prompt(turns_count, ig_already_shared),
        tools=[REPLY_TOOL],
        tool_choice={"type": "tool", "name": "submit_reply"},
        messages=[{"role": "user", "content": content}],
    )
    for block in resp.content:
        if block.type == "tool_use" and block.name == "submit_reply":
            if block.input.get("persona_update"):
                _save_match_persona(mdir, name, block.input["persona_update"])
            return block.input
    raise RuntimeError("Model did not call submit_reply")


def open_matches_tab() -> None:
    """Safely navigate to Matches tab; never tap blind coords over a paywall modal."""
    for _ in range(3):
        root = _dump_ui_xml()
        for n in root.iter("node"):
            desc = (n.attrib.get("content-desc") or "").strip()
            b = _parse_bounds(n.attrib.get("bounds", ""))
            if desc.lower().startswith("matches") and b and b[1] > 2100:
                adb.tap(*_center(b))
                adb.jitter_sleep("after_tap")
                time.sleep(1.2)
                return
        # No bottom nav visible (e.g. Hinge+ paywall or dialog) — press Back to dismiss.
        subprocess.run(["adb", "shell", "input", "keyevent", "4"], capture_output=True)
        time.sleep(1.0)


def ensure_on_matches_tab() -> None:
    """Verify Hinge is on the Matches tab; switch back if someone changed tabs."""
    for _ in range(3):
        root = _dump_ui_xml()
        on_matches = False
        matches_nav = None
        back_btn = None

        for n in root.iter("node"):
            txt = (n.attrib.get("text") or "").strip()
            desc = (n.attrib.get("content-desc") or "").strip()
            b = _parse_bounds(n.attrib.get("bounds", ""))
            if not b:
                continue
            if txt == "Matches" and b[1] < 450:
                on_matches = True
            elif desc.lower().startswith("matches") and b[1] > 2100:
                matches_nav = _center(b)
            elif desc == "Back" and b[1] < 400:
                back_btn = _center(b)

        if on_matches:
            return
        if matches_nav:
            adb.tap(*matches_nav)
            adb.jitter_sleep("after_tap")
            time.sleep(1.0)
            return
        if back_btn:
            adb.tap(*back_btn)
            adb.jitter_sleep("after_tap")
            time.sleep(0.8)
        else:
            # Dismiss any full-screen modal (e.g. Hinge+ paywall) without tapping purchase buttons.
            subprocess.run(["adb", "shell", "input", "keyevent", "4"], capture_output=True)
            time.sleep(1.0)


def find_matches_from_ui(target_name: str | None = None) -> list[dict]:
    """Parse Matches tab XML ($0) for 'Your turn' vs 'Their turn' sections."""
    root = _dump_ui_xml()
    nodes: list[tuple[int, int, int, int, str]] = []
    for n in root.iter("node"):
        txt = (n.attrib.get("text") or "").strip()
        b = _parse_bounds(n.attrib.get("bounds", ""))
        if txt and b and 400 <= b[1] <= 2150:
            nodes.append((*b, txt))
    nodes.sort(key=lambda item: (item[1], item[0]))

    your_y = None
    their_y = None
    for _, y0, _, _, txt in nodes:
        low = txt.lower()
        if low.startswith("your turn"):
            your_y = y0
        elif low.startswith("their turn"):
            their_y = y0

    rows: list[dict] = []
    for x0, y0, x1, y1, txt in nodes:
        low = txt.lower()
        if low.startswith(("your turn", "their turn")) or low == "matches":
            continue
        if x0 > 350:
            continue
        if your_y is not None and y0 > your_y and (their_y is None or y0 < their_y):
            bucket = "your_turn"
        elif their_y is not None and y0 > their_y:
            bucket = "their_turn"
        else:
            bucket = "unknown"

        if rows and abs(y0 - rows[-1]["_y0"]) < 100 and abs(x0 - rows[-1]["_x0"]) < 30:
            rows[-1]["preview"] = txt
            continue

        cx, cy = _center((x0, y0, x1, y1))
        rows.append({
            "name": txt,
            "bucket": bucket,
            "tap_x": cx,
            "tap_y": cy,
            "preview": "",
            "_x0": x0,
            "_y0": y0,
        })

    if target_name:
        t = target_name.strip().lower()
        return [m for m in rows if t in m["name"].lower()]
    return [m for m in rows if m["bucket"] == "your_turn"]


def inspect_chat_ui() -> dict:
    """Inspect open chat screen XML ($0) to check last_sender and tab/input coords."""
    root = _dump_ui_xml()
    input_box = None
    send_btn = None
    back_btn = None
    profile_tab = None
    chat_tab = None
    messages: list[tuple[int, str, str]] = []
    has_sent_status = False

    for n in root.iter("node"):
        txt = (n.attrib.get("text") or "").strip()
        desc = n.attrib.get("content-desc") or ""
        b = _parse_bounds(n.attrib.get("bounds", ""))
        if not b:
            continue

        if desc == "Back":
            back_btn = _center(b)
        elif txt == "Profile" and b[1] < 400:
            profile_tab = _center(b)
        elif txt == "Chat" and b[1] < 400:
            chat_tab = _center(b)
        elif txt == "Send a message":
            input_box = _center(b)
        elif desc in ("Send", "Send message"):
            send_btn = _center(b)
        elif desc.lstrip().startswith("You:"):
            clean = desc.strip().removeprefix("You:").strip()
            messages.append((b[1], "me", clean))
        elif txt == "Sent" and b[0] > 700 and b[1] > 500:
            has_sent_status = True
        elif 400 < b[1] < 2100 and desc and ":" in desc and not desc.endswith("'s photo"):
            # Her chat bubbles have text='' and content-desc='<Name> : <message>.'
            msg_part = desc.split(":", 1)[1].strip()
            if msg_part:
                messages.append((b[1], "her", msg_part))
        elif b[1] > 400 and b[3] < 2100 and txt and txt not in (
            "Press and hold to reply or react",
            "Chat",
            "Profile",
        ) and not txt.startswith(("Today ", "Yesterday ", "Get notifications", "Timing is everything", "Enable for ")):
            # Right-aligned caption bubble (x0 > 400) is my initial photo/prompt comment; left-aligned is hers.
            sender = "me" if b[0] > 400 else "her"
            messages.append((b[1], sender, txt))

    messages.sort(key=lambda m: m[0])
    last_sender = messages[-1][1] if messages else ("me" if has_sent_status else "none")
    last_text = messages[-1][2] if messages else ("Sent" if has_sent_status else "")
    return {
        "last_sender": last_sender,
        "last_text": last_text,
        "messages": messages,
        "input_box": input_box,
        "send_btn": send_btn,
        "back_btn": back_btn,
        "profile_tab": profile_tab,
        "chat_tab": chat_tab,
    }


def _save_match_profile_if_missing(name: str, ui: dict) -> None:
    mdir = MATCHES_DIR / _slug(name)
    profile_dir = mdir / "profile"
    if (profile_dir / "frame_00.png").exists() or not ui.get("profile_tab"):
        return
    profile_dir.mkdir(parents=True, exist_ok=True)
    adb.tap(*ui["profile_tab"])
    adb.jitter_sleep("after_tap")
    time.sleep(0.8)

    prev_bytes: bytes | None = None
    saved = 0
    for idx in range(config.FRAMES_PER_PROFILE):
        png = adb.screenshot()
        if prev_bytes is not None and png == prev_bytes:
            break
        (profile_dir / f"frame_{idx:02d}.png").write_bytes(png)
        prev_bytes = png
        saved += 1
        if idx < config.FRAMES_PER_PROFILE - 1:
            adb.scroll_down()
            adb.jitter_sleep("after_scroll")

    print(f"[chat] saved {saved} profile screenshot(s) -> {profile_dir}")
    if ui.get("chat_tab"):
        adb.tap(*ui["chat_tab"])
        adb.jitter_sleep("after_tap")
        time.sleep(0.5)


def reply_to_match(match: dict, dry_run: bool = True) -> None:
    name = match["name"]
    print(f"\n[chat] opening {name} ({match['bucket']}) at ({match['tap_x']}, {match['tap_y']})...")
    adb.tap(match["tap_x"], match["tap_y"])
    adb.jitter_sleep("after_tap")
    time.sleep(1.0)

    ui = inspect_chat_ui()
    mdir = MATCHES_DIR / _slug(name)
    mdir.mkdir(parents=True, exist_ok=True)
    existing = (mdir / "chat.md").read_text(encoding="utf-8") if (mdir / "chat.md").exists() else ""
    existing_norms = {_norm_msg_text(txt) for _, txt in _parse_real_chat_lines(existing)}
    for _, sender, text in ui.get("messages", []):
        norm_text = _norm_msg_text(text)
        if norm_text and norm_text not in existing_norms:
            _log_match_event(name, sender, text)
            existing_norms.add(norm_text)
    _save_match_profile_if_missing(name, ui)

    chat_png = adb.screenshot()
    (mdir / "chat_latest.png").write_bytes(chat_png)

    print(f"[chat] {name}: last_sender={ui['last_sender']} | last_text={ui['last_text']!r}")
    if ui["last_sender"] == "me":
        print(f"[chat] skipping {name} — last message is from me (no double-text).")
    else:
        chat_log = (mdir / "chat.md").read_text(encoding="utf-8") if (mdir / "chat.md").exists() else ""
        real_msgs = _parse_real_chat_lines(chat_log)
        turns_count = sum(1 for role, _ in real_msgs if role == "me")
        ig_handle = (os.environ.get("HINGE_INSTAGRAM") or _load_persona().get("instagram") or "").strip().lstrip("@")
        ig_already_shared = bool(
            ig_handle and any(role == "me" and ig_handle.lower() in txt.lower() for role, txt in real_msgs)
        )
        res = _draft_reply(
            name,
            chat_png,
            ui["last_text"],
            mdir=mdir,
            turns_count=turns_count,
            ig_already_shared=ig_already_shared,
        )
        print(f"[chat] {name}: should_reply={res['should_reply']} | reason={res['reason']}")
        print(f"[chat] draft: {res['reply']!r}")

        if res["should_reply"] and res["reply"].strip() and not dry_run:
            box = ui["input_box"] or (230, 2271)
            adb.tap(*box)
            adb.jitter_sleep("after_tap")
            adb.input_text(res["reply"].strip())
            time.sleep(0.8)
            post_ui = inspect_chat_ui()
            if post_ui["send_btn"]:
                adb.tap(*post_ui["send_btn"])
                adb.jitter_sleep("after_like_sent")
                _log_match_event(name, "me (sent)", res["reply"].strip())
                print(f"[chat] sent reply to {name}!")
            else:
                print(f"[chat] WARN: Send button not found after typing for {name}.")
        elif dry_run and res["reply"].strip():
            _log_match_event(name, "draft (dry-run)", res["reply"].strip(), filename="dry_runs.md")
            print("[chat] DRY-RUN — not sending.")

    back = ui["back_btn"] or config.COORDS["back_arrow"]
    adb.tap(*back)
    adb.jitter_sleep("after_tap")


def process_once(target_name: str | None, max_chats: int, dry_run: bool, seen_previews: dict[str, str] | None = None) -> int:
    ensure_on_matches_tab()
    processed: set[str] = set()
    scroll_attempts = 0
    while len(processed) < max_chats:
        matches = find_matches_from_ui(target_name=target_name)
        next_match = None
        for m in matches:
            key = m["name"].lower()
            if key in processed:
                continue
            if seen_previews is not None and seen_previews.get(key) == m.get("preview", ""):
                continue
            next_match = m
            break

        if next_match is None:
            if target_name or scroll_attempts >= 2:
                break
            adb._humanized_swipe(540, 1850, 540, 1450, 400)
            adb.jitter_sleep("after_scroll")
            scroll_attempts += 1
            continue

        scroll_attempts = 0
        key = next_match["name"].lower()
        processed.add(key)
        if seen_previews is not None:
            seen_previews[key] = next_match.get("preview", "")
        reply_to_match(next_match, dry_run=dry_run)

    return len(processed)


def main() -> None:
    parser = argparse.ArgumentParser(description="Hinge AI Wingman match chat responder")
    parser.add_argument("--send", action="store_true", help="Actually send replies (default is dry-run)")
    parser.add_argument("--dry-run", action="store_true", help="Preview replies without sending (default)")
    parser.add_argument("--match", type=str, default=None, help="Inspect/reply to a specific match by name")
    parser.add_argument("--max", type=int, default=5, help="Max conversations to reply to per pass")
    parser.add_argument("--watch", action="store_true", help="Poll Matches tab for new messages at $0 cost")
    parser.add_argument("--interval", type=int, default=60, help="Watch poll interval in seconds (default 60)")
    parser.add_argument("--persona", type=str, default=None, help="Persona name under personas/<name>.json")
    parser.add_argument("--list-personas", action="store_true", help="List available personas and exit")
    args = parser.parse_args()
    if args.list_personas:
        print("Available personas:", ", ".join(config.list_personas()))
        print("Active persona:   ", config.ACTIVE_PERSONA)
        return
    if args.persona:
        config.ACTIVE_PERSONA = args.persona
    config.get_persona_path(config.ACTIVE_PERSONA)

    dry_run = not args.send
    adb.check_device()
    print(f"[chat] mode={'LIVE (will send)' if not dry_run else 'DRY-RUN'} | watch={args.watch} | persona={config.ACTIVE_PERSONA}")
    open_matches_tab()

    if not args.watch:
        n = process_once(args.match, args.max, dry_run)
        print(f"[chat] done — processed {n} match(es).")
        return

    seen_previews: dict[str, str] = {}
    while True:
        try:
            n = process_once(args.match, args.max, dry_run, seen_previews=seen_previews)
            ts = datetime.now().strftime("%H:%M:%S")
            print(f"[watch {ts}] checked Matches ($0 XML) — processed {n} new/updated chat(s). Sleeping {args.interval}s...")
        except KeyboardInterrupt:
            print("\n[watch] stopped.")
            break
        except Exception as e:
            print(f"[watch] error: {e!r} — retrying in {args.interval}s...")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
