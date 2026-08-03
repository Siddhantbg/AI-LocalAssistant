"""Windows desktop helpers used by OS-companion tools.

Safe, defensive wrappers around Win32 / psutil. On non-Windows platforms
functions return empty or no-op results so unit tests can import the module.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

IS_WINDOWS = sys.platform == "win32"


def get_system_info() -> Dict[str, Any]:
    """Collect CPU, RAM, disk, battery, monitors, and GPU summary."""
    info: Dict[str, Any] = {
        "platform": platform.platform(),
        "hostname": platform.node(),
        "python": platform.python_version(),
    }
    try:
        import psutil  # type: ignore
    except ImportError:
        info["error"] = "psutil not installed"
        return info

    info["cpu"] = {
        "physical_cores": psutil.cpu_count(logical=False),
        "logical_cores": psutil.cpu_count(logical=True),
        "percent": psutil.cpu_percent(interval=0.15),
        "freq_mhz": getattr(psutil.cpu_freq(), "current", None) if psutil.cpu_freq() else None,
    }
    vm = psutil.virtual_memory()
    info["ram"] = {
        "total_gb": round(vm.total / (1024 ** 3), 2),
        "available_gb": round(vm.available / (1024 ** 3), 2),
        "used_gb": round(vm.used / (1024 ** 3), 2),
        "percent": vm.percent,
    }
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            disks.append({
                "device": part.device,
                "mount": part.mountpoint,
                "fstype": part.fstype,
                "total_gb": round(usage.total / (1024 ** 3), 2),
                "free_gb": round(usage.free / (1024 ** 3), 2),
                "percent": usage.percent,
            })
        except (PermissionError, OSError):
            continue
    info["disks"] = disks

    try:
        bat = psutil.sensors_battery()
        if bat:
            info["battery"] = {
                "percent": bat.percent,
                "plugged_in": bat.power_plugged,
                "secs_left": bat.secsleft if bat.secsleft and bat.secsleft > 0 else None,
            }
        else:
            info["battery"] = None
    except Exception:
        info["battery"] = None

    info["network"] = _network_summary()
    info["displays"] = list_displays()
    info["gpu"] = _gpu_summary()
    return info


def _network_summary() -> Dict[str, Any]:
    try:
        import psutil  # type: ignore
        counters = psutil.net_io_counters()
        addrs = {}
        for name, snics in psutil.net_if_addrs().items():
            for snic in snics:
                if getattr(snic, "family", None) and str(snic.family).endswith("AF_INET"):
                    addrs[name] = snic.address
                    break
                # Windows may use numeric AF_INET
                if getattr(snic, "family", None) == 2:
                    addrs[name] = snic.address
                    break
        return {
            "bytes_sent_mb": round(counters.bytes_sent / (1024 ** 2), 2),
            "bytes_recv_mb": round(counters.bytes_recv / (1024 ** 2), 2),
            "interfaces": addrs,
        }
    except Exception as e:
        return {"error": str(e)}


def _gpu_summary() -> Any:
    if not IS_WINDOWS:
        return None
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,temperature.gpu,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            gpus = []
            for line in out.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 5:
                    gpus.append({
                        "name": parts[0],
                        "memory_total_mb": parts[1],
                        "memory_used_mb": parts[2],
                        "temp_c": parts[3],
                        "util_percent": parts[4],
                    })
            return gpus
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass
    # Fallback: WMI video controller name
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"],
            capture_output=True, text=True, timeout=8, check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            return [{"name": n.strip()} for n in out.stdout.splitlines() if n.strip()]
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass
    return None


def list_displays() -> List[Dict[str, Any]]:
    if not IS_WINDOWS:
        return []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        monitors: List[Dict[str, Any]] = []

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", RECT),
                ("rcWork", RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        MonitorEnumProc = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM
        )

        def _callback(hmonitor, hdc, lprect, lparam):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmonitor, ctypes.byref(mi)):
                w = mi.rcMonitor.right - mi.rcMonitor.left
                h = mi.rcMonitor.bottom - mi.rcMonitor.top
                monitors.append({
                    "left": mi.rcMonitor.left,
                    "top": mi.rcMonitor.top,
                    "width": w,
                    "height": h,
                    "primary": bool(mi.dwFlags & 1),
                })
            return True

        user32.EnumDisplayMonitors(0, 0, MonitorEnumProc(_callback), 0)
        return monitors
    except Exception:
        return []


def get_desktop_context() -> Dict[str, Any]:
    """Foreground window, open windows sample, clipboard, cursor."""
    ctx: Dict[str, Any] = {}
    if not IS_WINDOWS:
        ctx["error"] = "desktopContext is only available on Windows"
        return ctx
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = ""
        try:
            import psutil  # type: ignore
            proc_name = psutil.Process(pid.value).name()
        except Exception:
            pass
        ctx["foreground"] = {
            "title": buf.value,
            "hwnd": int(hwnd),
            "pid": int(pid.value),
            "process": proc_name,
        }
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        ctx["cursor"] = {"x": pt.x, "y": pt.y}
        ctx["clipboard"] = get_clipboard_text()
        ctx["windows"] = list_windows(max_count=40)
    except Exception as e:
        ctx["error"] = str(e)
    return ctx


def get_clipboard_text(max_chars: int = 4000) -> str:
    if not IS_WINDOWS:
        return ""
    try:
        import ctypes
        CF_UNICODETEXT = 13
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        if not user32.OpenClipboard(0):
            return ""
        try:
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                text = ctypes.wstring_at(ptr)
                return text[:max_chars]
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
    except Exception:
        return ""


def list_windows(max_count: int = 50) -> List[Dict[str, Any]]:
    if not IS_WINDOWS:
        return []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        results: List[Dict[str, Any]] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def enum_proc(hwnd, lparam):
            if len(results) >= max_count:
                return False
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            results.append({
                "title": title,
                "hwnd": int(hwnd),
                "pid": int(pid.value),
                "left": rect.left,
                "top": rect.top,
                "right": rect.right,
                "bottom": rect.bottom,
            })
            return True

        user32.EnumWindows(enum_proc, 0)
        return results
    except Exception:
        return []


def find_window(query: str) -> Optional[Dict[str, Any]]:
    q = (query or "").strip().lower()
    if not q:
        return None
    for w in list_windows(max_count=80):
        if q in w["title"].lower():
            return w
    return None


def window_action(
    action: str,
    *,
    title: Optional[str] = None,
    hwnd: Optional[int] = None,
    monitor_index: Optional[int] = None,
    x: Optional[int] = None,
    y: Optional[int] = None,
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> Dict[str, Any]:
    if not IS_WINDOWS:
        return {"success": False, "error": "Windows only"}
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    target = hwnd
    if target is None and title:
        w = find_window(title)
        if not w:
            return {"success": False, "error": f"No window matching '{title}'"}
        target = w["hwnd"]
    if target is None:
        return {"success": False, "error": "Provide title or hwnd"}

    SW_MINIMIZE = 6
    SW_MAXIMIZE = 3
    SW_RESTORE = 9
    SW_SHOW = 5

    action = action.lower().strip()
    if action in ("focus", "activate", "switch"):
        user32.ShowWindow(target, SW_RESTORE)
        user32.SetForegroundWindow(target)
        return {"success": True, "action": "focus", "hwnd": target}
    if action in ("minimize", "minimise"):
        user32.ShowWindow(target, SW_MINIMIZE)
        return {"success": True, "action": "minimize", "hwnd": target}
    if action in ("maximize", "maximise"):
        user32.ShowWindow(target, SW_MAXIMIZE)
        return {"success": True, "action": "maximize", "hwnd": target}
    if action in ("close",):
        WM_CLOSE = 0x0010
        user32.PostMessageW(target, WM_CLOSE, 0, 0)
        return {"success": True, "action": "close", "hwnd": target}
    if action in ("restore",):
        user32.ShowWindow(target, SW_RESTORE)
        return {"success": True, "action": "restore", "hwnd": target}
    if action in ("move", "resize", "position"):
        if monitor_index is not None:
            displays = list_displays()
            if 0 <= monitor_index < len(displays):
                mon = displays[monitor_index]
                x = mon["left"] + 40
                y = mon["top"] + 40
                width = width or max(800, mon["width"] - 80)
                height = height or max(600, mon["height"] - 80)
        rect = wintypes.RECT()
        user32.GetWindowRect(target, ctypes.byref(rect))
        cx = x if x is not None else rect.left
        cy = y if y is not None else rect.top
        cw = width if width is not None else (rect.right - rect.left)
        ch = height if height is not None else (rect.bottom - rect.top)
        user32.ShowWindow(target, SW_RESTORE)
        user32.MoveWindow(target, int(cx), int(cy), int(cw), int(ch), True)
        return {
            "success": True, "action": action, "hwnd": target,
            "x": cx, "y": cy, "width": cw, "height": ch,
        }
    if action in ("minimize_all", "minimise_all", "show_desktop"):
        # Win+D style — open shell ShowDesktop
        try:
            subprocess.Popen(
                ["powershell", "-NoProfile", "-Command",
                 "(New-Object -ComObject Shell.Application).MinimizeAll()"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"success": True, "action": "minimize_all"}
        except Exception as e:
            return {"success": False, "error": str(e)}
    return {"success": False, "error": f"Unknown action: {action}"}


# Common app launch aliases (Windows)
DEFAULT_APP_ALIASES: Dict[str, List[str]] = {
    "vscode": ["code", "Code.exe"],
    "code": ["code", "Code.exe"],
    "visual studio code": ["code", "Code.exe"],
    "chrome": ["chrome", "chrome.exe"],
    "google chrome": ["chrome", "chrome.exe"],
    "edge": ["msedge", "msedge.exe"],
    "firefox": ["firefox", "firefox.exe"],
    "spotify": ["spotify", "Spotify.exe"],
    "discord": ["discord", "Discord.exe"],
    "terminal": ["wt", "WindowsTerminal.exe", "cmd"],
    "powershell": ["pwsh", "powershell"],
    "notepad": ["notepad"],
    "explorer": ["explorer"],
    "docker": ["Docker Desktop", "Docker Desktop.exe"],
    "docker desktop": ["Docker Desktop", "Docker Desktop.exe"],
}


def open_application(name: str, aliases: Optional[Dict[str, Any]] = None, url: Optional[str] = None) -> Dict[str, Any]:
    """Launch an application by friendly name or path."""
    if not name and not url:
        return {"success": False, "error": "Provide name or url"}
    if url:
        try:
            if IS_WINDOWS:
                os.startfile(url)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", url])
            return {"success": True, "opened": url}
        except Exception as e:
            return {"success": False, "error": str(e)}

    key = name.strip().lower()
    candidates: List[str] = []
    if aliases:
        val = aliases.get(key) or aliases.get(name)
        if isinstance(val, str):
            candidates.append(val)
        elif isinstance(val, list):
            candidates.extend(str(v) for v in val)
    for k, v in DEFAULT_APP_ALIASES.items():
        if k == key or key in k:
            candidates.extend(v)
    candidates.append(name)

    # Try PATH and start command
    for cand in candidates:
        path = shutil.which(cand)
        if path:
            try:
                if IS_WINDOWS:
                    subprocess.Popen([path], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if cand.lower().endswith(".exe") else 0)
                else:
                    subprocess.Popen([path])
                return {"success": True, "opened": path, "via": "path"}
            except Exception as e:
                last_err = str(e)
                continue
        if IS_WINDOWS:
            try:
                # Shell execute by name (Start Menu lookup)
                os.startfile(cand)  # type: ignore[attr-defined]
                return {"success": True, "opened": cand, "via": "startfile"}
            except Exception:
                try:
                    subprocess.Popen(
                        ["cmd", "/c", "start", "", cand],
                        shell=False,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    return {"success": True, "opened": cand, "via": "start"}
                except Exception as e:
                    last_err = str(e)
                    continue
    # Search Start Menu shortcuts
    if IS_WINDOWS:
        hit = _find_start_menu_shortcut(key)
        if hit:
            try:
                os.startfile(hit)  # type: ignore[attr-defined]
                return {"success": True, "opened": hit, "via": "start_menu"}
            except Exception as e:
                return {"success": False, "error": str(e)}
    return {"success": False, "error": f"Could not open '{name}'"}


def _find_start_menu_shortcut(query: str) -> Optional[str]:
    roots = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
    ]
    q = query.lower().replace(" ", "")
    for root in roots:
        if not root.exists():
            continue
        try:
            for path in root.rglob("*.lnk"):
                stem = path.stem.lower().replace(" ", "")
                if q in stem or stem in q:
                    return str(path)
        except OSError:
            continue
    return None


def list_top_processes(limit: int = 15, sort_by: str = "memory") -> List[Dict[str, Any]]:
    try:
        import psutil  # type: ignore
    except ImportError:
        return []
    procs = []
    for p in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
        try:
            info = p.info
            mem = info.get("memory_info")
            rss = mem.rss if mem else 0
            procs.append({
                "pid": info.get("pid"),
                "name": info.get("name") or "?",
                "memory_mb": round(rss / (1024 ** 2), 1),
                "cpu_percent": info.get("cpu_percent") or 0.0,
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    key = "cpu_percent" if sort_by == "cpu" else "memory_mb"
    procs.sort(key=lambda x: x.get(key, 0), reverse=True)
    return procs[:limit]


# Process names that must never be killed without extreme care
PROTECTED_PROCESSES = {
    "system", "smss.exe", "csrss.exe", "wininit.exe", "services.exe",
    "lsass.exe", "svchost.exe", "winlogon.exe", "explorer.exe",
    "dwm.exe", "fontdrvhost.exe", "registry", "idle",
}


def kill_process(
    *,
    name: Optional[str] = None,
    pid: Optional[int] = None,
    confirm: bool = False,
) -> Dict[str, Any]:
    if not confirm:
        return {
            "success": False,
            "error": "confirmation_required",
            "message": "Set confirm=true to kill a process. Destructive action.",
        }
    try:
        import psutil  # type: ignore
    except ImportError:
        return {"success": False, "error": "psutil not installed"}

    targets = []
    if pid is not None:
        try:
            targets.append(psutil.Process(pid))
        except psutil.NoSuchProcess:
            return {"success": False, "error": f"No process with pid {pid}"}
    elif name:
        needle = name.lower()
        if not needle.endswith(".exe"):
            needle_exe = needle + ".exe"
        else:
            needle_exe = needle
        if needle_exe in PROTECTED_PROCESSES or needle in PROTECTED_PROCESSES:
            return {"success": False, "error": f"Refusing to kill protected process '{name}'"}
        for p in psutil.process_iter(["pid", "name"]):
            try:
                n = (p.info.get("name") or "").lower()
                if n == needle or n == needle_exe or needle in n:
                    targets.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    else:
        return {"success": False, "error": "Provide name or pid"}

    if not targets:
        return {"success": False, "error": f"No matching process for name={name} pid={pid}"}

    killed = []
    errors = []
    for p in targets:
        try:
            pname = p.name()
            if pname.lower() in PROTECTED_PROCESSES:
                errors.append(f"skipped protected {pname}")
                continue
            p.terminate()
            killed.append({"pid": p.pid, "name": pname})
        except (psutil.NoSuchProcess, psutil.AccessDenied) as e:
            errors.append(str(e))
    return {"success": bool(killed), "killed": killed, "errors": errors}


# ---------------------------------------------------------------------------
# Media keys + text injection (Siri/Alexa-style desktop control)
# ---------------------------------------------------------------------------

# Virtual-key codes (Windows)
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_VK_MEDIA_NEXT = 0xB0
_VK_MEDIA_PREV = 0xB1
_VK_MEDIA_STOP = 0xB2
_VK_MEDIA_PLAY_PAUSE = 0xB3

_MEDIA_ACTIONS: Dict[str, int] = {
    "mute": _VK_VOLUME_MUTE,
    "mute_toggle": _VK_VOLUME_MUTE,
    "volume_mute": _VK_VOLUME_MUTE,
    "volume_up": _VK_VOLUME_UP,
    "louder": _VK_VOLUME_UP,
    "volume_down": _VK_VOLUME_DOWN,
    "quieter": _VK_VOLUME_DOWN,
    "play_pause": _VK_MEDIA_PLAY_PAUSE,
    "play": _VK_MEDIA_PLAY_PAUSE,
    "pause": _VK_MEDIA_PLAY_PAUSE,
    "next": _VK_MEDIA_NEXT,
    "next_track": _VK_MEDIA_NEXT,
    "previous": _VK_MEDIA_PREV,
    "prev": _VK_MEDIA_PREV,
    "previous_track": _VK_MEDIA_PREV,
    "stop": _VK_MEDIA_STOP,
}


def _press_vk(vk: int) -> None:
    """Send a single virtual-key down/up (extended media keys)."""
    import ctypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002
    user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY, 0)
    user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)


def media_control(action: str, steps: int = 1) -> Dict[str, Any]:
    """Fire system media keys (volume, play/pause, next/prev).

    ``steps`` repeats volume_up / volume_down (clamped 1–15).
    """
    if not IS_WINDOWS:
        return {"success": False, "error": "Windows only"}
    key = (action or "").strip().lower().replace("-", "_").replace(" ", "_")
    vk = _MEDIA_ACTIONS.get(key)
    if vk is None:
        return {
            "success": False,
            "error": f"Unknown media action '{action}'",
            "allowed": sorted(set(_MEDIA_ACTIONS.keys())),
        }
    count = 1
    if vk in (_VK_VOLUME_UP, _VK_VOLUME_DOWN):
        try:
            count = max(1, min(15, int(steps)))
        except (TypeError, ValueError):
            count = 1
    try:
        for _ in range(count):
            _press_vk(vk)
        return {"success": True, "action": key, "steps": count}
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_foreground_window_title() -> str:
    """Return the title of the currently focused window (best-effort)."""
    if not IS_WINDOWS:
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value or ""
    except Exception:
        return ""


def _looks_like_password_field(title: str) -> bool:
    t = (title or "").lower()
    needles = (
        "password", "passwd", "passcode", "sign in", "sign-in", "login",
        "log in", "credential", "unlock", "authenticate", "2fa", "otp",
        "pin entry", "security code",
    )
    return any(n in t for n in needles)


def _set_clipboard_text(text: str) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HANDLE]
    kernel32.GlobalFree.restype = wintypes.HANDLE

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    if not user32.OpenClipboard(None):
        raise OSError("OpenClipboard failed")
    try:
        user32.EmptyClipboard()
        encoded = text.encode("utf-16-le") + b"\x00\x00"
        h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not h:
            raise OSError("GlobalAlloc failed")
        ptr = kernel32.GlobalLock(h)
        if not ptr:
            kernel32.GlobalFree(h)
            raise OSError("GlobalLock failed")
        ctypes.memmove(ptr, encoded, len(encoded))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(CF_UNICODETEXT, h):
            kernel32.GlobalFree(h)
            raise OSError("SetClipboardData failed")
    finally:
        user32.CloseClipboard()


def _send_ctrl_v() -> None:
    import ctypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    VK_CONTROL = 0x11
    VK_V = 0x56
    KEYEVENTF_KEYUP = 0x0002
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_V, 0, 0, 0)
    user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def _type_unicode(text: str) -> None:
    """Type Unicode text via SendInput (KEYEVENTF_UNICODE)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    INPUT_KEYBOARD = 1
    KEYEVENTF_UNICODE = 0x0004
    KEYEVENTF_KEYUP = 0x0002

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class INPUT(ctypes.Structure):
        class _I(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        _anonymous_ = ("i",)
        _fields_ = [("type", wintypes.DWORD), ("i", _I)]

    extra = ctypes.pointer(ctypes.c_ulong(0))
    for ch in text:
        code = ord(ch)
        if code == 0x0A:  # newline → Enter
            VK_RETURN = 0x0D
            for flags in (0, KEYEVENTF_KEYUP):
                inp = INPUT(type=INPUT_KEYBOARD)
                inp.ki = KEYBDINPUT(VK_RETURN, 0, flags, 0, extra)
                user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
            continue
        if code == 0x09:  # tab
            VK_TAB = 0x09
            for flags in (0, KEYEVENTF_KEYUP):
                inp = INPUT(type=INPUT_KEYBOARD)
                inp.ki = KEYBDINPUT(VK_TAB, 0, flags, 0, extra)
                user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
            continue
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.ki = KEYBDINPUT(0, code if code <= 0xFFFF else 0xFFFD, flags, 0, extra)
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


# Hard ceiling so a mistaken LLM dump cannot flood the OS input queue.
_TYPE_TEXT_MAX_CHARS = 8000


def inject_text(
    text: str,
    *,
    method: str = "paste",
    confirm: bool = False,
) -> Dict[str, Any]:
    """Inject text into the currently focused window.

    * method ``paste`` (default): clipboard + Ctrl+V (best for most apps)
    * method ``type``: Unicode keystrokes (avoids overwriting clipboard)

    Blocks obvious password/login windows unless confirm=True.
    """
    if not IS_WINDOWS:
        return {"success": False, "error": "Windows only"}
    if text is None or not str(text):
        return {"success": False, "error": "text is empty"}
    payload = str(text)
    if len(payload) > _TYPE_TEXT_MAX_CHARS:
        return {
            "success": False,
            "error": f"text too long ({len(payload)} chars; max {_TYPE_TEXT_MAX_CHARS})",
        }

    title = get_foreground_window_title()
    if _looks_like_password_field(title) and not confirm:
        return {
            "success": False,
            "error": "confirmation_required",
            "message": (
                f"Focused window looks like a login/password UI ({title!r}). "
                "Ask the user to confirm, then call again with confirm=true."
            ),
            "foreground_title": title,
        }

    mode = (method or "paste").strip().lower()
    if mode not in ("paste", "type", "auto"):
        return {"success": False, "error": f"Unknown method '{method}' (use paste|type)"}
    if mode == "auto":
        mode = "paste" if len(payload) > 40 else "type"

    try:
        if mode == "paste":
            _set_clipboard_text(payload)
            _send_ctrl_v()
        else:
            _type_unicode(payload)
        return {
            "success": True,
            "method": mode,
            "chars": len(payload),
            "foreground_title": title,
        }
    except Exception as e:
        return {"success": False, "error": str(e), "foreground_title": title}


def lock_workstation() -> Dict[str, Any]:
    """Lock the Windows session (Win+L equivalent)."""
    if not IS_WINDOWS:
        return {"success": False, "error": "Windows only"}
    try:
        import ctypes

        ok = bool(ctypes.windll.user32.LockWorkStation())  # type: ignore[attr-defined]
        return {"success": ok, "action": "lock"}
    except Exception as e:
        return {"success": False, "error": str(e)}


_SECURITY_TITLE_NEEDLES = (
    "user account control",
    "windows security",
    "credential security support provider",
    "do you want to allow this app",
    "do you want to allow this app to make changes",
    "smartscreen",
    "windows firewall",
    "firewall notification",
    "administrator: ",
)


def detect_system_security_prompt() -> Dict[str, Any]:
    """Best-effort detect UAC / Windows Security / firewall confirmation dialogs.

    Note: classic UAC often uses the secure desktop; it may not be visible to
    normal processes. We still scan top-level window titles.
    """
    if not IS_WINDOWS:
        return {"present": False, "windows": []}
    found = []
    try:
        for w in list_windows(max_count=60):
            title = (w.get("title") or "").strip()
            low = title.lower()
            if any(n in low for n in _SECURITY_TITLE_NEEDLES):
                found.append({"title": title, "hwnd": w.get("hwnd")})
    except Exception as e:
        return {"present": False, "error": str(e), "windows": []}
    return {
        "present": bool(found),
        "windows": found,
        "user_action": (
            "Approve or deny the on-screen Windows security prompt yourself. "
            "Jarvis cannot click UAC or elevated security dialogs."
            if found
            else None
        ),
    }


def spoken_system_prompt_notice(extra: str = "") -> str:
    det = detect_system_security_prompt()
    if det.get("present"):
        titles = ", ".join(w.get("title", "") for w in det.get("windows") or [])[:200]
        base = (
            f"Windows is showing a security prompt ({titles}). "
            "Please approve or deny it on your screen. I cannot approve it for you."
        )
    else:
        base = (
            "If Windows shows a User Account Control or security prompt, "
            "please approve or deny it on your screen. I cannot click that for you."
        )
    return (base + " " + extra).strip() if extra else base

