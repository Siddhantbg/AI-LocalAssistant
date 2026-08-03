"""Desktop input tools: media keys + type/paste into focused window."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from ..base import Tool, ToolContext
from ..types import ToolExecutionResult
from ...utils import windows_desktop as win
from ...utils.spoken_confirm import require_spoken_confirm
from ...debug import debug_log


def _fmt(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)


class MediaControlTool(Tool):
    @property
    def name(self) -> str:
        return "mediaControl"

    @property
    def description(self) -> str:
        return (
            "Control system media on Windows: volume up/down/mute, play/pause, "
            "next/previous track, stop, or lock the workstation. Use for "
            "'turn volume up', 'mute', 'pause the music', 'next song', 'lock my PC'."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": (
                        "volume_up | volume_down | mute | play_pause | next | previous | stop | lock"
                    ),
                },
                "steps": {
                    "type": "integer",
                    "description": "How many volume_up/volume_down presses (1–15, default 3 for volume)",
                },
            },
            "required": ["action"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        if not args or not isinstance(args, dict):
            return ToolExecutionResult(success=False, reply_text="mediaControl requires action")
        action = str(args.get("action") or "").strip().lower().replace("-", "_").replace(" ", "_")
        if not action:
            return ToolExecutionResult(success=False, reply_text="mediaControl requires action")

        debug_log(f"mediaControl action={action} args={args}", "tools")

        if action in ("lock", "lock_pc", "lock_workstation", "lock_screen"):
            context.user_print("🔒 Locking workstation…")
            result = win.lock_workstation()
            return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))

        # Default volume steps: a single media key is tiny; 3 feels natural
        steps_raw = args.get("steps")
        if steps_raw is None and action in (
            "volume_up", "louder", "volume_down", "quieter", "vol_up", "vol_down",
        ):
            steps = 3
        else:
            try:
                steps = int(steps_raw) if steps_raw is not None else 1
            except (TypeError, ValueError):
                steps = 1

        label = {
            "volume_up": "🔊 Volume up",
            "louder": "🔊 Volume up",
            "volume_down": "🔉 Volume down",
            "quieter": "🔉 Volume down",
            "mute": "🔇 Mute toggle",
            "mute_toggle": "🔇 Mute toggle",
            "volume_mute": "🔇 Mute toggle",
            "play_pause": "⏯ Play/pause",
            "play": "⏯ Play/pause",
            "pause": "⏯ Play/pause",
            "next": "⏭ Next track",
            "next_track": "⏭ Next track",
            "previous": "⏮ Previous track",
            "prev": "⏮ Previous track",
            "previous_track": "⏮ Previous track",
            "stop": "⏹ Stop",
        }.get(action, f"🎛 Media: {action}")
        context.user_print(f"{label}…")
        result = win.media_control(action, steps=steps)
        return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))


class TypeTextTool(Tool):
    @property
    def name(self) -> str:
        return "typeText"

    @property
    def description(self) -> str:
        return (
            "Type or paste text into the currently focused window/field. "
            "Use after opening or focusing an app when the user wants text entered "
            "(e.g. type a search query in Chrome, fill a note, draft a message). "
            "Default method is paste (clipboard + Ctrl+V). "
            "Refuses password/login windows unless confirm=true."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "The exact text to inject into the focused field",
                },
                "method": {
                    "type": "string",
                    "description": "paste (default, best) | type (keystrokes) | auto",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Required true when focused UI looks like a password/login field",
                },
            },
            "required": ["text"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        if not args or not isinstance(args, dict):
            return ToolExecutionResult(success=False, reply_text="typeText requires text")
        text = args.get("text")
        if text is None or str(text) == "":
            return ToolExecutionResult(success=False, reply_text="typeText requires non-empty text")

        method = str(args.get("method") or "paste").strip().lower()
        confirm = bool(args.get("confirm"))
        preview = str(text)
        if len(preview) > 60:
            preview = preview[:57] + "..."
        context.user_print(f"⌨️ Typing into focused window: {preview!r}…")
        debug_log(
            f"typeText method={method} confirm={confirm} chars={len(str(text))}",
            "tools",
        )
        # Pre-check password-looking windows with spoken confirmation
        try:
            title = win.get_foreground_window_title() if getattr(win, "IS_WINDOWS", False) else ""
        except Exception:
            title = ""
        if title and win._looks_like_password_field(title):
            refuse = require_spoken_confirm(
                context.cfg,
                tool_name=self.name,
                tool_args=args,
                action="type into a password or login field",
                reason=f"Focused window looks like a login/password UI ({title!r}).",
                risk="privileged",
                kind="privileged",
                confirm=confirm,
            )
            if refuse:
                return ToolExecutionResult(success=False, reply_text=_fmt(refuse))
            # After spoken approval, pass confirm=True into inject
            confirm = True

        result = win.inject_text(str(text), method=method, confirm=confirm)
        return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))
