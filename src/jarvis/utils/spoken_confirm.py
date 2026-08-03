"""Spoken double-confirm for high-risk desktop actions.

Flow:
1. Tool attempts a privileged/destructive action without prior spoken approval
   → register a PendingConfirm and refuse with ``confirmation_required`` + spoken_prompt.
2. Reply engine speaks the prompt and waits for the next utterance.
3. User says yes/no:
   - yes → mark approved and re-run the exact stored tool call with confirm=true
   - no  → cancel and speak acknowledgment
4. ``confirm=true`` from the model alone is NOT enough; the pending entry must be
   spoken-approved (or confirm gates disabled in config).

System / UAC dialogs cannot be auto-approved. After elevation-style work we
surface a spoken note that the user must click Approve/Deny on screen.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, Tuple


_AFFIRM_RE = re.compile(
    r"\b("
    r"yes|yeah|yep|yup|yea|confirm|confirmed|proceed|approve|approved|"
    r"go\s*ahead|do\s*it|do\s*that|sure|ok|okay|alright|all\s*right|"
    r"please\s*do|affirmative|correct|that's\s*fine|that\s*is\s*fine|"
    r"i\s*confirm|you\s*may|go\s*for\s*it|lock\s*it|shut\s*it\s*down|"
    r"restart\s*it|kill\s*it"
    r")\b",
    re.I,
)
_DENY_RE = re.compile(
    r"\b("
    r"no|nope|nah|cancel|cancelled|canceled|stop|abort|refuse|denied|deny|"
    r"never\s*mind|nevermind|don'?t|do\s*not|negative|forget\s*it|hold\s*on|"
    r"wait|not\s*now|no\s*way|reject"
    r")\b",
    re.I,
)


@dataclass
class PendingConfirm:
    pending_id: str
    tool_name: str
    tool_args: Dict[str, Any]
    args_fingerprint: str
    risk: str
    action: str
    reason: str
    summary: str
    spoken_prompt: str
    created_at: float
    ttl_sec: float = 120.0
    approved: bool = False
    system_prompt_hint: bool = False  # True when OS may show UAC after execution
    meta: Dict[str, Any] = field(default_factory=dict)

    def expired(self, now: Optional[float] = None) -> bool:
        t = now if now is not None else time.time()
        return (t - self.created_at) > self.ttl_sec


_lock = threading.RLock()
_active: Optional[PendingConfirm] = None


def _strip_confirm_fields(args: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    cleaned: Dict[str, Any] = {}
    for k, v in (args or {}).items():
        if k in ("confirm", "confirm_token", "pending_id", "spoken_approved"):
            continue
        cleaned[k] = v
    return cleaned


def fingerprint(tool_name: str, args: Optional[Dict[str, Any]]) -> str:
    payload = {
        "tool": tool_name,
        "args": _strip_confirm_fields(args),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def clear_pending(pending_id: Optional[str] = None) -> None:
    global _active
    with _lock:
        if pending_id is None or (_active and _active.pending_id == pending_id):
            _active = None


def get_pending() -> Optional[PendingConfirm]:
    global _active
    with _lock:
        if _active is None:
            return None
        if _active.expired():
            _active = None
            return None
        return _active


def spoken_confirm_enabled(cfg: Any) -> bool:
    return bool(getattr(cfg, "spoken_confirm_enabled", True))


def build_spoken_prompt(*, action: str, reason: str, risk: str) -> str:
    risk_line = {
        "destructive": "This can close apps or change your files permanently.",
        "privileged": "This can change protected system settings.",
        "administrator": "This may need administrator rights or change security settings like the firewall.",
        "catastrophic": "This is extremely dangerous and is blocked.",
    }.get(risk, "This is a sensitive action.")
    return (
        f"I need your confirmation before I {action}. "
        f"{reason} {risk_line} "
        f"Say yes to proceed, or no to cancel."
    )


def register_pending(
    *,
    tool_name: str,
    tool_args: Optional[Dict[str, Any]],
    action: str,
    reason: str,
    risk: str = "privileged",
    ttl_sec: float = 120.0,
    system_prompt_hint: bool = False,
    spoken_prompt: Optional[str] = None,
    meta: Optional[Dict[str, Any]] = None,
) -> PendingConfirm:
    """Replace any existing pending confirm with a new one."""
    global _active
    cleaned = _strip_confirm_fields(tool_args)
    fp = fingerprint(tool_name, cleaned)
    prompt = spoken_prompt or build_spoken_prompt(action=action, reason=reason, risk=risk)
    pending = PendingConfirm(
        pending_id=uuid.uuid4().hex[:12],
        tool_name=tool_name,
        tool_args=cleaned,
        args_fingerprint=fp,
        risk=risk,
        action=action,
        reason=reason,
        summary=f"{tool_name}:{action}",
        spoken_prompt=prompt,
        created_at=time.time(),
        ttl_sec=float(ttl_sec or 120.0),
        approved=False,
        system_prompt_hint=system_prompt_hint,
        meta=dict(meta or {}),
    )
    with _lock:
        _active = pending
    return pending


def mark_approved(pending_id: Optional[str] = None) -> Optional[PendingConfirm]:
    global _active
    with _lock:
        if _active is None or _active.expired():
            _active = None
            return None
        if pending_id and _active.pending_id != pending_id:
            return None
        _active.approved = True
        return _active


def classify_confirm_utterance(text: str) -> Optional[str]:
    """Return 'affirm', 'deny', or None if not a confirm response."""
    t = (text or "").strip()
    if not t:
        return None
    # Prefer deny when both match ("no I don't want yes...") — rare; deny wins if first word is no
    first = t.split()[0].lower().strip(",.!?")
    if first in ("no", "nope", "nah", "cancel", "stop", "abort"):
        return "deny"
    if _DENY_RE.search(t) and not _AFFIRM_RE.search(t):
        return "deny"
    if _AFFIRM_RE.search(t) and not _DENY_RE.search(t):
        return "affirm"
    if _DENY_RE.search(t) and _AFFIRM_RE.search(t):
        # mixed: "yes, wait no" → deny safer
        deny_at = _DENY_RE.search(t).start()  # type: ignore[union-attr]
        affirm_at = _AFFIRM_RE.search(t).start()  # type: ignore[union-attr]
        return "deny" if deny_at <= affirm_at else "affirm"
    # pure short affirm
    if t.lower() in ("y", "yy", "yas"):
        return "affirm"
    return None


def is_approved_for(
    *,
    cfg: Any,
    tool_name: str,
    tool_args: Optional[Dict[str, Any]],
    confirm: bool,
) -> Tuple[bool, Optional[PendingConfirm]]:
    """True if spoken-approved pending matches this call (or spoken confirm disabled)."""
    if not spoken_confirm_enabled(cfg):
        return bool(confirm), None
    if not confirm:
        return False, get_pending()
    pending = get_pending()
    if pending is None:
        return False, None
    if not pending.approved:
        return False, pending
    if pending.tool_name != tool_name:
        return False, pending
    fp = fingerprint(tool_name, tool_args)
    if fp != pending.args_fingerprint:
        return False, pending
    token = (tool_args or {}).get("confirm_token") or (tool_args or {}).get("pending_id")
    if token and str(token) != pending.pending_id:
        return False, pending
    return True, pending


def consume_if_matching(pending_id: str) -> None:
    global _active
    with _lock:
        if _active and _active.pending_id == pending_id:
            _active = None


def require_spoken_confirm(
    cfg: Any,
    *,
    tool_name: str,
    tool_args: Optional[Dict[str, Any]],
    action: str,
    reason: str,
    risk: str = "privileged",
    kind: str = "privileged",
    confirm: bool = False,
    system_prompt_hint: bool = False,
) -> Optional[Dict[str, Any]]:
    """Return a confirmation_required payload, or None if the call may proceed.

    When spoken confirm is enabled, confirm=true is accepted only after the user
    has spoken approval for this exact tool+args fingerprint.
    When spoken confirm is disabled, falls back to plain confirm boolean.
    """
    from .safety_gate import confirm_enabled, confirmation_payload

    if not confirm_enabled(cfg, kind):
        return None

    ttl = float(getattr(cfg, "spoken_confirm_ttl_sec", 120.0) or 120.0)

    if not spoken_confirm_enabled(cfg):
        if confirm:
            return None
        return confirmation_payload(
            action=action,
            reason=reason,
            risk=risk,
            hints={"spoken_confirm": False},
        )

    ok, pending = is_approved_for(
        cfg=cfg, tool_name=tool_name, tool_args=tool_args, confirm=confirm
    )
    if ok and pending:
        # Consume so the same approval can't be replayed forever
        consume_if_matching(pending.pending_id)
        return None
    if ok and pending is None and confirm and not spoken_confirm_enabled(cfg):
        return None

    # Register / refresh pending for this exact action
    pending = register_pending(
        tool_name=tool_name,
        tool_args=tool_args,
        action=action,
        reason=reason,
        risk=risk,
        ttl_sec=ttl,
        system_prompt_hint=system_prompt_hint,
    )
    payload = confirmation_payload(
        action=action,
        reason=reason,
        risk=risk,
        hints={
            "pending_id": pending.pending_id,
            "spoken_confirm": True,
            "confirm_token": pending.pending_id,
            "system_prompt_hint": system_prompt_hint,
        },
    )
    payload["pending_id"] = pending.pending_id
    payload["spoken_prompt"] = pending.spoken_prompt
    payload["requires_spoken_confirm"] = True
    payload["message"] = (
        f"{pending.spoken_prompt} "
        "Do NOT set confirm=true yourself. Wait for the user to say yes or no. "
        "After they say yes, the same action will run automatically, or you may "
        f"retry with confirm=true and confirm_token='{pending.pending_id}'."
    )
    return payload


def handle_spoken_reply(
    text: str,
    *,
    cfg: Any,
    execute_tool: Callable[[str, Dict[str, Any]], Any],
) -> Optional[str]:
    """If a pending confirm is active, handle yes/no and return final spoken reply.

    Returns None when the utterance should continue through the normal reply engine.
    """
    if not spoken_confirm_enabled(cfg):
        return None
    pending = get_pending()
    if pending is None:
        return None

    verdict = classify_confirm_utterance(text)
    if verdict is None:
        # New unrelated command cancels pending to avoid accidental later yes
        # Keep pending if utterance is very short garbage
        words = (text or "").strip().split()
        if len(words) >= 4:
            clear_pending(pending.pending_id)
            return None
        # Re-prompt briefly
        return pending.spoken_prompt

    if verdict == "deny":
        clear_pending(pending.pending_id)
        return f"Okay, I cancelled {pending.action}."

    # affirm
    mark_approved(pending.pending_id)
    args = dict(pending.tool_args)
    args["confirm"] = True
    args["confirm_token"] = pending.pending_id
    try:
        result = execute_tool(pending.tool_name, args)
    except Exception as e:
        clear_pending(pending.pending_id)
        return f"I tried to proceed after your confirmation, but it failed: {e}"

    success = bool(getattr(result, "success", False))
    body = getattr(result, "reply_text", None) or getattr(result, "error_message", None) or ""

    # Still confirmation_required means mismatch — surface message
    if not success and body and "confirmation_required" in body:
        return (
            "I still need a valid confirmation for that action. "
            + pending.spoken_prompt
        )

    system_note = ""
    if pending.system_prompt_hint or (
        body and any(k in body.lower() for k in ("uac", "elevation", "runas", "administrator"))
    ):
        system_note = (
            " If Windows shows a security or User Account Control prompt, "
            "please approve or deny it on the screen yourself — I cannot click that for you."
        )

    if success:
        clear_pending(pending.pending_id)
        # Prefer a short spoken acknowledgment over raw JSON dumps
        return f"Confirmed. I completed {pending.action}.{system_note}".strip()

    clear_pending(pending.pending_id)
    # Short failure
    excerpt = body.replace("\n", " ")[:180] if body else "unknown error"
    return f"You approved it, but {pending.action} failed: {excerpt}{system_note}"
