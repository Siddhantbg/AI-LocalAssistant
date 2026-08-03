"""Cross-process status bus for wake overlay and desktop UI.

The daemon and desktop app may run in different processes. State, live
transcript, and status labels are written as JSON next to the classic
plain-text jarvis_state file so existing consumers keep working.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, Optional

_lock = threading.Lock()


def _status_path() -> str:
    return os.path.join(tempfile.gettempdir(), "jarvis_status.json")


def _legacy_state_path() -> str:
    return os.path.join(tempfile.gettempdir(), "jarvis_state")


def write_status(
    *,
    state: Optional[str] = None,
    transcript: Optional[str] = None,
    status_label: Optional[str] = None,
    clear_transcript: bool = False,
) -> None:
    """Merge fields into the status JSON and optionally sync legacy state file."""
    with _lock:
        data = _read_unlocked()
        if state is not None:
            data["state"] = state
            try:
                with open(_legacy_state_path(), "w", encoding="utf-8") as f:
                    f.write(state)
            except OSError:
                pass
        if clear_transcript:
            data["transcript"] = ""
        elif transcript is not None:
            data["transcript"] = transcript
        if status_label is not None:
            data["status_label"] = status_label
        data["updated_at"] = time.time()
        try:
            path = _status_path()
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except OSError:
            pass


def read_status() -> Dict[str, Any]:
    with _lock:
        return _read_unlocked()


def _read_unlocked() -> Dict[str, Any]:
    path = _status_path()
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    # Fall back to legacy plain state file
    state = "asleep"
    try:
        if os.path.exists(_legacy_state_path()):
            with open(_legacy_state_path(), "r", encoding="utf-8") as f:
                state = f.read().strip() or "asleep"
    except OSError:
        pass
    return {
        "state": state,
        "transcript": "",
        "status_label": "",
        "updated_at": 0.0,
    }
