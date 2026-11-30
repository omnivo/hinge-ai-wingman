"""Hinge AI Wingman orchestrator."""

import argparse
import hashlib
import io
import re
import shutil
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from PIL import Image

from wingman import adb
from wingman import config
from wingman import metrics
from wingman import vision
from wingman.judge_common import load_backend

judge = load_backend().judge


def _dump_ui_xml(remote_path: str = "/sdcard/hinge_check.xml") -> ET.Element:
    """Dump and parse Android UIAutomator hierarchy XML at $0 cost."""
    subprocess.run(
        ["adb", "shell", "uiautomator", "dump", remote_path],
        capture_output=True, check=True,
    )
    raw = subprocess.run(
        ["adb", "shell", "cat", remote_path],
        capture_output=True, check=True,
    ).stdout.decode("utf-8", errors="replace")
    return ET.fromstring(raw)


def _is_active_profile() -> tuple[bool, str]:
    """Check ($0 XML) whether the current Discover profile shows Active today/now."""
    try:
        root = _dump_ui_xml("/sdcard/hinge_active.xml")
    except Exception:
        return True, "xml_error"

    has_profile_ui = False
    has_compose_overlay = False
    for n in root.iter("node"):
        txt = (n.attrib.get("text") or "").strip()
        desc = (n.attrib.get("content-desc") or "").strip()
        bounds = n.attrib.get("bounds") or ""
        if desc in ("Send like with message", "Edit comment"):
            has_compose_overlay = True
        if desc.startswith("Skip ") or desc.endswith("'s photo"):
            has_profile_ui = True
        # Profile status badge sits below the filter bar (y > 300)
        if txt.lower() in ("active now", "active today"):
            try:
                y0 = int(bounds.split(",")[1].split("]")[0])
            except Exception:
                y0 = 400
            if y0 > 300:
                return True, txt
    if has_compose_overlay:
        subprocess.run(["adb", "shell", "input", "keyevent", "4"], capture_output=True)
        time.sleep(0.8)
        return _is_active_profile()
    if not has_profile_ui:
        return True, "no_profile_header"
    return False, "inactive"


def _is_paywall_screen() -> bool:
    """Detect Hinge+ / HingeX / out-of-likes paywall via UIAutomator XML ($0)."""
    try:
        root = _dump_ui_xml("/sdcard/hinge_check.xml")
    except Exception:
        return False
    texts = " ".join(
        ((n.attrib.get("text") or "") + " " + (n.attrib.get("content-desc") or "")).strip()
        for n in root.iter("node")
    ).lower()
    return any(
        k in texts
        for k in (
            "out of free likes",
            "out of likes",
            "get hinge+",
            "get hingex",
            "upgrade to hinge",
            "unlimited likes",
        )
    )


def _profile_region_hash(png: bytes) -> str:
    """md5 over a cropped region of the frame, excluding status bar (clock
    ticks every minute) and bottom nav (badges flicker). Two screenshots
    of the same profile taken 60+ seconds apart should produce the same
    hash; two different profiles should always differ."""
    img = Image.open(io.BytesIO(png))
    w, h = img.size
    crop = img.crop((0, 120, w, h - 220))
    return hashlib.md5(crop.tobytes()).hexdigest()


def capture_profile() -> list[bytes]:
    """Scroll through the current profile, returning a list of PNG frames."""
    frames = []
    frames.append(adb.screenshot())
    adb.jitter_sleep("after_screenshot")

    for _ in range(config.FRAMES_PER_PROFILE - 1):
        adb.scroll_down()
        adb.jitter_sleep("after_scroll")
        frames.append(adb.screenshot())
        adb.jitter_sleep("after_screenshot")

    return frames


def scroll_back_to_top(swipes: int | None = None) -> None:
    """Scroll back to the top of the profile, stopping early once at top."""
    if swipes is None:
        swipes = config.FRAMES_PER_PROFILE + 2
    prev_hash = _profile_region_hash(adb.screenshot())
    for _ in range(swipes):
        adb.scroll_up()
        adb.jitter_sleep("after_scroll")
        cur_hash = _profile_region_hash(adb.screenshot())
        if cur_hash == prev_hash:
            break
        prev_hash = cur_hash


def do_skip() -> None:
    """Tap the X to advance to the next profile. Always taps (even in dry run);
    advancing is needed for the loop to see new profiles."""
    x, y = config.COORDS["skip_button"]
    adb.tap(x, y)
    adb.jitter_sleep("after_skip")


def _frame_thumb(png: bytes):
    im = Image.open(io.BytesIO(png)).convert("L").crop((0, 260, 1080, 2150)).resize((36, 64))
    return np.asarray(im, dtype=np.float32)


def _scroll_to_target_frame(frames: list[bytes], target_frame: int) -> None:
    """Navigate from the bottom of the profile back to frames[target_frame] by matching thumbnails."""
    target = max(0, min(target_frame, len(frames) - 1))
    if target == len(frames) - 1:
        return  # already at the final captured frame
    if target == 0:
        scroll_back_to_top(swipes=config.FRAMES_PER_PROFILE + 2)
        return

    goal = _frame_thumb(frames[target])
    best_dist = float("inf")
    worse_streak = 0
    for _ in range(len(frames) + 2):
        cur_png = adb.screenshot()
        dist = float(np.mean((_frame_thumb(cur_png) - goal) ** 2))
        if dist < best_dist:
            best_dist = dist
            worse_streak = 0
        else:
            worse_streak += 1
        if dist < 120.0 or worse_streak >= 2:
            if worse_streak >= 2:
                # Overshot slightly upward; nudge back down once
                adb.scroll_down()
                adb.jitter_sleep("after_scroll")
            return
        adb.scroll_up()
        adb.jitter_sleep("after_scroll")


def do_like(
    message: str = "",
    target_frame: int = 0,
    target_heart_position: str = "upper",
    frames: list[bytes] | None = None,
) -> None:
    """In live mode: navigate to target_frame, tap exact heart, type message, tap Send Like."""
    if config.DRY_RUN:
        do_skip()
        return
    if frames:
        _scroll_to_target_frame(frames, target_frame)
    else:
        scroll_back_to_top(swipes=config.FRAMES_PER_PROFILE + 2)

    hearts = vision.find_all_hearts(adb.screenshot())
    if not hearts and target_frame > 0:
        scroll_back_to_top(swipes=target_frame + 2)
        hearts = vision.find_all_hearts(adb.screenshot())
    if not hearts:
        raise RuntimeError("vision: couldn't find photo heart after scroll-back")

    heart_xy = hearts[-1] if (target_heart_position == "lower" and len(hearts) >= 2) else hearts[0]
    # If the chosen heart sits too low on screen, scroll down slightly so the compose card fits.
    if heart_xy[1] > 1600:
        adb.swipe(540, 1500, 540, 900, 320)
        adb.jitter_sleep("after_scroll")
        new_hearts = vision.find_all_hearts(adb.screenshot())
        if new_hearts:
            # Pick the heart closest to the shifted y (~600px higher)
            expected_y = heart_xy[1] - 550
            heart_xy = min(new_hearts, key=lambda pt: abs(pt[1] - expected_y))
    adb.tap(*heart_xy)
    adb.jitter_sleep("after_tap")

    send_xy = vision.find_send_like(adb.screenshot())
    if send_xy is None:
        # Same reasoning as the heart fallback above — silent fallback
        # masks a real failure and traps the loop. Skip instead.
        raise RuntimeError("vision: couldn't find Send Like after heart tap")
    comment_xy = vision.find_comment_input(send_xy)

    if message:
        adb.tap(*comment_xy)
        adb.jitter_sleep("after_tap")
        # Snapshot empty-field text-pixel baseline so we can detect when
        # the typed text has actually landed in the EditText buffer.
        empty_pixels = vision.comment_field_text_pixels(adb.screenshot(), send_xy)
        adb.input_text(message)
        # Poll for the field to fill. Under host CPU contention (e.g. a
        # game running alongside the emulator) `input text` events can
        # dispatch slower than expected — short fixed waits drop chars.
        # Expected pixel count grows with message length; require we see
        # well above the empty baseline before sending.
        deadline = time.monotonic() + 15
        target_pixels = empty_pixels + max(150, 20 * len(message))
        while time.monotonic() < deadline:
            time.sleep(1.0)
            current = vision.comment_field_text_pixels(adb.screenshot(), send_xy)
            if current >= target_pixels:
                break
        else:
            print(f"WARN: typed text didn't reach expected pixel density "
                  f"(have {current}, want {target_pixels}) — sending anyway.")
        # Typed text can wrap to multiple lines, expanding the comment
        # field and pushing Send Like down. Re-find against the post-type
        # screen so the tap lands on the actual button position.
        post_type_xy = vision.find_send_like(adb.screenshot())
        if post_type_xy is not None:
            send_xy = post_type_xy
    adb.tap(*send_xy)
    adb.jitter_sleep("after_like_sent")


def _write_profile_artifacts(frames: list[bytes], decision, profile_idx: int) -> None:
    bucket = "liked" if decision.decision == "like" else "skipped"
    bucket_dir = config.DEBUG_DIR / bucket
    bucket_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-z0-9]", "", (decision.name or "unknown").lower()) or "unknown"
    ts = datetime.now().isoformat(timespec="seconds")

    details = (
        f"name: {decision.name}\n"
        f"decision: {decision.decision}\n"
        f"confidence: {decision.confidence}\n"
        f"reasoning: {decision.reasoning}\n"
        f"message: {decision.message}\n"
        f"message_archetype: {decision.message_archetype}\n"
        f"prompt_referenced: {decision.prompt_referenced}\n"
        f"skip_reason: {decision.skip_reason}\n"
        f"timestamp: {ts}\n"
    )

    folder = bucket_dir / f"{profile_idx:02d}_{safe_name}"
    imgs = folder / "imgs"
    imgs.mkdir(parents=True, exist_ok=True)
    for i, png in enumerate(frames):
        (imgs / f"frame_{i:02d}.png").write_bytes(png)
    (folder / "decision.txt").write_text(details, encoding="utf-8")

    # Also save liked profiles under people/<name>/profile/ for quick lookup.
    if decision.decision == "like":
        pdir = config.BASE_DIR / "people" / f"{profile_idx:02d}_{safe_name}"
        pimgs = pdir / "profile"
        pimgs.mkdir(parents=True, exist_ok=True)
        for i, png in enumerate(frames):
            (pimgs / f"frame_{i:02d}.png").write_bytes(png)
        (pdir / "profile.md").write_text(f"# {decision.name}\n\n```text\n{details}```\n", encoding="utf-8")


def save_debug(frames: list[bytes], decision, profile_idx: int) -> None:
    if not config.SAVE_DEBUG_FRAMES:
        return
    threading.Thread(
        target=_write_profile_artifacts,
        args=(list(frames), decision, profile_idx),
        daemon=True,
    ).start()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Hinge AI Wingman — Discover & match chat runner")
    p.add_argument(
        "--mode",
        default=None,
        help="Override config.ACTIVE_MODE for this run (one-shot). "
             "Must match a file under modes/<name>.py.",
    )
    p.add_argument(
        "--persona",
        default=None,
        help="Override config.ACTIVE_PERSONA for this run (one-shot). "
             "Must match a file under personas/<name>.json.",
    )
    p.add_argument(
        "--list-personas",
        action="store_true",
        help="List available personas under personas/*.json and exit.",
    )
    p.add_argument(
        "--set-filters",
        action="store_true",
        help="Before looping, drive the in-app age slider to match the "
             "active mode's AGE_MIN/AGE_MAX. Requires filter_coords.json "
             "(see calibrate_filters.py).",
    )
    p.add_argument(
        "--location",
        default=None,
        help="Before looping, change Hinge's 'My neighborhood' to the "
             "named city (resolved via locations.json). Orthogonal to "
             "--mode. Requires location_coords.json + Hinge+/X for "
             "out-of-area changes.",
    )
    p.add_argument(
        "--rotate",
        default=None,
        help="Named rotation path from locations.json _rotations (e.g. "
             "'atl'). When Hinge's 'You've seen everyone' screen appears, "
             "advance to the next city in the rotation. Loops back to "
             "start when exhausted.",
    )
    p.add_argument(
        "--continuous",
        action="store_true",
        help="When daily like cap or Hinge+ paywall is hit, sleep --retry-hours "
             "(default 24.5h) and automatically start the next session.",
    )
    p.add_argument(
        "--retry-hours",
        type=float,
        default=24.5,
        help="Hours to wait before retrying in --continuous mode (default 24.5).",
    )
    return p.parse_args(argv)


def _ensure_hinge_foreground() -> None:
    """Bring co.hinge.app back to foreground if mCurrentFocus is not Hinge."""
    out = subprocess.run(
        ["adb", "shell", "dumpsys", "window"],
        capture_output=True, text=True,
    ).stdout
    focus_lines = [l for l in out.splitlines() if "mCurrentFocus" in l]
    if any("co.hinge.app" in l for l in focus_lines):
        return
    subprocess.run(
        ["adb", "shell", "monkey", "-p", "co.hinge.app", "-c", "android.intent.category.LAUNCHER", "1"],
        capture_output=True,
    )
    time.sleep(2.5)


def _matches_has_notification() -> bool:
    """Check ($0 XML) if the Matches bottom-nav icon shows a notification/badge."""
    try:
        root = _dump_ui_xml("/sdcard/hinge_nav.xml")
    except Exception:
        return False
    for n in root.iter("node"):
        desc = (n.attrib.get("content-desc") or "").strip()
        if desc.lower().startswith("matches") and desc.lower() != "matches":
            return True
    return False


def _reply_priority_chats(seen_previews: dict[str, str] | None = None) -> None:
    """Drain all pending 'Your turn' replies before any Discover swiping."""
    from wingman import chat
    total = 0
    try:
        while True:
            n = chat.process_once(None, 10, False, seen_previews=seen_previews)
            total += n
            if n == 0:
                break
        if total:
            print(f"[priority-chat] replied to {total} pending chat(s) before Discover.")
    except Exception as e:
        print(f"[priority-chat] check failed: {e!r}")


def _run_session(args: argparse.Namespace, seen_previews: dict[str, str] | None = None) -> str:
    args = _parse_args()
    load_dotenv()

    if args.mode:
        config.ACTIVE_MODE = args.mode
        config._apply_mode()
    if args.persona:
        config.ACTIVE_PERSONA = args.persona
    config.get_persona_path(config.ACTIVE_PERSONA)

    serial = adb.check_device()
    print(f"Connected to: {serial}")
    age_band = (
        f"age {config.AGE_MIN}-{config.AGE_MAX}"
        if (config.AGE_MIN is not None or config.AGE_MAX is not None)
        else "no age gate"
    )
    print(f"Mode:     {config.MODE_NAME} ({age_band})")
    print(f"Persona:  {config.ACTIVE_PERSONA} (available: {', '.join(config.list_personas())})")
    print(f"Run:      {'DRY RUN (no taps)' if config.DRY_RUN else 'LIVE (will tap)'}")
    print(f"Max likes: {config.MAX_LIKES_PER_SESSION}, "
          f"max profiles: {config.MAX_PROFILES_PER_SESSION}")

    if args.set_filters:
        if config.AGE_MIN is None and config.AGE_MAX is None:
            print("--set-filters requested but active mode has no age range; "
                  "skipping in-app filter step.")
        else:
            from wingman import filters
            print(f"Setting in-app age filter to {config.AGE_MIN}-{config.AGE_MAX}...")
            filters.set_age_range(config.AGE_MIN, config.AGE_MAX)

    if args.location:
        from wingman import locations
        resolved = locations.resolve(args.location)
        print(f"Setting location to '{args.location}' (search: '{resolved}')...")
        locations.set_location(args.location)

    rotation_list: list[str] | None = None
    rotation_idx: int = 0
    if args.rotate:
        from wingman import locations
        rotation_list = locations.get_rotation(args.rotate)
        # If --location was also set, start the rotation at that location if
        # it's in the list; otherwise prepend it (don't replace the rotation).
        if args.location and args.location in rotation_list:
            rotation_idx = rotation_list.index(args.location)
        print(f"Rotation '{args.rotate}': {rotation_list} (starting at "
              f"index {rotation_idx} = '{rotation_list[rotation_idx]}')")

    if args.continuous:
        _ensure_hinge_foreground()
        _reply_priority_chats(seen_previews)

    _ensure_hinge_foreground()
    print("Opening Discover tab...")
    adb.tap(*config.COORDS["nav_discover"])
    time.sleep(2.0)
    print("Starting in 3s. Make sure Hinge is open on the Discover tab.")
    time.sleep(3)

    likes_sent = 0
    skips = 0
    profiles_seen = 0
    total_cost = 0.0
    total_seconds = 0.0
    last_frame0_hash: str | None = None
    duplicate_streak = 0

    while profiles_seen < config.MAX_PROFILES_PER_SESSION:
        if args.continuous and profiles_seen > 0 and (_matches_has_notification() or profiles_seen % 3 == 0):
            _reply_priority_chats(seen_previews)
            adb.tap(*config.COORDS["nav_discover"])
            time.sleep(1.5)
        profiles_seen += 1
        print(f"\n--- Profile {profiles_seen} ---")

        t0 = time.monotonic()
        _ensure_hinge_foreground()
        if _is_paywall_screen():
            print("\nOut-of-likes / Hinge+ paywall detected — stopping session.")
            break
        if getattr(config, "REQUIRE_ACTIVE_TODAY", True):
            active, badge = _is_active_profile()
            if not active:
                print(f"SKIP ($0 XML): profile not Active today/now ({badge}).")
                do_skip()
                skips += 1
                continue
        frames = capture_profile()
        t_capture = time.monotonic() - t0
        print(f"Captured {len(frames)} frames")

        # Out-of-candidates detection: if frame 0 shows the "You've seen
        # everyone for now" screen, we're stuck. If --rotate is on, advance
        # to the next city; otherwise just break since further iteration
        # would just force-skip nothing.
        if rotation_list is not None:
            from wingman import locations
            if locations.is_out_of_candidates(frames[0]):
                rotation_idx = (rotation_idx + 1) % len(rotation_list)
                next_city = rotation_list[rotation_idx]
                print(f"OUT OF CANDIDATES — rotating to '{next_city}' "
                      f"(index {rotation_idx}/{len(rotation_list) - 1}).")
                try:
                    locations.set_location(next_city)
                except Exception as e:
                    print(f"set_location failed: {e!r} — continuing in place.")
                last_frame0_hash = None
                duplicate_streak = 0
                profiles_seen -= 1  # don't count the empty-state capture
                continue

        # If frame 0 is identical to the previous profile's frame 0, Hinge
        # didn't advance after our last action — force-skip rather than
        # burning another ~$0.035 re-judging the same person. Escalate the
        # delay if we keep duplicating, in case Hinge needs a beat to
        # recover from an "out of likes" / popup state.
        #
        # Hash a cropped region of frame 0 (excluding status bar at top and
        # nav bar at bottom). The status-bar clock ticks every minute and
        # the nav-bar can show transient badges; both make raw-bytes md5
        # diverge across iterations even when the *profile* is identical,
        # which silently breaks duplicate detection. Cropping isolates the
        # part of the screen that actually identifies the profile.
        frame0_hash = _profile_region_hash(frames[0])
        if frame0_hash == last_frame0_hash:
            duplicate_streak += 1
            print(f"DUPLICATE: frame 0 matches previous profile "
                  f"(streak {duplicate_streak}). Force-skipping without judge.")
            try:
                do_skip()
            except Exception as e:
                print(f"Skip failed during duplicate recovery: {e!r}")
            time.sleep(min(2 + duplicate_streak * 2, 15))
            continue
        last_frame0_hash = frame0_hash
        duplicate_streak = 0

        t1 = time.monotonic()
        decision = None
        fatal_error = None
        for attempt in range(3):
            try:
                decision = judge(frames)
                break
            except Exception as e:
                err = repr(e)
                print(f"Judge attempt {attempt + 1}/3 failed: {e}")
                # Halt on errors that won't recover with a retry — burning
                # through Hinge swipes blind (force-skipping every profile
                # without a real decision) eats the daily quota and looks
                # robotic to Hinge. Saw this once when the Anthropic credit
                # balance hit zero mid-run: 124 profiles got blindly skipped
                # before we noticed.
                if any(s in err for s in (
                    "credit balance is too low",
                    "authentication_error",
                    "invalid_api_key",
                    "permission_error",
                )):
                    fatal_error = err
                    break
                if attempt < 2:
                    time.sleep(5 * (attempt + 1))
        if fatal_error is not None:
            print(f"\nFATAL judge error — halting loop instead of burning "
                  f"Hinge swipes:\n  {fatal_error}")
            break
        t_judge = time.monotonic() - t1
        if decision is None:
            print("Judge failed 3 times — skipping this profile to keep the loop alive.")
            do_skip()
            continue

        print(f"Name:     {decision.name}")
        print(f"Decision: {decision.decision} ({decision.confidence}) "
              f"[{decision.skip_reason if decision.decision == 'skip' else decision.message_archetype}]")
        print(f"Reason:   {decision.reasoning}")
        if decision.message:
            print(f"Message:  {decision.message}")
        save_debug(frames, decision, profiles_seen)

        # Stop immediately if Hinge's out-of-likes / Hinge+ paywall appeared (even if decision == like).
        reason_lower = decision.reasoning.lower()
        if any(
            k in reason_lower
            for k in (
                "out of free likes",
                "out of likes",
                "like limit",
                "paywall",
                "subscription upsell",
                "hinge+",
                "hingex",
                "subscription",
            )
        ):
            print("\nOut-of-likes / Hinge+ paywall detected — stopping session.")
            break

        t2 = time.monotonic()
        if decision.decision == "like":
            if likes_sent >= config.MAX_LIKES_PER_SESSION:
                print(f"Hit max likes cap ({config.MAX_LIKES_PER_SESSION}). Stopping.")
                break
            try:
                do_like(
                    decision.message,
                    target_frame=decision.target_frame,
                    target_heart_position=decision.target_heart_position,
                    frames=frames,
                )
                likes_sent += 1
            except Exception as e:
                print(f"do_like failed: {e!r} — recovering by skipping this profile.")
                try:
                    do_skip()
                except Exception as e2:
                    print(f"do_skip recovery also failed: {e2!r} — loop will retry next iter.")
                skips += 1
        else:
            do_skip()
            skips += 1
        t_act = time.monotonic() - t2

        timing = {
            "capture_seconds": round(t_capture, 2),
            "judge_seconds":   round(t_judge, 2),
            "act_seconds":     round(t_act, 2),
            "total_seconds":   round(t_capture + t_judge + t_act, 2),
        }
        metrics.log_profile(profiles_seen, decision, timing)
        total_cost += metrics.estimated_cost(decision.usage)
        total_seconds += timing["total_seconds"]
        metrics.print_running_totals(
            profiles_seen, likes_sent, skips, total_cost, total_seconds,
        )

    print(f"\nDone. {likes_sent} likes sent across {profiles_seen} profiles.")
    return "ok"


def main() -> int:
    args = _parse_args()
    if args.list_personas:
        print("Available personas:", ", ".join(config.list_personas()))
        print("Active persona:   ", config.ACTIVE_PERSONA)
        return 0
    seen_previews: dict[str, str] = {}
    while True:
        _run_session(args, seen_previews=seen_previews)
        if not args.continuous:
            return 0
        from wingman import chat
        wait_secs = max(60, int(args.retry_hours * 3600))
        deadline = time.monotonic() + wait_secs
        resume_at = datetime.now() + timedelta(seconds=wait_secs)
        print(
            f"\n[continuous] Discover paused for {args.retry_hours}h "
            f"(until {resume_at.strftime('%Y-%m-%d %H:%M:%S')}). "
            f"Watching Matches chat at $0..."
        )
        try:
            chat.open_matches_tab()
            while time.monotonic() < deadline:
                try:
                    n = chat.process_once(None, 5, False, seen_previews=seen_previews)
                    ts = datetime.now().strftime("%H:%M:%S")
                    print(f"[watch {ts}] checked Matches ($0 XML) — processed {n} chat(s).")
                except Exception as e:
                    print(f"[watch] error: {e!r}")
                sleep_s = min(60.0, max(0.0, deadline - time.monotonic()))
                if sleep_s > 0:
                    time.sleep(sleep_s)
        except KeyboardInterrupt:
            print("\n[continuous] Stopped by user.")
            return 0
        # Return to Discover tab before starting the next session
        adb.tap(*config.COORDS["nav_discover"])
        time.sleep(2.0)


if __name__ == "__main__":
    sys.exit(main())
