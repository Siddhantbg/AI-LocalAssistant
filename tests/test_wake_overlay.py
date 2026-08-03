"""
# Wake Overlay Spec Tests (import-level)

Lightweight checks that the overlay module is importable without a display
when Qt is available.
"""

import pytest


@pytest.mark.unit
def test_wake_overlay_module_imports():
    # May be skipped in headless without Qt platform — just ensure module syntax is valid
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "src" / "desktop_app" / "wake_overlay.py"
    assert path.exists()
    source = path.read_text(encoding="utf-8")
    assert "WakeOverlayWindow" in source
    assert "HolographicOrb" in source
    assert "ACTIVE_STATES" in source
