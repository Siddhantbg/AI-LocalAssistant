"""Unit tests for privileged/destructive safety gates (no GUI deps)."""

from jarvis.utils.safety_gate import (
    hard_block_shell,
    privileged_shell_match,
    resolve_settings_page,
    needs_confirm,
    confirmation_payload,
)


class Cfg:
    def __init__(self, destructive=True, privileged=True):
        self.require_destructive_confirm = destructive
        self.require_privileged_confirm = privileged


def test_hard_block_format():
    assert hard_block_shell("format c:") is not None
    assert hard_block_shell("diskpart") is not None
    assert hard_block_shell("rm -rf /") is not None


def test_privileged_firewall():
    assert privileged_shell_match("netsh advfirewall set allprofiles state off")
    assert privileged_shell_match("Set-NetFirewallProfile -Enabled False")
    assert privileged_shell_match("Start-Process notepad -Verb RunAs")


def test_safe_dev_commands_not_privileged():
    assert privileged_shell_match("git status") is None
    assert privileged_shell_match("pytest -q") is None
    assert hard_block_shell("echo hello") is None


def test_needs_confirm_logic():
    cfg = Cfg()
    assert needs_confirm(cfg, confirmed=False, kind="privileged") is True
    assert needs_confirm(cfg, confirmed=True, kind="privileged") is False
    cfg2 = Cfg(privileged=False)
    assert needs_confirm(cfg2, confirmed=False, kind="privileged") is False


def test_settings_firewall_uri_is_ui_only():
    uri = resolve_settings_page("firewall")
    assert uri and (uri.startswith("ms-settings:") or uri.startswith("windowsdefender:"))


def test_confirmation_payload_shape():
    p = confirmation_payload(action="shutdown", reason="power off", risk="destructive")
    assert p["error"] == "confirmation_required"
    assert "approve" in p["message"].lower() or "approval" in p["message"].lower()
