"""Screenshot capture with Windows support and optional local VLM caption."""

from __future__ import annotations

import base64
import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ...debug import debug_log
from ..base import Tool, ToolContext
from ..types import ToolExecutionResult


def _capture_windows(mode: str = "full") -> Optional[Path]:
    """Capture screen to a temp PNG using mss or PowerShell fallback."""
    tmp = Path(tempfile.mkdtemp(prefix="jarvis_ocr_")) / "shot.png"
    try:
        from PIL import Image  # type: ignore

        if mode == "active":
            # Active window bounds via Win32
            try:
                import ctypes
                from ctypes import wintypes

                user32 = ctypes.windll.user32  # type: ignore[attr-defined]
                hwnd = user32.GetForegroundWindow()
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                left, top = rect.left, rect.top
                w = max(1, rect.right - rect.left)
                h = max(1, rect.bottom - rect.top)
                try:
                    import mss  # type: ignore
                    with mss.mss() as sct:
                        mon = {"left": left, "top": top, "width": w, "height": h}
                        shot = sct.grab(mon)
                        Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX").save(tmp)
                        return tmp
                except ImportError:
                    pass
            except Exception as e:
                debug_log(f"active window capture failed: {e}", "screenshot")

        try:
            import mss  # type: ignore
            with mss.mss() as sct:
                if mode == "all":
                    # Virtual desktop / first mon — grab all monitors region
                    mon = sct.monitors[0]
                else:
                    mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                shot = sct.grab(mon)
                Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX").save(tmp)
                return tmp
        except ImportError:
            # PowerShell System.Drawing fallback
            ps = f"""
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
$bounds = [System.Windows.Forms.SystemInformation]::VirtualScreen
$bmp = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)
$bmp.Save('{str(tmp).replace("'", "''")}')
$g.Dispose(); $bmp.Dispose()
"""
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True, timeout=15, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if tmp.exists():
                return tmp
    except Exception as e:
        debug_log(f"windows capture error: {e}", "screenshot")
    return None


def _capture_macos() -> Optional[Path]:
    sc = shutil.which("screencapture")
    if not sc:
        return None
    tmpdir = tempfile.mkdtemp(prefix="jarvis_ocr_")
    png_path = Path(tmpdir) / "shot.png"
    try:
        ret = subprocess.run([sc, "-x", str(png_path)], timeout=30)
        if ret.returncode == 0 and png_path.exists():
            return png_path
    except Exception:
        pass
    return None


def _ocr_image(path: Path) -> str:
    # Try pytesseract first
    tess = shutil.which("tesseract")
    if tess or True:
        try:
            import pytesseract  # type: ignore
            from PIL import Image  # type: ignore
            with Image.open(path) as im:
                text = pytesseract.image_to_string(im)
                if text and text.strip():
                    return text.strip()
        except Exception as e:
            debug_log(f"tesseract ocr failed: {e}", "screenshot")
    # Windows.Media.Ocr via PowerShell (best-effort)
    if os.name == "nt":
        try:
            # Lightweight: skip complex WinRT binding; return empty if no tesseract
            pass
        except Exception:
            pass
    return ""


def _vlm_describe(path: Path, prompt: str, cfg, context: ToolContext) -> str:
    """Ask Ollama multimodal model to describe the image if available."""
    model = getattr(cfg, "vlm_model", None) or ""
    if not model:
        return ""
    try:
        import requests
        with open(path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        base = getattr(cfg, "ollama_base_url", None) or getattr(cfg, "llm_base_url", "http://127.0.0.1:11434")
        base = str(base).rstrip("/")
        if base.endswith("/v1"):
            base = base[:-3]
        url = f"{base}/api/generate"
        payload = {
            "model": model,
            "prompt": prompt or "Describe this screenshot. Focus on UI text, errors, and actionable elements.",
            "images": [b64],
            "stream": False,
        }
        r = requests.post(url, json=payload, timeout=float(getattr(cfg, "llm_tools_timeout_sec", 120) or 120))
        if r.ok:
            data = r.json()
            return str(data.get("response") or "").strip()
    except Exception as e:
        debug_log(f"vlm describe failed: {e}", "screenshot")
        context.user_print(f"⚠️ Vision model unavailable: {e}")
    return ""


class ScreenshotTool(Tool):
    """Capture screen region and OCR (and optionally describe with a local VLM)."""

    @property
    def name(self) -> str:
        return "screenshot"

    @property
    def description(self) -> str:
        return (
            "Capture the screen (full, active window, or all monitors), run OCR, "
            "and optionally describe the image with a local vision model. "
            "Use to explain errors, read UI text, or understand what is on screen."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "description": "full (default), active, or all",
                },
                "describe": {
                    "type": "boolean",
                    "description": "If true and vlm_model is configured, run local VLM caption",
                },
                "prompt": {
                    "type": "string",
                    "description": "Optional question for the vision model",
                },
            },
            "required": [],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        args = args or {}
        mode = str(args.get("mode") or "full").lower().strip()
        if mode not in ("full", "active", "all"):
            mode = "full"
        context.user_print("📸 Capturing screenshot for OCR…")
        debug_log(f"screenshot: mode={mode}", "screenshot")

        path: Optional[Path] = None
        if os.name == "nt":
            path = _capture_windows(mode=mode)
        elif sys_is_darwin():
            path = _capture_macos()
        else:
            # Linux: try import mss
            path = _capture_windows(mode=mode)  # mss works on Linux too

        if not path or not path.exists():
            return ToolExecutionResult(
                success=False,
                reply_text="Screenshot capture failed. On Windows install mss (`pip install mss`) or ensure PowerShell is available.",
            )

        try:
            ocr_text = _ocr_image(path)
            parts = []
            if ocr_text:
                parts.append(f"OCR TEXT:\n{ocr_text[:12000]}")
            else:
                parts.append("OCR TEXT: (none — install Tesseract for better results)")

            do_describe = bool(args.get("describe")) or bool(getattr(context.cfg, "vlm_model", ""))
            if args.get("describe") is False:
                do_describe = False
            if do_describe and getattr(context.cfg, "vlm_model", ""):
                context.user_print("👁️ Running local vision model…")
                caption = _vlm_describe(
                    path,
                    str(args.get("prompt") or ""),
                    context.cfg,
                    context,
                )
                if caption:
                    parts.append(f"VISION DESCRIPTION:\n{caption[:8000]}")

            # Remember last OCR snippet for context injection consumers
            try:
                from ...utils.status_bus import write_status
                write_status(status_label="screenshot_ready", transcript=ocr_text[:500] if ocr_text else "")
            except Exception:
                pass

            context.user_print("✅ Screenshot processed")
            return ToolExecutionResult(success=True, reply_text="\n\n".join(parts))
        finally:
            try:
                if path and path.exists():
                    path.unlink(missing_ok=True)  # type: ignore[arg-type]
                    path.parent.rmdir()
            except OSError:
                pass


def sys_is_darwin() -> bool:
    import sys
    return sys.platform == "darwin"


class ScreenUnderstandTool(Tool):
    """Explicit screen-understanding tool that forces VLM when configured."""

    @property
    def name(self) -> str:
        return "screenUnderstand"

    @property
    def description(self) -> str:
        return (
            "Capture the active screen and explain it (errors, UI, charts). "
            "Uses OCR plus optional local vision-language model."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "What to understand about the screen",
                },
                "mode": {"type": "string", "description": "full, active, or all"},
            },
            "required": [],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        q = (args or {}).get("question") or "Explain what is shown on the screen and any errors."
        return ScreenshotTool().run(
            {"mode": (args or {}).get("mode") or "active", "describe": True, "prompt": q},
            context,
        )
