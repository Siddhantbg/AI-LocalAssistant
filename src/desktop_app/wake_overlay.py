"""
Full-screen holographic wake overlay for JARVIS OS.

Shows a translucent dim layer, blue central orb, status text, and live
transcript while the assistant is listening / thinking / speaking.
"""

from __future__ import annotations

import math
from typing import Optional

from PyQt6.QtWidgets import QWidget, QLabel, QVBoxLayout, QApplication, QGraphicsOpacityEffect
from PyQt6.QtGui import (
    QPainter, QColor, QBrush, QPen, QRadialGradient, QFont, QLinearGradient,
)
from PyQt6.QtCore import Qt, QTimer, QRectF, pyqtSignal

# States that should show the overlay
ACTIVE_STATES = frozenset({
    "listening", "thinking", "speaking", "dictating", "dictation_processing",
})

OVERLAY_COLORS = {
    "dim": QColor(0, 0, 0, 140),
    "orb_core": QColor("#38bdf8"),      # sky blue
    "orb_glow": QColor("#0ea5e9"),
    "orb_bright": QColor("#7dd3fc"),
    "text": QColor("#e0f2fe"),
    "subtitle": QColor("#bae6fd"),
    "vignette": QColor(0, 10, 30, 180),
}


class HolographicOrb(QWidget):
    """Blue holographic pulsing orb with waveform ring."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedSize(220, 220)
        self._phase = 0.0
        self._rotation = 0.0
        self._amplitude = 0.35  # speaking waveform intensity
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def set_amplitude(self, value: float) -> None:
        self._amplitude = max(0.15, min(1.0, value))

    def _tick(self) -> None:
        self._phase += 0.07
        self._rotation += 1.6
        if self._rotation >= 360:
            self._rotation -= 360
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width() / 2, self.height() / 2

        # Outer glow
        glow_r = 90 + 10 * math.sin(self._phase)
        glow = QRadialGradient(cx, cy, glow_r)
        gc = QColor(OVERLAY_COLORS["orb_glow"])
        gc.setAlphaF(0.25 + 0.15 * math.sin(self._phase))
        glow.setColorAt(0, gc)
        gc2 = QColor(OVERLAY_COLORS["orb_glow"])
        gc2.setAlpha(0)
        glow.setColorAt(1, gc2)
        painter.setBrush(QBrush(glow))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QRectF(cx - glow_r, cy - glow_r, glow_r * 2, glow_r * 2))

        # Waveform ring
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(3):
            amp = self._amplitude * (12 + 6 * math.sin(self._phase * 1.7 + i))
            pen = QPen(OVERLAY_COLORS["orb_bright"])
            pen.setWidthF(2.0)
            c = QColor(OVERLAY_COLORS["orb_bright"])
            c.setAlphaF(0.35 + 0.2 * i)
            pen.setColor(c)
            painter.setPen(pen)
            r = 55 + i * 14 + amp * 0.4
            painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        # Core
        core_r = 28 + 4 * math.sin(self._phase)
        core = QRadialGradient(cx - 6, cy - 6, core_r * 1.4)
        core.setColorAt(0, OVERLAY_COLORS["orb_bright"])
        core.setColorAt(0.6, OVERLAY_COLORS["orb_core"])
        core.setColorAt(1, OVERLAY_COLORS["orb_glow"])
        painter.setBrush(QBrush(core))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QRectF(cx - core_r, cy - core_r, core_r * 2, core_r * 2))

        # Rotating arcs
        pen = QPen(OVERLAY_COLORS["orb_bright"])
        pen.setWidth(2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        arc_rect = QRectF(cx - 48, cy - 48, 96, 96)
        for offset in (0, 120, 240):
            painter.save()
            painter.translate(cx, cy)
            painter.rotate(self._rotation + offset)
            painter.translate(-cx, -cy)
            painter.drawArc(arc_rect, 0, 120 * 16)
            painter.restore()


class WakeOverlayWindow(QWidget):
    """Frameless always-on-top dim overlay covering the primary (or all) screens."""

    closed_by_escape = pyqtSignal()

    def __init__(self, cover_all_monitors: bool = True):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput  # clicks pass through by default
        )
        # Re-enable input so Escape can work — actually Tool + TransparentForInput
        # prevents interaction. Drop transparent for input so we can show status
        # but use WA_TransparentForMouseEvents for click-through except we want click-through fully.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._cover_all = cover_all_monitors
        self._state = "idle"
        self._transcript = ""
        self._status = "Listening..."

        self._layout = QVBoxLayout(self)
        self._layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._orb = HolographicOrb()
        self._layout.addWidget(self._orb, alignment=Qt.AlignmentFlag.AlignCenter)

        self._title = QLabel("JARVIS")
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_font = QFont("Segoe UI", 22, QFont.Weight.Light)
        title_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 6)
        self._title.setFont(title_font)
        self._title.setStyleSheet("color: #e0f2fe; background: transparent;")
        self._layout.addWidget(self._title)

        self._status_label = QLabel(self._status)
        self._status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status_label.setStyleSheet("color: #7dd3fc; background: transparent; font-size: 16px;")
        self._layout.addWidget(self._status_label)

        self._subtitle = QLabel("")
        self._subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._subtitle.setWordWrap(True)
        self._subtitle.setMaximumWidth(720)
        self._subtitle.setStyleSheet(
            "color: #bae6fd; background: transparent; font-size: 14px; padding: 12px 24px;"
        )
        self._layout.addWidget(self._subtitle, alignment=Qt.AlignmentFlag.AlignCenter)

        self._poll = QTimer(self)
        self._poll.timeout.connect(self._poll_status)
        self._poll.start(120)

        self._geometry_timer = QTimer(self)
        self._geometry_timer.timeout.connect(self._apply_geometry)
        self._geometry_timer.setSingleShot(True)

    def _apply_geometry(self) -> None:
        app = QApplication.instance()
        if not app:
            return
        screens = app.screens()
        if not screens:
            return
        if self._cover_all and len(screens) > 1:
            # Union of all screens
            left = min(s.geometry().left() for s in screens)
            top = min(s.geometry().top() for s in screens)
            right = max(s.geometry().right() for s in screens)
            bottom = max(s.geometry().bottom() for s in screens)
            self.setGeometry(left, top, right - left + 1, bottom - top + 1)
        else:
            geo = app.primaryScreen().geometry()
            self.setGeometry(geo)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Dim fill
        painter.fillRect(self.rect(), OVERLAY_COLORS["dim"])
        # Vignette
        w, h = self.width(), self.height()
        vig = QRadialGradient(w / 2, h / 2, max(w, h) * 0.65)
        c0 = QColor(0, 0, 0, 0)
        c1 = OVERLAY_COLORS["vignette"]
        vig.setColorAt(0.45, c0)
        vig.setColorAt(1.0, c1)
        painter.fillRect(self.rect(), QBrush(vig))

    def set_ui(self, state: str, transcript: str = "", status: str = "") -> None:
        self._state = state
        if transcript is not None:
            self._transcript = transcript
        labels = {
            "listening": "Listening...",
            "thinking": "Thinking...",
            "speaking": "Speaking...",
            "dictating": "Dictating...",
            "dictation_processing": "Processing dictation...",
            "idle": "Ready",
            "asleep": "",
        }
        self._status = status or labels.get(state, state.title())
        self._status_label.setText(self._status)
        self._subtitle.setText(self._transcript or "")
        if state == "speaking":
            self._orb.set_amplitude(0.85)
        elif state == "listening":
            self._orb.set_amplitude(0.55)
        elif state == "thinking":
            self._orb.set_amplitude(0.35)
        else:
            self._orb.set_amplitude(0.25)

    def _poll_status(self) -> None:
        try:
            from jarvis.utils.status_bus import read_status
            data = read_status()
        except Exception:
            try:
                from desktop_app.face_widget import get_jarvis_state
                data = {"state": get_jarvis_state().state.value, "transcript": "", "status_label": ""}
            except Exception:
                return

        state = str(data.get("state") or "idle")
        transcript = str(data.get("transcript") or "")
        label = str(data.get("status_label") or "")
        self.set_ui(state, transcript, label)

        if state in ACTIVE_STATES:
            if not self.isVisible():
                self._apply_geometry()
                self.show()
        else:
            if self.isVisible():
                self.hide()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._apply_geometry()
