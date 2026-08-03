# Environment setup (what Jarvis needs “inside”)

This document is the checklist for the **Python env** and related deps.  
Daily launch: see **[HOW_TO_RUN.md](./HOW_TO_RUN.md)** (`scripts\run_desktop_app.bat`).

---

## Two different things (don’t mix them up)

| | What | Where |
|---|------|--------|
| **Python env (this file)** | Interpreter + Python packages for the app | Repo folder `.mamba_env\` |
| **AI models** | LLM / embeddings for brain + intent | **Ollama** (or LM Studio etc.), **not** inside `.mamba_env` |

Jarvis code = this repo.  
Jarvis “brain” = models on the GPU PC via Ollama-compatible APIs.

---

## Source of truth for packages

| File | Role |
|------|------|
| **[requirements.txt](./requirements.txt)** | **All pip packages and version pins** the app installs |
| This **ENV.md** | How to create the env + what each piece is for |
| **scripts\run_desktop_app.bat** | Expects `.mamba_env\python.exe`, then runs `pip install -r requirements.txt` |

You do **not** need to hand-type every package name: install from `requirements.txt`.

---

## What the env folder must contain

Path (repo root):

```
.mamba_env\
  python.exe          ← required by run_desktop_app.bat
  ... (libs, site-packages after install)
```

### Base (conda / micromamba)

| Package | Why |
|---------|-----|
| **Python 3.12** | Supported runtime for this project |
| **`av`** (conda-forge) | FFmpeg bindings; install via micromamba so you avoid messy Windows builds |

### Pip (from `requirements.txt`) — groups

Roughly what’s pulled in when you install the file:

| Area | Examples (see `requirements.txt` for exact versions) |
|------|------------------------------------------------------|
| Voice / STT | `faster-whisper`, `sounddevice`, `webrtcvad`, `pynput`, `rapidfuzz` |
| TTS | `piper-tts`, `chatterbox-tts`, `pygame` |
| Desktop / tray UI | `PyQt6`, `PyQt6-WebEngine`, `psutil`, `mss` |
| Tools / web | `requests`, `beautifulsoup4`, `lxml`, `html2text`, `mcp`, `flask` |
| Memory / ML helpers | `numpy`, `faiss-cpu`, `Pillow`, `pytesseract` |
| Windows GPU Whisper (optional helpers) | `nvidia-cublas-cu12`, `nvidia-cudnn-cu12` |
| Dev / packaging | `pytest`, `pyinstaller`, … |

Platform markers in `requirements.txt` already skip macOS-only or Windows-only lines when not needed.

---

## Create the env (once per PC)

### 1. Install micromamba

https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html

### 2. From the repo root

```powershell
cd "D:\Resume projects\Jarvis"
# or wherever this clone lives

micromamba create -y -p .\.mamba_env python=3.12 -c conda-forge
micromamba install -y -p .\.mamba_env -c conda-forge av
.\.mamba_env\python.exe -m pip install -r requirements.txt
```

### 3. Check

```powershell
.\.mamba_env\python.exe --version
# expect Python 3.12.x

Test-Path .\.mamba_env\python.exe
# expect True
```

### 4. Run the app

```bat
scripts\run_desktop_app.bat
```

That bat will re-run `pip install -r requirements.txt` quietly so deps stay updated.

---

## Outside the env (still required on the machine)

These are **not** created by `requirements.txt`:

| Need | Why |
|------|-----|
| **[Ollama](https://ollama.com/download)** (or OpenAI-compatible server) | Chat model, intent model, embeddings |
| **Mic + speakers** | Wake word + spoken replies |
| **Internet** | Web search (definitions, news, movie dates, …) |
| Optional: **Brave Search API key** | Backup if DuckDuckGo is blocked — https://api-dashboard.search.brave.com/register |
| Optional: **[Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki)** | Better “read my screen” text |
| Optional: NVIDIA **GPU drivers** | Faster Whisper / large models |

Pull models in Ollama separately, e.g.:

```bat
ollama pull <your-chat-model>
```

(Exact model names can be chosen in the setup wizard / Settings.)

---

## Minimal “is the env good?” checklist

- [ ] `.mamba_env\python.exe` exists  
- [ ] `python --version` is 3.12.x  
- [ ] `av` installed via micromamba  
- [ ] `pip install -r requirements.txt` finished without fatal errors  
- [ ] `scripts\run_desktop_app.bat` starts and shows a **tray** icon  
- [ ] Ollama (or other LLM) running / reachable  

---

## Updating packages later

After `git pull` on a new machine or after we change deps:

```powershell
.\.mamba_env\python.exe -m pip install -r requirements.txt
```

Or just run `scripts\run_desktop_app.bat` (it installs requirements automatically).

Do **not** commit `.mamba_env\` to git (it should stay local; large).

---

## Related

- [HOW_TO_RUN.md](./HOW_TO_RUN.md) — launch, tray, daily use  
- [requirements.txt](./requirements.txt) — exact pip list  
- [README.md](./README.md) — features and config overview  
