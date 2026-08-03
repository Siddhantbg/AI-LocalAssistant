"""OS companion builtin tools: system info, desktop, windows, processes."""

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


class SystemInfoTool(Tool):
    @property
    def name(self) -> str:
        return "systemInfo"

    @property
    def description(self) -> str:
        return (
            "Get local system information: CPU, RAM, disk free space, GPU, battery, "
            "network interfaces, and connected monitors. Use for hardware or resource questions."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "section": {
                    "type": "string",
                    "description": "Optional: cpu, ram, disk, gpu, battery, network, displays, or all",
                }
            },
            "required": [],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        context.user_print("📊 Checking system information…")
        info = win.get_system_info()
        section = (args or {}).get("section") if args else None
        if section and isinstance(section, str) and section.lower() != "all":
            key = section.lower().strip()
            mapping = {
                "cpu": "cpu",
                "ram": "ram",
                "memory": "ram",
                "disk": "disks",
                "disks": "disks",
                "storage": "disks",
                "gpu": "gpu",
                "battery": "battery",
                "network": "network",
                "displays": "displays",
                "monitors": "displays",
            }
            field = mapping.get(key)
            if field and field in info:
                return ToolExecutionResult(success=True, reply_text=_fmt({field: info[field]}))
        return ToolExecutionResult(success=True, reply_text=_fmt(info))


class DesktopContextTool(Tool):
    @property
    def name(self) -> str:
        return "desktopContext"

    @property
    def description(self) -> str:
        return (
            "Describe the current desktop: foreground application and window title, "
            "open windows, clipboard text, and mouse cursor position."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        context.user_print("🖥️ Reading desktop context…")
        data = win.get_desktop_context()
        if data.get("error"):
            return ToolExecutionResult(success=False, reply_text=str(data["error"]))
        return ToolExecutionResult(success=True, reply_text=_fmt(data))


class WindowControlTool(Tool):
    @property
    def name(self) -> str:
        return "windowControl"

    @property
    def description(self) -> str:
        return (
            "Control Windows applications and windows: open/launch apps, close, focus, "
            "minimize, maximize, resize, move to another monitor, or minimize everything. "
            "Also open a URL in the browser."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": (
                        "open | close | focus | minimize | maximize | restore | move | resize | "
                        "minimize_all | open_url"
                    ),
                },
                "app": {
                    "type": "string",
                    "description": "Application name for open (e.g. 'VS Code', 'Chrome')",
                },
                "title": {
                    "type": "string",
                    "description": "Window title substring for close/focus/move/etc.",
                },
                "url": {"type": "string", "description": "URL when action is open_url or open with browser"},
                "monitor_index": {"type": "integer", "description": "0-based monitor index for move"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "width": {"type": "integer"},
                "height": {"type": "integer"},
            },
            "required": ["action"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        if not args or not isinstance(args, dict):
            return ToolExecutionResult(success=False, reply_text="windowControl requires action")
        action = str(args.get("action") or "").strip().lower()
        debug_log(f"windowControl action={action} args={args}", "tools")

        if action in ("open", "launch", "start"):
            app = str(args.get("app") or args.get("title") or "").strip()
            url = args.get("url")
            if url and not app:
                context.user_print(f"🌐 Opening {url}…")
                result = win.open_application("", url=str(url))
            else:
                context.user_print(f"🚀 Opening {app}…")
                aliases = getattr(context.cfg, "app_aliases", None) or {}
                result = win.open_application(app, aliases=aliases if isinstance(aliases, dict) else None, url=url)
            return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))

        if action in ("open_url",):
            url = str(args.get("url") or "").strip()
            if not url:
                return ToolExecutionResult(success=False, reply_text="open_url requires url")
            context.user_print(f"🌐 Opening {url}…")
            result = win.open_application("", url=url)
            return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))

        context.user_print(f"🪟 Window {action}…")
        result = win.window_action(
            action,
            title=args.get("title"),
            hwnd=args.get("hwnd"),
            monitor_index=args.get("monitor_index"),
            x=args.get("x"),
            y=args.get("y"),
            width=args.get("width"),
            height=args.get("height"),
        )
        return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))


class ProcessControlTool(Tool):
    @property
    def name(self) -> str:
        return "processControl"

    @property
    def description(self) -> str:
        return (
            "List top processes by memory or CPU, or terminate a process by name/pid. "
            "Killing requires confirm=true. Protected system processes cannot be killed."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "list (default) or kill",
                },
                "sort_by": {"type": "string", "description": "memory or cpu"},
                "limit": {"type": "integer", "description": "Max processes to list (default 15)"},
                "name": {"type": "string", "description": "Process name for kill"},
                "pid": {"type": "integer", "description": "PID for kill"},
                "confirm": {
                    "type": "boolean",
                    "description": "Must be true to kill a process",
                },
            },
            "required": [],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        args = args or {}
        action = str(args.get("action") or "list").strip().lower()
        if action == "list":
            context.user_print("📈 Listing processes…")
            limit = int(args.get("limit") or 15)
            sort_by = str(args.get("sort_by") or "memory")
            data = win.list_top_processes(limit=limit, sort_by=sort_by)
            return ToolExecutionResult(success=True, reply_text=_fmt(data))
        if action == "kill":
            confirm = bool(args.get("confirm"))
            target = args.get("name") or args.get("pid") or "process"
            refuse = require_spoken_confirm(
                context.cfg,
                tool_name=self.name,
                tool_args={**args, "action": "kill"},
                action=f"terminate process {target}",
                reason="Killing a process can lose unsaved work in that app.",
                risk="destructive",
                kind="destructive",
                confirm=confirm,
            )
            if refuse:
                return ToolExecutionResult(success=False, reply_text=_fmt(refuse))
            context.user_print("⛔ Terminating process…")
            result = win.kill_process(
                name=args.get("name"),
                pid=args.get("pid"),
                confirm=True,
            )
            return ToolExecutionResult(success=bool(result.get("success")), reply_text=_fmt(result))
        return ToolExecutionResult(success=False, reply_text=f"Unknown action: {action}")
