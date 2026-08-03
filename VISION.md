# JARVIS OS Vision

Local, always-running Windows AI desktop companion built on [isair/jarvis](https://github.com/isair/jarvis).

## Goals

- Always available in the system tray; wake on "Jarvis" (anywhere in the sentence)
- Fully local: Whisper, Ollama, SQLite memory — no cloud required
- Context-aware: desktop, files, active screen, system sensors
- Immersive wake overlay (dim + holographic orb + live transcription)
- Natural app and filesystem control through voice

## Architecture

| Layer | Location |
|-------|----------|
| Voice / wake / reply | `src/jarvis/` (upstream engine) |
| Tray + wake overlay | `src/desktop_app/` |
| OS / files / vision tools | `src/jarvis/tools/builtin/` |

## Privacy

Offline-first. Destructive actions require explicit confirmation. File access is limited to configured roots.
