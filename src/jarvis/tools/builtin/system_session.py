"""System power and Windows Settings tools (with spoken approval gates)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any, Dict, Optional

from ..base import Tool, ToolContext
from ..types import ToolExecutionResult
from ...utils import windows_desktop as win
from ...utils.safety_gate import list_settings_panels, resolve_settings_page
from ...utils.spoken_confirm import require_spoken_confirm
from ...debug import debug_log


def _fmt(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)


def _power_sleep(hibernate: bool = False) -> Dict[str, Any]:
    if sys.platform != "win32":
        return {"success": False, "error": "Windows only"}
    try:
        import ctypes

        ok = bool(ctypes.windll.powrprof.SetSuspendState(1 if hibernate else 0, 1, 0))  # type: ignore[attr-defined]
        return {
            "success": ok,
            "action": "hibernate" if hibernate else "sleep",
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def _power_shutdown_or_restart(action: str) -> Dict[str, Any]:
    if sys.platform != "win32":
        return {"success": False, "error": "Windows only"}
    flag = {"shutdown": "/s", "restart": "/r", "reboot": "/r"}.get(action)
    if not flag:
        return {"success": False, "error": f"Unknown power action {action}"}
    try:
        completed = subprocess.run(
            ["shutdown", flag, "/t", "0"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        ok = completed.returncode == 0
        return {
            "success": ok,
            "action": action,
            "exit_code": completed.returncode,
            "stderr": (completed.stderr or "").strip()[:500],
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def _open_uri(uri: str) -> Dict[str, Any]:
    if sys.platform != "win32":
        return {"success": False, "error": "Windows only"}
    try:
        os.startfile(uri)  # type: ignore[attr-defined]
        return {"success": True, "opened": uri}
    except Exception as e:
        try:
            subprocess.Popen(
                ["cmd", "/c", "start", "", uri],
                shell=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"success": True, "opened": uri, "via": "start"}
        except Exception as e2:
            return {"success": False, "error": f"{e}; {e2}"}


class SystemPowerTool(Tool):
    @property
    def name(self) -> str:
        return "systemPower"

    @property
    def description(self) -> str:
        return (
            "Power and session control: lock, sleep, hibernate, shutdown, restart. "
            "shutdown, restart, and hibernate require SPOKEN user approval (say yes/no). "
            "Never invent confirm=true. Prefer lock/sleep over shutdown."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "lock | sleep | hibernate | shutdown | restart",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Only after spoken user yes for hibernate/shutdown/restart",
                },
                "confirm_token": {"type": "string"},
            },
            "required": ["action"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        if not args or not isinstance(args, dict):
            return ToolExecutionResult(success=False, reply_text="systemPower requires action")
        action = str(args.get("action") or "").strip().lower().replace("-", "_").replace(" ", "_")
        confirm = bool(args.get("confirm"))
        debug_log(f"systemPower action={action} confirm={confirm}", "tools")

        if action in ("lock", "lock_pc", "lock_workstation", "lock_screen"):
            context.user_print("🔒 Locking workstation…")
            result = win.lock_workstation()
            return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))

        if action in ("sleep", "suspend", "standby"):
            context.user_print("😴 Putting PC to sleep…")
            result = _power_sleep(False)
            return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))

        risky = {
            "hibernate": (
                "hibernate the computer",
                "Hibernate saves open work to disk and powers the PC off.",
            ),
            "shutdown": (
                "shut down the computer",
                "This will shut down the computer. Unsaved work may be lost.",
            ),
            "power_off": (
                "shut down the computer",
                "This will shut down the computer. Unsaved work may be lost.",
            ),
            "poweroff": (
                "shut down the computer",
                "This will shut down the computer. Unsaved work may be lost.",
            ),
            "turn_off": (
                "shut down the computer",
                "This will shut down the computer. Unsaved work may be lost.",
            ),
            "restart": (
                "restart the computer",
                "This will restart the computer. Unsaved work may be lost.",
            ),
            "reboot": (
                "restart the computer",
                "This will restart the computer. Unsaved work may be lost.",
            ),
        }

        if action in risky:
            spoken_action, reason = risky[action]
            refuse = require_spoken_confirm(
                context.cfg,
                tool_name=self.name,
                tool_args=args,
                action=spoken_action,
                reason=reason,
                risk="destructive",
                kind="destructive",
                confirm=confirm,
            )
            if refuse:
                return ToolExecutionResult(success=False, reply_text=json.dumps(refuse, indent=2))

            if action in ("hibernate",):
                context.user_print("💤 Hibernating…")
                result = _power_sleep(True)
            elif action in ("restart", "reboot"):
                context.user_print("🔄 Restarting…")
                result = _power_shutdown_or_restart("restart")
            else:
                context.user_print("⏻ Shutting down…")
                result = _power_shutdown_or_restart("shutdown")
            return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))

        return ToolExecutionResult(
            success=False,
            reply_text=_fmt({
                "success": False,
                "error": f"Unknown action '{action}'",
                "allowed": ["lock", "sleep", "hibernate", "shutdown", "restart"],
            }),
        )


class SystemSettingsTool(Tool):
    @property
    def name(self) -> str:
        return "systemSettings"

    @property
    def description(self) -> str:
        return (
            "Open a Windows Settings page so the user can change options themselves "
            "(sound, display, Wi‑Fi, Bluetooth, firewall UI, privacy, updates, etc.). "
            "This tool ONLY opens the Settings app — it never changes firewall rules, "
            "admin policies, or other system config by itself. "
            "If a Settings page later shows its own confirmation, the user must click it."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "panel": {
                    "type": "string",
                    "description": (
                        "Settings panel id, e.g. sound, display, wifi, bluetooth, firewall, "
                        "privacy, microphone, update, apps, power. Use list to see all."
                    ),
                },
                "action": {
                    "type": "string",
                    "description": "open (default) | list",
                },
            },
            "required": [],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        args = args or {}
        action = str(args.get("action") or "open").strip().lower()
        if action in ("list", "panels", "help"):
            return ToolExecutionResult(
                success=True,
                reply_text=_fmt({"panels": list_settings_panels()}),
            )

        panel = str(args.get("panel") or args.get("page") or args.get("name") or "").strip()
        if not panel:
            return ToolExecutionResult(
                success=False,
                reply_text=_fmt({
                    "success": False,
                    "error": "panel required (or action=list)",
                    "examples": ["sound", "wifi", "display", "firewall", "privacy"],
                }),
            )

        uri = resolve_settings_page(panel)
        if not uri:
            return ToolExecutionResult(
                success=False,
                reply_text=_fmt({
                    "success": False,
                    "error": f"Unknown settings panel '{panel}'",
                    "hint": "Use action=list for allowed panels",
                }),
            )

        context.user_print(f"⚙️ Opening Settings: {panel}…")
        debug_log(f"systemSettings open {panel} -> {uri}", "tools")
        result = _open_uri(uri)
        result["panel"] = panel
        if any(k in panel.lower() for k in ("firewall", "defender", "security", "privacy")):
            result["note"] = (
                "Opened Settings UI only. Any change still requires the user to click "
                "in Windows. Jarvis will never apply firewall/admin policy silently."
            )
            result["spoken_note"] = (
                "I opened the Windows settings page. If Windows asks you to confirm a "
                "change, please approve or deny it on the screen."
            )
        return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))
