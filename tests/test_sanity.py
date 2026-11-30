"""Sanity & unit test suite for Hinge AI Wingman."""

import importlib
import io
import os
import py_compile
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from wingman import adb, chat, config, judge_common, runner, vision


def test_package_imports_and_paths():
    assert config.BASE_DIR.is_dir()
    assert (config.BASE_DIR / "modes").is_dir()
    assert (config.BASE_DIR / "personas" / "example.json").is_file()
    for mod in (
        "wingman.adb",
        "wingman.chat",
        "wingman.config",
        "wingman.filters",
        "wingman.judge",
        "wingman.judge_common",
        "wingman.judge_ollama",
        "wingman.locations",
        "wingman.matches_scan",
        "wingman.metrics",
        "wingman.runner",
        "wingman.scan_self",
        "wingman.vision",
    ):
        assert importlib.import_module(mod) is not None


def test_tools_compile_cleanly():
    for path in (config.BASE_DIR / "tools").glob("*.py"):
        py_compile.compile(str(path), doraise=True)


def test_persona_discovery_and_errors():
    personas = config.list_personas()
    assert "example" in personas
    assert config.get_persona_path("example").name == "example.json"
    with pytest.raises(ValueError, match="Available personas"):
        config.get_persona_path("__nonexistent_persona__")


def test_humanize_text_preserves_case():
    assert adb.humanize_text("Your vibe is cool, you are funny.") == "Ur vibe is cool, u are funny."
    assert adb.humanize_text("You're wild ngl") == "Ur wild ngl"
    assert adb.humanize_text("arre kya scene hai tbh") == "arre kya scene hai tbh"


def test_judge_schema_has_candidates_and_target_fields():
    req = set(judge_common.DECIDE_INPUT_SCHEMA["required"])
    assert {"message_candidates", "message", "target_frame", "target_heart_position"} <= req
    prompt = judge_common.build_system_prompt()
    assert "Active today" in prompt or "Active now" in prompt


def test_chat_prompt_and_ig_window(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ACTIVE_PERSONA", "example")
    monkeypatch.delenv("HINGE_INSTAGRAM", raising=False)

    p2 = chat._build_chat_system_prompt(turns_count=2, ig_already_shared=False)
    assert "your_ig_handle" in p2
    assert "2/10-15 msgs from ur side" in p2
    assert "Do NOT share ur Instagram handle before 10 messages" in p2
    assert "natural sentence capitalization" in p2

    p10 = chat._build_chat_system_prompt(turns_count=10, ig_already_shared=False)
    assert "OPTIONAL WINDOW — 10/15 msgs from ur side" in p10

    p15 = chat._build_chat_system_prompt(turns_count=15, ig_already_shared=False)
    assert "ACTIVE — 15 msgs from ur side" in p15

    p_shared = chat._build_chat_system_prompt(turns_count=15, ig_already_shared=True)
    assert "Do NOT repeat ur handle" in p_shared

    monkeypatch.setenv("HINGE_INSTAGRAM", "env_override_ig")
    assert "env_override_ig" in chat._build_chat_system_prompt(2, False)

    # Verify dry-runs are excluded from message counts & chat.md logs, and me (sent) + me dupes count once
    sample_log = (
        "# Priya\n\n"
        "- **[2026-11-30 16:00:44] me:** U do look cute though!\n"
        "- **[2026-11-30 16:00:44] me:** Up?.\n"
        "- **[2026-11-30 16:00:54] her:** At 2.30 on a monday morning??.\n"
        "- **[2026-11-30 16:00:54] draft (dry-run):** someone has to keep the city awake your_ig_handle\n"
        "- **[2026-11-30 16:03:51] me (sent):** my life is basically a crime thriller.\n"
        "- **[2026-11-30 21:09:54] me:** my life is basically a crime thriller..\n"
        "- **[2026-11-30 21:09:54] her:** What happened?\n"
        "- **[2026-11-30 21:11:01] me (sent):** classified info tbh\n"
    )
    real_msgs = chat._parse_real_chat_lines(sample_log)
    assert chat._count_my_sent_messages(sample_log) == 4
    assert all("dry-run" not in txt for _, txt in real_msgs)
    assert not any(role == "me" and "your_ig_handle" in txt for role, txt in real_msgs)

    # Dry-run events write to dry_runs.md without touching chat.md
    monkeypatch.setattr(chat, "MATCHES_DIR", tmp_path)
    mdir = chat._log_match_event("Alex", "draft (dry-run)", "test draft", filename="dry_runs.md")
    assert (mdir / "dry_runs.md").is_file()
    assert not (mdir / "chat.md").exists()


def test_match_persona_merge_and_markdown(tmp_path):
    chat._save_match_persona(
        tmp_path,
        "Alex",
        {
            "basics": "25, NYC",
            "language": "English",
            "engagement_level": "high",
            "likes": ["coffee", "thrillers"],
            "dislikes": ["ghosting"],
            "pros": ["witty"],
            "cons": ["busy"],
            "topics_covered": ["coffee"],
            "next_hook": "weekend drinks",
            "notes": "great banter",
        },
    )
    chat._save_match_persona(
        tmp_path,
        "Alex",
        {
            "basics": "25, NYC",
            "language": "Hinglish",
            "engagement_level": "high",
            "likes": ["coffee", "dogs"],
            "dislikes": [],
            "pros": [],
            "cons": [],
            "topics_covered": ["dogs"],
            "next_hook": "park walk",
            "notes": "warming up",
        },
    )
    import json
    saved = json.loads((tmp_path / "persona.json").read_text(encoding="utf-8"))
    assert saved["likes"] == ["coffee", "thrillers", "dogs"]
    assert saved["topics_covered"] == ["coffee", "dogs"]
    md = (tmp_path / "persona.md").read_text(encoding="utf-8")
    assert "# Alex — Match Persona" in md
    assert "Language:** Hinglish" in md
    assert "- coffee" in md and "- dogs" in md
    assert "park walk" in md


def test_frame_thumb_and_profile_artifacts(tmp_path, monkeypatch):
    buf1 = io.BytesIO()
    Image.new("RGB", (1080, 2424), color=(240, 240, 240)).save(buf1, format="PNG")
    buf2 = io.BytesIO()
    Image.new("RGB", (1080, 2424), color=(20, 20, 20)).save(buf2, format="PNG")
    t1 = runner._frame_thumb(buf1.getvalue())
    t2 = runner._frame_thumb(buf2.getvalue())
    assert float(np.mean((t1 - t1) ** 2)) == 0.0
    assert float(np.mean((t1 - t2) ** 2)) > 1000.0

    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    monkeypatch.setattr(config, "DEBUG_DIR", tmp_path / "debug")
    d = SimpleNamespace(
        name="Alex",
        decision="like",
        confidence="high",
        reasoning="good vibe",
        message="bold take tbh",
        message_archetype="observation_question",
        prompt_referenced="photo 1",
        skip_reason="none",
    )
    runner._write_profile_artifacts([buf1.getvalue()], d, 1)
    assert (tmp_path / "people" / "01_alex" / "profile" / "frame_00.png").is_file()
    assert (tmp_path / "people" / "01_alex" / "profile.md").is_file()
    assert (tmp_path / "debug" / "liked" / "01_alex" / "decision.txt").is_file()


def test_vision_hearts_if_template_present():
    sample = config.BASE_DIR / "people" / "01_nitya" / "profile" / "frame_06.png"
    if sample.is_file() and (config.BASE_DIR / "heart_template.png").is_file():
        hearts = vision.find_all_hearts(sample.read_bytes())
        assert len(hearts) == 2
        assert hearts[0][1] < 800 and hearts[1][1] > 1600


def test_cli_entrypoints():
    for cmd in (
        [sys.executable, "main.py", "--help"],
        [sys.executable, "main.py", "--list-personas"],
        [sys.executable, "chat.py", "--help"],
        [sys.executable, "chat.py", "--list-personas"],
    ):
        res = subprocess.run(cmd, cwd=config.BASE_DIR, capture_output=True, text=True, check=False)
        assert res.returncode == 0, f"{cmd} failed: {res.stderr}"


def test_voice_modules_and_resolvers(monkeypatch):
    for mod_name in ("reddit_banter", "example_casual", "example_polished"):
        mod = importlib.import_module(f"voice.{mod_name}")
        assert isinstance(mod.MESSAGE_VOICE, str) and mod.MESSAGE_VOICE.strip()
        assert isinstance(mod.CHAT_VOICE, str) and mod.CHAT_VOICE.strip()
        assert judge_common.resolve_voice(mod_name) == mod.MESSAGE_VOICE
        assert judge_common.resolve_chat_voice(mod_name) == mod.CHAT_VOICE

    # Unknown voice falls back to reddit_banter in resolve_chat_voice
    reddit = importlib.import_module("voice.reddit_banter")
    assert judge_common.resolve_chat_voice("__nonexistent_voice__") == reddit.CHAT_VOICE

    # HINGE_VOICE overrides Discover prompt voice
    casual = importlib.import_module("voice.example_casual")
    monkeypatch.setenv("HINGE_VOICE", "example_casual")
    assert casual.MESSAGE_VOICE.strip() in judge_common.build_system_prompt()


def test_cross_platform_screenshot_dispatch(monkeypatch):
    import platform

    monkeypatch.setattr(adb, "_macos_emulator_screenshot", lambda: b"mac")
    monkeypatch.setattr(adb, "_windows_emulator_screenshot", lambda: b"win")
    monkeypatch.setattr(adb, "_linux_emulator_screenshot", lambda: b"lin")

    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    assert adb._desktop_emulator_screenshot() == b"mac"
    monkeypatch.setattr(platform, "system", lambda: "Windows")
    assert adb._desktop_emulator_screenshot() == b"win"
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    assert adb._desktop_emulator_screenshot() == b"lin"
    monkeypatch.setattr(platform, "system", lambda: "FreeBSD")
    assert adb._desktop_emulator_screenshot() is None

    small = Image.new("RGB", (540, 1212), color=(10, 20, 30))
    fitted = Image.open(io.BytesIO(adb._fit_screen(small)))
    assert fitted.size == (config.SCREEN_WIDTH, config.SCREEN_HEIGHT)


def test_runner_xml_checks(monkeypatch):
    import xml.etree.ElementTree as ET

    active_xml = ET.fromstring(
        '<hierarchy><node content-desc="Skip Alex" />'
        '<node text="Active today" bounds="[40,420][260,460]" /></hierarchy>'
    )
    monkeypatch.setattr(runner, "_dump_ui_xml", lambda _p="": active_xml)
    assert runner._is_active_profile() == (True, "Active today")

    inactive_xml = ET.fromstring(
        '<hierarchy><node content-desc="Skip Alex" />'
        '<node text="Active now" bounds="[40,120][260,160]" /></hierarchy>'
    )
    monkeypatch.setattr(runner, "_dump_ui_xml", lambda _p="": inactive_xml)
    assert runner._is_active_profile() == (False, "inactive")

    paywall_xml = ET.fromstring('<hierarchy><node text="Out of free likes" /></hierarchy>')
    monkeypatch.setattr(runner, "_dump_ui_xml", lambda _p="": paywall_xml)
    assert runner._is_paywall_screen() is True

    normal_xml = ET.fromstring('<hierarchy><node content-desc="Matches" /></hierarchy>')
    monkeypatch.setattr(runner, "_dump_ui_xml", lambda _p="": normal_xml)
    assert runner._is_paywall_screen() is False
    assert runner._matches_has_notification() is False

    badge_xml = ET.fromstring('<hierarchy><node content-desc="Matches, 2 new notifications" /></hierarchy>')
    monkeypatch.setattr(runner, "_dump_ui_xml", lambda _p="": badge_xml)
    assert runner._matches_has_notification() is True
