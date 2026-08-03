# JARVIS OS Roadmap

## Done / in progress (this fork)

1. Bootstrap from isair/jarvis
2. Full-screen holographic wake overlay
3. Desktop awareness tools (`systemInfo`, `desktopContext`, `windowControl`, `processControl`)
4. Windows screenshot + OCR (+ optional local VLM)
5. Expanded `localFiles`, `fileSearch`, optional FTS index
6. Allowlisted `shellRun` for coding workflows
7. Safety confirms for destructive ops
8. `mediaControl` (volume, mute, play/pause, next/prev, lock)
9. `typeText` (paste/type into focused window; password-window guard)
10. `systemPower` (lock/sleep/hibernate/shutdown/restart with confirms)
11. `systemSettings` (open allowlisted ms-settings pages only — no silent mutations)
12. Privileged safety gate (`require_privileged_confirm`) for admin/firewall/elevation shell
13. Spoken double-confirm (`spoken_confirm_enabled`): yes/no voice before high-risk actions;
    `confirm=true` alone is rejected until the user speaks yes. Engine speaks the challenge
    and auto-runs the stored action on approval. UAC/Windows security dialogs are never
    auto-clicked — Jarvis asks the user to approve/deny on screen.

## Later

- Deeper VLM on-demand capture
- Richer multi-step macros ("coding mode")
- Packaging OS-tool deps into Windows installer
- Evals for open-app / find-file / RAM intents
- Brightness / exact volume level APIs
- Optional UI automation (click menus via UIA)

