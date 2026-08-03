"""Tests for JARVIS OS desktop tools, file safety, and status bus."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.tools.registry import BUILTIN_TOOLS, run_tool_with_retries, ToolExecutionResult
from jarvis.utils.file_roots import resolve_safe, resolve_configured_roots, default_roots
from jarvis.utils import status_bus
from jarvis.utils.file_index import FileIndex


class DummyCfg:
    def __init__(self, **kw):
        self.voice_debug = False
        self.ollama_base_url = "http://localhost"
        self.ollama_chat_model = "test"
        self.llm_chat_timeout_sec = 5.0
        self.llm_tools_timeout_sec = 30.0
        self.location_enabled = False
        self.location_ip_address = None
        self.location_auto_detect = False
        self.use_stdin = True
        self.web_search_enabled = False
        self.mcps = {}
        self.file_search_roots = []
        self.shell_allowed_roots = []
        self.shell_allowed_commands = []
        self.require_destructive_confirm = True
        self.file_index_enabled = True
        self.app_aliases = {}
        self.vlm_model = ""
        self.db_path = str(Path.home() / ".local" / "share" / "jarvis" / "jarvis.db")
        for k, v in kw.items():
            setattr(self, k, v)


class DummyDB:
    pass


def _run(name, args, cfg=None):
    return run_tool_with_retries(
        db=DummyDB(),
        cfg=cfg or DummyCfg(),
        tool_name=name,
        tool_args=args,
        system_prompt="",
        original_prompt="",
        redacted_text="",
        max_retries=0,
    )


@pytest.mark.unit
def test_os_tools_registered():
    for name in (
        "systemInfo", "desktopContext", "windowControl", "processControl",
        "fileSearch", "shellRun", "screenUnderstand",
    ):
        assert name in BUILTIN_TOOLS


@pytest.mark.unit
def test_system_info_runs():
    res = _run("systemInfo", {})
    assert isinstance(res, ToolExecutionResult)
    assert res.success is True
    assert "cpu" in (res.reply_text or "").lower() or "ram" in (res.reply_text or "").lower()


@pytest.mark.unit
def test_process_list():
    res = _run("processControl", {"action": "list", "limit": 5})
    assert res.success is True


@pytest.mark.unit
def test_process_kill_requires_confirm():
    res = _run("processControl", {"action": "kill", "name": "nonexistent_xyz.exe"})
    assert res.success is False
    assert "confirm" in (res.reply_text or "").lower()


@pytest.mark.unit
def test_local_files_delete_requires_confirm(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    f = home / "x.txt"
    f.write_text("hi", encoding="utf-8")
    cfg = DummyCfg(file_search_roots=[str(home)])
    res = _run("localFiles", {"operation": "delete", "path": str(f)}, cfg=cfg)
    assert res.success is False
    assert f.exists()
    res2 = _run("localFiles", {"operation": "delete", "path": str(f), "confirm": True}, cfg=cfg)
    assert res2.success is True
    assert not f.exists()


@pytest.mark.unit
def test_local_files_zip_and_move(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    src = root / "a.txt"
    src.write_text("data", encoding="utf-8")
    cfg = DummyCfg(file_search_roots=[str(root)])
    zip_dest = root / "a.zip"
    res = _run("localFiles", {"operation": "zip", "path": str(src), "dest": str(zip_dest)}, cfg=cfg)
    assert res.success is True
    assert zip_dest.exists()
    dest = root / "b.txt"
    res2 = _run(
        "localFiles",
        {"operation": "move", "path": str(src), "dest": str(dest)},
        cfg=cfg,
    )
    assert res2.success is True
    assert dest.exists()


@pytest.mark.unit
def test_file_roots_block_outside(tmp_path):
    allowed = tmp_path / "ok"
    allowed.mkdir()
    with pytest.raises(PermissionError):
        resolve_safe(str(tmp_path / "secret"), [allowed])


@pytest.mark.unit
def test_file_search_live(tmp_path):
    d = tmp_path / "docs"
    d.mkdir()
    (d / "Resume_Final.pdf").write_bytes(b"%PDF")
    (d / "notes.txt").write_text("x", encoding="utf-8")
    cfg = DummyCfg(file_search_roots=[str(d)], file_index_enabled=False)
    res = _run("fileSearch", {"query": "resume", "limit": 10}, cfg=cfg)
    assert res.success is True
    assert "Resume_Final" in (res.reply_text or "")


@pytest.mark.unit
def test_file_index_rebuild_and_search(tmp_path):
    d = tmp_path / "tree"
    d.mkdir()
    (d / "hello_world.txt").write_text("x", encoding="utf-8")
    idx = FileIndex(tmp_path / "idx.db")
    n = idx.rebuild([d])
    assert n >= 1
    hits = idx.search("hello")
    assert any("hello_world" in h["name"] for h in hits)


@pytest.mark.unit
def test_shell_run_blocks_danger():
    res = _run("shellRun", {"command": "rm -rf /"})
    assert res.success is False


@pytest.mark.unit
def test_shell_run_allowlist(tmp_path):
    cfg = DummyCfg(shell_allowed_roots=[str(tmp_path)], file_search_roots=[str(tmp_path)])
    res = _run("shellRun", {"command": "echo jarvis-os-ok", "cwd": str(tmp_path)}, cfg=cfg)
    assert res.success is True
    assert "jarvis-os-ok" in (res.reply_text or "")


@pytest.mark.unit
def test_status_bus_roundtrip(tmp_path, monkeypatch):
    path = tmp_path / "status.json"
    monkeypatch.setattr(status_bus, "_status_path", lambda: str(path))
    legacy = tmp_path / "legacy_state"
    monkeypatch.setattr(status_bus, "_legacy_state_path", lambda: str(legacy))
    status_bus.write_status(state="listening", transcript="hello jarvis", status_label="Listening...")
    data = status_bus.read_status()
    assert data["state"] == "listening"
    assert "hello" in data["transcript"]
    assert legacy.read_text(encoding="utf-8") == "listening"


@pytest.mark.unit
def test_window_control_invalid_action():
    res = _run("windowControl", {"action": "not_a_real_action", "title": "x"})
    # On non-windows returns Windows only; on Windows unknown action
    assert res.success is False or "Unknown" in (res.reply_text or "") or "Windows" in (res.reply_text or "")


@pytest.mark.unit
def test_default_roots_includes_home():
    roots = default_roots()
    assert any(Path.home() == r or str(r).startswith(str(Path.home())) for r in roots)
