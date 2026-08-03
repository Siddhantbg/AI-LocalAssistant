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
