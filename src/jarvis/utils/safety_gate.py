"""Safety gates for destructive and privileged (admin / firewall / elevation) actions.

Design:
- HARD_BLOCK: never execute, even with confirm=true
- PRIVILEGED: admin, firewall, elevation, identity — requires explicit confirm=true
- DESTRUCTIVE: delete / kill / shutdown — requires confirm when config says so

The LLM must re-prompt the user after receiving confirmation_required, then
call the tool again with confirm=true only after verbal (or UI) approval.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple


# Patterns that must never run through shell, even if the user confirms.
# These are machine-destroying / irreversible without recovery knowledge.
_HARD_BLOCK_SHELL: Tuple[str, ...] = (
    r"rm\s+-rf\s+[/\\]",
    r"rm\s+-rf\s+~",
    r"format\s+[a-z]:",
    r"format\s+",
    r"mkfs(\.| )",
    r"del\s+/[fsq]+\s+[a-z]:\\",
    r"remove-item\s+.*-recurse.*[c-z]:\\",
    r"rd\s+/s\s+/q\s+[a-z]:\\",
    r"diskpart",
    r"bcdedit",
    r"bootrec",
    r"cipher\s+/w",
    r":\(\)\s*\{\s*:\|:\s*&\s*\}\s*;",  # fork bomb
    r"dd\s+if=",
    r">\s*/dev/sd",
)

# Admin, firewall, privilege, identity — need explicit confirm=true.
_PRIVILEGED_SHELL: Tuple[str, ...] = (
    r"\bnetsh\b",
    r"\bfirewall\b",
    r"advfirewall",
    r"wf\.msc",
    r"\brunas\b",
    r"-verb\s+runas",
    r"start-process\b.*-verb",
    r"start-process\b.*runas",
    r"elevate",
    r"\bsudo\b",
    r"\bgpedit\b",
    r"\bsecpol\b",
    r"\breg\s+(add|delete|import|load|save|unload|copy)\b",
    r"set-itemproperty\s+.*hklm",
    r"new-itemproperty\s+.*hklm",
    r"remove-itemproperty\s+.*hklm",
    r"\bsc\s+(config|create|delete|stop|start)\b",
    r"\bnet\s+user\b",
    r"\bnet\s+localgroup\b",
    r"\bnet\s+accounts\b",
    r"\btakeown\b",
    r"\bicacls\b",
    r"\bcacls\b",
    r"\bschtasks\b",
    r"\btaskkill\s+/f\b",
    r"\bwmic\b",
    r"\bpowershell\b.*-encodedcommand",
    r"\bcmd\b.*/c\s+.*reg\s+",
    r"disable-windowsoptionalfeature",
    r"enable-windowsoptionalfeature",
    r"set-mppreference",
    r"add-mppreference",
    r"remove-mppreference",
    r"set-netfirewall",
    r"new-netfirewall",
    r"remove-netfirewall",
    r"disable-netadapter",
    r"enable-netadapter",
    r"set-executionpolicy",
    r"install-package\b",
    r"uninstall-package\b",
    r"winget\s+(install|uninstall|upgrade)",
    r"choco\s+(install|uninstall|upgrade)",
    r"pip\s+install\b.*--system",
    r"\bnfsadmin\b",
    r"\bsecedit\b",
    r"\bcipher\b",
    r"\bmountvol\b",
    r"\bfsutil\b",
    r"\bmanage-bde\b",
    r"\bbitlocker\b",
    r"\bshutdown\b.*/[srf]",  # shutdown/restart via shell — use systemPower instead
    r"restart-computer",
    r"stop-computer",
    r"checkpoint-computer",
    r"restore-computer",
    r"disable-computerrestore",
    r"enable-computerrestore",
    r"clear-eventlog",
    r"remove-eventlog",
    r"set-service\b",
    r"new-service\b",
    r"remove-service\b",
    # UAC / elevation helpers
    r"gsudo",
    r"sudo\.exe",
    r"psexec",
)


def _matches_any(text: str, patterns: Tuple[str, ...]) -> Optional[str]:
    lowered = text.lower()
    for pat in patterns:
        if re.search(pat, lowered, flags=re.IGNORECASE):
            return pat
    return None


def hard_block_shell(command: str) -> Optional[str]:
    """Return matched pattern if command is permanently forbidden."""
    return _matches_any(command, _HARD_BLOCK_SHELL)


def privileged_shell_match(command: str) -> Optional[str]:
    """Return matched pattern if command needs privileged approval."""
    return _matches_any(command, _PRIVILEGED_SHELL)


def confirm_enabled(cfg: Any, kind: str = "destructive") -> bool:
    """kind: destructive | privileged"""
    if kind == "privileged":
        # Prefer dedicated flag; fall back to destructive flag (both default True).
        if hasattr(cfg, "require_privileged_confirm"):
            return bool(getattr(cfg, "require_privileged_confirm"))
        return bool(getattr(cfg, "require_destructive_confirm", True))
    return bool(getattr(cfg, "require_destructive_confirm", True))


def needs_confirm(cfg: Any, *, confirmed: bool, kind: str = "destructive") -> bool:
    """True when the tool must refuse until confirm=true."""
    if not confirm_enabled(cfg, kind):
        return False
    return not bool(confirmed)


def confirmation_payload(
    *,
    action: str,
    reason: str,
    risk: str = "privileged",
    hints: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Structured refusal so the reply engine can re-ask the user."""
    payload: Dict[str, Any] = {
        "success": False,
        "error": "confirmation_required",
        "risk": risk,  # destructive | privileged | administrator
        "action": action,
        "message": (
            f"User approval required before '{action}'. "
            f"Reason: {reason}. "
            "Explain the risk clearly to the user. Only after they explicitly approve, "
            "call this tool again with confirm=true. Never invent approval."
        ),
    }
    if hints:
        payload["hints"] = hints
    return payload


def confirmation_text(
    *,
    action: str,
    reason: str,
    risk: str = "privileged",
    hints: Optional[Dict[str, Any]] = None,
) -> str:
    return json.dumps(
        confirmation_payload(action=action, reason=reason, risk=risk, hints=hints),
        indent=2,
    )


def privileged_denial(command: str, pattern: str) -> str:
    return confirmation_text(
        action="shellRun",
        reason=(
            f"Command matches privileged/admin pattern ({pattern!r}). "
            "This can change firewall rules, services, registry, users, or require elevation."
        ),
        risk="administrator",
        hints={"command": command, "matched_pattern": pattern},
    )


def hard_block_denial(command: str, pattern: str) -> str:
    return json.dumps(
        {
            "success": False,
            "error": "hard_blocked",
            "risk": "catastrophic",
            "action": "shellRun",
            "message": (
                f"This command is permanently blocked (matched {pattern!r}) and "
                "cannot be run even with confirm=true. It can destroy the system disk or boot config."
            ),
            "hints": {"command": command, "matched_pattern": pattern},
        },
        indent=2,
    )


# Allowlisted Windows Settings pages (open UI only — never mutates system).
SETTINGS_PAGES: Dict[str, str] = {
    "home": "ms-settings:",
    "system": "ms-settings:system",
    "display": "ms-settings:display",
    "sound": "ms-settings:sound",
    "audio": "ms-settings:sound",
    "notifications": "ms-settings:notifications",
    "focus": "ms-settings:quiethours",
    "power": "ms-settings:powersleep",
    "storage": "ms-settings:storagesense",
    "about": "ms-settings:about",
    "bluetooth": "ms-settings:bluetooth",
    "devices": "ms-settings:bluetooth",
    "printers": "ms-settings:printers",
    "network": "ms-settings:network",
    "wifi": "ms-settings:network-wifi",
    "ethernet": "ms-settings:network-ethernet",
    "vpn": "ms-settings:network-vpn",
    "airplane": "ms-settings:network-airplanemode",
    "proxy": "ms-settings:network-proxy",
    "personalization": "ms-settings:personalization",
    "background": "ms-settings:personalization-background",
    "colors": "ms-settings:colors",
    "lock_screen": "ms-settings:lockscreen",
    "themes": "ms-settings:themes",
    "taskbar": "ms-settings:taskbar",
    "apps": "ms-settings:appsfeatures",
    "default_apps": "ms-settings:defaultapps",
    "startup": "ms-settings:startupapps",
    "accounts": "ms-settings:yourinfo",
    "sign_in": "ms-settings:signinoptions",
    "time": "ms-settings:dateandtime",
    "language": "ms-settings:regionlanguage",
    "speech": "ms-settings:speech",
    "privacy": "ms-settings:privacy",
    "microphone": "ms-settings:privacy-microphone",
    "camera": "ms-settings:privacy-webcam",
    "location": "ms-settings:privacy-location",
    "update": "ms-settings:windowsupdate",
    "windows_update": "ms-settings:windowsupdate",
    "windows_security": "windowsdefender:",
    "firewall": "ms-settings:windowsdefender",
    "defender": "windowsdefender:",
    "recovery": "ms-settings:recovery",
    "activation": "ms-settings:activation",
    "for_developers": "ms-settings:developers",
    "clipboard": "ms-settings:clipboard",
    "search": "ms-settings:search",
    "gaming": "ms-settings:gaming-gamebar",
}


def resolve_settings_page(panel: str) -> Optional[str]:
    key = (panel or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not key:
        return None
    if key in SETTINGS_PAGES:
        return SETTINGS_PAGES[key]
    # allow direct ms-settings: passthrough for known prefix only
    if key.startswith("ms-settings:") or key.startswith("windowsdefender:"):
        return key
    # fuzzy substring
    for name, uri in SETTINGS_PAGES.items():
        if key in name or name in key:
            return uri
    return None


def list_settings_panels() -> List[str]:
    return sorted(SETTINGS_PAGES.keys())
