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

Privileged (administrator / firewall / elevation / registry / identity) shell commands also require spoken user approval (`spoken_confirm_enabled`, default on). Jarvis asks out loud and only proceeds after you say **yes** (or cancels on **no**). Catastrophic disk/boot commands are hard-blocked even with confirmation. `systemSettings` only opens Windows Settings UI — it never applies firewall or policy changes silently. **UAC / Windows Security dialogs are never auto-approved** — if the system shows a prompt, you must click Approve or Deny yourself; Jarvis will tell you that.
