"""Allowlisted shell command runner for coding workflows."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Set

from ..base import Tool, ToolContext
from ..types import ToolExecutionResult
from ...utils.file_roots import resolve_configured_roots, is_under_roots, expand_user_path
from ...utils.safety_gate import hard_block_denial, hard_block_shell, privileged_shell_match
from ...utils.spoken_confirm import require_spoken_confirm
from ...utils import windows_desktop as win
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
            "Catastrophic patterns are permanently blocked. "
            "Admin/firewall/elevation/registry/user commands require SPOKEN user approval "
            "(say yes/no). Prefer dedicated tools (systemPower, systemSettings, windowControl) "
            "over privileged shell. Never set confirm=true without the user saying yes."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Command line to run"},
                "cwd": {"type": "string", "description": "Working directory (must be under allowed roots)"},
                "timeout_sec": {"type": "number", "description": "Timeout in seconds (default 60, max 300)"},
                "confirm": {
                    "type": "boolean",
                    "description": "Only after spoken user approval for privileged commands",
                },
                "confirm_token": {
                    "type": "string",
                    "description": "Token from pending spoken confirmation",
                },
            },
            "required": ["command"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        if not args or not args.get("command"):
            return ToolExecutionResult(success=False, reply_text="shellRun requires 'command'")
        command = str(args["command"]).strip()
        if not command:
            return ToolExecutionResult(success=False, reply_text="Empty command")

        confirm = bool(args.get("confirm"))

        hard = hard_block_shell(command)
        if hard:
            return ToolExecutionResult(success=False, reply_text=hard_block_denial(command, hard))

        priv = privileged_shell_match(command)
        elev_hint = bool(
            priv and any(
                x in command.lower()
                for x in ("runas", "-verb", "elevate", "advfirewall", "firewall", "netsh")
            )
        )
        if priv:
            refuse = require_spoken_confirm(
                context.cfg,
                tool_name=self.name,
                tool_args=args,
                action="run a privileged system command",
                reason=(
                    f"Command matches privileged/admin pattern ({priv!r}). "
                    "This can change firewall rules, services, registry, users, or require elevation."
                ),
                risk="administrator",
                kind="privileged",
                confirm=confirm,
                system_prompt_hint=elev_hint or True,
            )
            if refuse:
                return ToolExecutionResult(success=False, reply_text=json.dumps(refuse, indent=2))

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

        if priv and confirm:
            context.user_print(f"⚠️ Running privileged command (spoken approval): {command}")
        else:
            context.user_print(f"💻 Running: {command}")
        debug_log(f"shellRun: {command!r} cwd={cwd} confirm={confirm} privileged={bool(priv)}", "tools")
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

            if priv or elev_hint:
                try:
                    text += "\n\n" + win.spoken_system_prompt_notice()
                except Exception:
                    text += (
                        "\n\nIf Windows shows a UAC or security prompt, "
                        "approve or deny it on screen yourself."
                    )
            return ToolExecutionResult(success=completed.returncode == 0, reply_text=text)
        except subprocess.TimeoutExpired:
            return ToolExecutionResult(success=False, reply_text=f"Command timed out after {timeout}s: {command}")
        except Exception as e:
            return ToolExecutionResult(success=False, reply_text=f"shellRun error: {e}")
