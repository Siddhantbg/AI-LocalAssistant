# How to run Jarvis (this codebase)

**Preferred way on Windows (dev / this repo):**

```bat
scripts\run_desktop_app.bat
```

That script **already exists** in this repo. It points Python at **this checkout’s `src\`**, so the app uses **your local code** (tray + tools + wake word) without packaging an installer.

---

## Short answer: do I only run the bat?

| Situation | What you do |
|-----------|-------------|
| **First time on a PC** | Install a few prereqs once (see below), then run the bat |
| **Every day after that** | Run `scripts\run_desktop_app.bat` (or leave Jarvis in the tray) |
| **Do I keep Cursor / Explorer open?** | No |
| **Must something keep running?** | Yes — the **Jarvis process** (tray app). Quitting it stops listening |

It is **not** fully zero-setup the first time: you need a Python env (`.mamba_env`) and a model server (usually Ollama). After that, the bat is the main daily launch.

---

## Prerequisites (once per PC)

### 1. This repo on disk

```bat
git clone https://github.com/Siddhantbg/AI-LocalAssistant.git
cd AI-LocalAssistant
```

(Or use your existing folder, e.g. `D:\Resume projects\Jarvis`.)

### 2. Micromamba env at `.mamba_env`

Full detail: **[ENV.md](./ENV.md)** (what goes inside the env, package groups, checklist).

`run_desktop_app.bat` **requires** `\.mamba_env\python.exe`. If missing it prints an error and stops.

**Package list (source of truth):** [requirements.txt](./requirements.txt)

Create it once (from repo root) if you have [micromamba](https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html):

```powershell
micromamba create -y -p .\.mamba_env python=3.12 -c conda-forge
micromamba install -y -p .\.mamba_env -c conda-forge av
.\.mamba_env\python.exe -m pip install -r requirements.txt
```

Alternatively, `scripts\run_windows.ps1` can create the micromamba env (it starts the **CLI daemon**, not the tray UI). For the tray app, use the desktop bat after the env exists.

### 3. Local AI models (GPU PC)

Install **[Ollama](https://ollama.com/download)** (recommended), pull a chat model, leave Ollama running (or let the app try to start it).

Or use LM Studio / llama.cpp / etc. and point the setup wizard at an **OpenAI-compatible** URL.

### 4. Hardware

- Working **microphone** (and speakers for TTS)
- **Internet** if you want web search answers
- Optional: **Brave** key in Settings → only if DuckDuckGo is blocked often  
  - Dashboard: https://api-dashboard.search.brave.com/register  

### 5. Optional (better screen reading)

- [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki)
- Vision model in Ollama (`vlm_model` in config, e.g. `llava`) if you want richer screen understanding

---

## Preferred launch (tray app)

From a Command Prompt or PowerShell **in the repo**, or double-click:

```bat
scripts\run_desktop_app.bat
```

Optional voice debug:

```bat
scripts\run_desktop_app.bat --voice-debug
```

### What the bat does for you

1. `cd` to the **project root**
2. Sets `PYTHONPATH` → **`src\`** (this codebase)
3. Uses **`.mamba_env\python.exe`**
4. `pip install -r requirements.txt` (quiet update)
5. Regenerates desktop icons
6. Runs: `python -m desktop_app`

So: **yes — it runs this codebase** as the live app. No separate “install product to Program Files” step for daily dev use.

---

## After it starts

1. Splash → **Setup wizard** on first run (pick LLM / Whisper / mic if asked).
2. Jarvis appears in the **system tray** (Windows taskbar).  
   If you don’t see it, click **^** (show hidden icons) — same area as WhatsApp / OneDrive.
3. Right-click the tray icon:
   - Settings, logs, face, dictation history, start/stop, quit, etc.
4. Say **“Jarvis …”** anywhere in the sentence when it is listening.
5. Leave the app running in the tray; you do **not** need a visible console forever (closing console may kill the process if you launched from that window — prefer leaving it minimized, or start via a shortcut and leave tray alive).

---

## Other ways to run (not preferred for day-to-day)

| Command | What it is |
|---------|------------|
| `scripts\run_desktop_app.bat` | **Preferred** — tray UI + daemon |
| `scripts\run_desktop_app.sh` | Same idea on Linux/macOS |
| `scripts\run_windows.ps1` | Sets up env + **CLI daemon only** (no tray) |
| `python -m desktop_app` | Same as bat if `PYTHONPATH=src` and correct venv |
| Release **`Jarvis.exe`** | Bundled installer/build; not required when developing this repo |

---

## Web search (“what is React?”, synonyms, movie dates, etc.)

Already built in when the PC has internet:

1. Microphone → wake word  
2. `webSearch` (DuckDuckGo → optional Brave → Wikipedia)  
3. Local model summarizes  
4. TTS narrates the answer  

Enable stays on by default: `web_search_enabled: true`. Optional:

```json
"brave_search_api_key": "YOUR_KEY"
```

---

## Safety (spoken confirm)

Risky actions (shutdown, admin/firewall-style shell, delete, kill process, password fields) ask you out loud to say **yes** or **no**.  
Windows **UAC** is never auto-clicked — you approve on screen yourself.

---

## Typical day on the GPU PC

1. Power on PC, ensure Ollama (or other model server) is available.  
2. Double-click or run: `scripts\run_desktop_app.bat`  
3. Use tray; speak *“Jarvis …”*  
4. Quit only from tray **Quit** when done (optional — can leave always on).

If you change code in this repo, **restart** the desktop app so it reloads your changes.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `Mamba environment not found` | Create `.mamba_env` (see Prerequisites) |
| No tray icon | Check **^** hidden icons |
| No voice reaction | Wizard: mic + Whisper; check Logs from tray |
| No smart answers | Ollama/model running; models pulled |
| No web answers | Internet on; `web_search_enabled` true; try Brave key |
| Port / “already running” | Tray: quit old instance, or “Kill existing” dialog |

---

## Related docs

- `README.md` — product overview, config, models  
- `VISION.md` — OS companion goals  
- `ROADMAP.md` — what was added for desktop control / safety  
- `evals/jarvis_os_intents.md` — OS voice intents map  
