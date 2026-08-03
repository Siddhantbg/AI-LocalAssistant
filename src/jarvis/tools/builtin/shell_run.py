"""Allowlisted shell command runner for coding workflows."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ..base import Tool, ToolContext
from ..types import ToolExecutionResult
from ...utils.file_roots import resolve_configured_roots, is_under_roots, expand_user_path
from ...debug import debug_log

# First token allowlist (basename). Conservative default.
DEFAULT_ALLOWED_COMMANDS: Set[str] = {
    "git", "python", "python3", "py", "pip", "pip3", "npm", "npx", "node",
    "pnpm", "yarn", "cargo", "go", "dotnet", "pytest", "pwsh", "powershell",
    "cmd", "dir", "ls", "echo", "type", "where", "which", "ollama",
}


class ShellRunTool(Tool):
    @property
    def name(self) -> str:
        return "shellRun"

    @property
    def description(self) -> str:
        return (
            "Run an allowlisted shell command in a configured project directory "
            "(git status, pytest, npm test, start dev server with timeout). "
            "Destructive shell patterns are blocked. Long-running commands should use short timeouts."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Command line to run"},
                "cwd": {"type": "string", "description": "Working directory (must be under allowed roots)"},
                "timeout_sec": {"type": "number", "description": "Timeout in seconds (default 60, max 300)"},
            },
            "required": ["command"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        if not args or not args.get("command"):
            return ToolExecutionResult(success=False, reply_text="shellRun requires 'command'")
        command = str(args["command"]).strip()
        if not command:
            return ToolExecutionResult(success=False, reply_text="Empty command")

        # Block clearly dangerous patterns
        lowered = command.lower()
        blocked = [
            "rm -rf /", "format ", "mkfs", "del /f /s", ":(){",
            "shutdown", "reg delete", "remove-item -recurse -force c:\\",
        ]
        for b in blocked:
            if b in lowered:
                return ToolExecutionResult(success=False, reply_text=f"Blocked dangerous command pattern: {b}")

        # Parse first token
        try:
            if os.name == "nt":
                parts = command.split()
            else:
                parts = shlex.split(command)
        except ValueError as e:
            return ToolExecutionResult(success=False, reply_text=f"Could not parse command: {e}")

        if not parts:
            return ToolExecutionResult(success=False, reply_text="Empty command")

        first = Path(parts[0]).name.lower()
        if first.endswith(".exe"):
            first = first[:-4]
        allowed = set(DEFAULT_ALLOWED_COMMANDS)
        extra = getattr(context.cfg, "shell_allowed_commands", None) or []
        for c in extra:
            allowed.add(str(c).lower())
        if first not in allowed:
            return ToolExecutionResult(
                success=False,
                reply_text=f"Command '{first}' is not allowlisted. Allowed: {sorted(allowed)}",
            )

        roots = resolve_configured_roots(
            getattr(context.cfg, "shell_allowed_roots", None)
            or getattr(context.cfg, "file_search_roots", None)
        )
        cwd_arg = args.get("cwd")
        if cwd_arg:
            cwd = expand_user_path(str(cwd_arg)).resolve()
        else:
            # default: first configured root or home
            cwd = roots[0] if roots else Path.home()
        if not is_under_roots(cwd, roots):
            return ToolExecutionResult(
                success=False,
                reply_text=f"cwd not allowed: {cwd}. Must be under {roots}",
            )
        if not cwd.exists():
            return ToolExecutionResult(success=False, reply_text=f"cwd does not exist: {cwd}")

        timeout = float(args.get("timeout_sec") or 60)
        timeout = max(1.0, min(timeout, 300.0))

        context.user_print(f"💻 Running: {command}")
        debug_log(f"shellRun: {command!r} cwd={cwd}", "tools")
        try:
            completed = subprocess.run(
                command,
                shell=True,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=timeout,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
            )
            out = (completed.stdout or "")[-8000:]
            err = (completed.stderr or "")[-4000:]
            text = f"exit_code={completed.returncode}\ncwd={cwd}\n--- stdout ---\n{out}"
            if err.strip():
                text += f"\n--- stderr ---\n{err}"
            return ToolExecutionResult(success=completed.returncode == 0, reply_text=text)
        except subprocess.TimeoutExpired:
            return ToolExecutionResult(success=False, reply_text=f"Command timed out after {timeout}s: {command}")
        except Exception as e:
            return ToolExecutionResult(success=False, reply_text=f"shellRun error: {e}")
