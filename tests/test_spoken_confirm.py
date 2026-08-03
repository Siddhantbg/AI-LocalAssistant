"""Tests for spoken double-confirm (yes/no) high-risk gates."""

from __future__ import annotations

import json

from jarvis.utils.spoken_confirm import (
    classify_confirm_utterance,
    clear_pending,
    get_pending,
    handle_spoken_reply,
    mark_approved,
    require_spoken_confirm,
    fingerprint,
)
from jarvis.tools.types import ToolExecutionResult


class Cfg:
    def __init__(self, spoken=True, destructive=True, privileged=True):
        self.spoken_confirm_enabled = spoken
        self.spoken_confirm_ttl_sec = 120.0
        self.require_destructive_confirm = destructive
        self.require_privileged_confirm = privileged


def setup_function():
    clear_pending()


def teardown_function():
    clear_pending()


def test_classify_affirm_deny():
    assert classify_confirm_utterance("yes") == "affirm"
    assert classify_confirm_utterance("yeah go ahead") == "affirm"
    assert classify_confirm_utterance("no") == "deny"
    assert classify_confirm_utterance("cancel that") == "deny"
    assert classify_confirm_utterance("open chrome please") is None


def test_require_spoken_creates_pending():
    cfg = Cfg()
    refuse = require_spoken_confirm(
        cfg,
        tool_name="systemPower",
        tool_args={"action": "shutdown"},
        action="shut down the computer",
        reason="Unsaved work may be lost.",
        risk="destructive",
        kind="destructive",
        confirm=False,
    )
    assert refuse is not None
    assert refuse["error"] == "confirmation_required"
    assert "spoken_prompt" in refuse
    assert "Say yes" in refuse["spoken_prompt"] or "yes" in refuse["spoken_prompt"].lower()
    p = get_pending()
    assert p is not None
    assert p.tool_name == "systemPower"


def test_confirm_true_without_speech_is_rejected():
    cfg = Cfg()
    # First register
    require_spoken_confirm(
        cfg,
        tool_name="systemPower",
        tool_args={"action": "shutdown"},
        action="shut down",
        reason="power off",
        risk="destructive",
        kind="destructive",
        confirm=False,
    )
    # LLM invents confirm=true without user saying yes
    refuse = require_spoken_confirm(
        cfg,
        tool_name="systemPower",
        tool_args={"action": "shutdown", "confirm": True},
        action="shut down",
        reason="power off",
        risk="destructive",
        kind="destructive",
        confirm=True,
    )
    assert refuse is not None  # still refused


def test_spoken_yes_then_confirm_passes():
    cfg = Cfg()
    args = {"action": "shutdown"}
    require_spoken_confirm(
        cfg,
        tool_name="systemPower",
        tool_args=args,
        action="shut down",
        reason="power off",
        risk="destructive",
        kind="destructive",
        confirm=False,
    )
    p = get_pending()
    assert p is not None
    mark_approved(p.pending_id)
    ok = require_spoken_confirm(
        cfg,
        tool_name="systemPower",
        tool_args={**args, "confirm": True, "confirm_token": p.pending_id},
        action="shut down",
        reason="power off",
        risk="destructive",
        kind="destructive",
        confirm=True,
    )
    assert ok is None  # proceed
    assert get_pending() is None  # consumed


def test_handle_spoken_reply_deny():
    cfg = Cfg()
    require_spoken_confirm(
        cfg,
        tool_name="systemPower",
        tool_args={"action": "restart"},
        action="restart",
        reason="reboot",
        risk="destructive",
        kind="destructive",
        confirm=False,
    )
    calls = []

    def exec_tool(name, args):
        calls.append((name, args))
        return ToolExecutionResult(success=True, reply_text="ok")

    reply = handle_spoken_reply("no cancel", cfg=cfg, execute_tool=exec_tool)
    assert reply is not None
    assert "cancel" in reply.lower()
    assert calls == []
    assert get_pending() is None


def test_handle_spoken_reply_yes_executes():
    cfg = Cfg()
    require_spoken_confirm(
        cfg,
        tool_name="shellRun",
        tool_args={"command": "netsh advfirewall show allprofiles"},
        action="run privileged",
        reason="firewall",
        risk="administrator",
        kind="privileged",
        confirm=False,
        system_prompt_hint=True,
    )
    calls = []

    def exec_tool(name, args):
        calls.append((name, args))
        return ToolExecutionResult(success=True, reply_text='{"ok": true}')

    reply = handle_spoken_reply("yes", cfg=cfg, execute_tool=exec_tool)
    assert reply is not None
    assert "Confirm" in reply or "completed" in reply.lower()
    assert len(calls) == 1
    assert calls[0][0] == "shellRun"
    assert calls[0][1].get("confirm") is True
    # UAC / system prompt note when system_prompt_hint was set
    assert "security" in reply.lower() or "account control" in reply.lower() or "screen" in reply.lower()


def test_fingerprint_stable():
    a = fingerprint("systemPower", {"action": "shutdown", "confirm": True})
    b = fingerprint("systemPower", {"action": "shutdown"})
    assert a == b


def test_spoken_disabled_falls_back_to_confirm_flag():
    cfg = Cfg(spoken=False)
    refuse = require_spoken_confirm(
        cfg,
        tool_name="systemPower",
        tool_args={"action": "shutdown"},
        action="shutdown",
        reason="off",
        risk="destructive",
        kind="destructive",
        confirm=False,
    )
    assert refuse is not None
    ok = require_spoken_confirm(
        cfg,
        tool_name="systemPower",
        tool_args={"action": "shutdown", "confirm": True},
        action="shutdown",
        reason="off",
        risk="destructive",
        kind="destructive",
        confirm=True,
    )
    assert ok is None
