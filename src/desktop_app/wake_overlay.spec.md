# Wake Overlay Specification

## Purpose

Full-screen holographic wake surface for JARVIS OS. Appears when the assistant
is actively engaged (listening, thinking, speaking, dictating) and hides when
idle or asleep.

## Behaviour

- Frameless always-on-top translucent window over primary monitor (optionally all monitors)
- Translucent black dim + radial edge vignette
- Centre blue holographic orb with pulse and ring animations
- Title "JARVIS", status label, live transcript subtitle
- Polls `jarvis.utils.status_bus` JSON (~8 Hz) for state / transcript / status_label
- Mouse events pass through so the user can keep using the desktop
- Controlled by `wake_overlay_enabled` in config (default true)

## Integration

- Created by `JarvisSystemTray` in `app.py` when the tray starts
- Daemon writes state via `face_widget.JarvisStateManager` and optionally
  `status_bus.write_status(transcript=...)` for live text
- Idle / asleep hide the overlay automatically

## Non-goals

- Clickable UI chrome
- Replacing the optional small FaceWindow
