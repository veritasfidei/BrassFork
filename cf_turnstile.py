import asyncio
import inspect
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

import nodriver
import nodriver.cdp as cdp

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def find_browsers():
    """Return the Playwright Chromium shipped beside the application, or fall back to system browsers during dev."""
    app_dir = (
        os.path.dirname(os.path.abspath(sys.executable))
        if getattr(sys, "frozen", False)
        else os.path.dirname(os.path.abspath(__file__))
    )
    exe = "chrome.exe" if sys.platform == "win32" else "chrome"
    found = []
    try:
        from chromium_updater import get_managed_chromium_exe
        managed_path = get_managed_chromium_exe()
        if managed_path and os.path.isfile(managed_path):
            found.append(managed_path)
    except Exception:
        pass
    browser_path = os.path.join(app_dir, "playwright-chromium", exe)
    if os.path.isfile(browser_path) and browser_path not in found:
        found.append(browser_path)
    
    # Local Playwright Chromium is the second choice during development.
    la = os.environ.get("LOCALAPPDATA", "")
    pf = os.environ.get("PROGRAMFILES", "")
    pf86 = os.environ.get("PROGRAMFILES(X86)", "")
    
    pw_roots = [
        (os.path.join(la, "ms-playwright"), "chrome-win64", "chrome.exe"),
        # Newer Playwright (Chrome for Testing builds) uses chrome-linux64 / chrome-linux-arm64;
        # older releases used chrome-linux.
        *((os.path.expanduser("~/.cache/ms-playwright"), sub, "chrome")
          for sub in ("chrome-linux64", "chrome-linux-arm64", "chrome-linux")),
    ]
    for pw_root, pw_sub, pw_exe in pw_roots:
        if not os.path.isdir(pw_root):
            continue
        for entry in sorted(os.listdir(pw_root), reverse=True):
            if entry.startswith("chromium-") and not entry.startswith("chromium_headless"):
                dev_path = os.path.join(pw_root, entry, pw_sub, pw_exe)
                if os.path.isfile(dev_path):
                    found.append(dev_path)

    # System browser fallbacks
    system_paths = [
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(la, "Google", "Chrome", "Application", "chrome.exe"),
        shutil.which("chrome"),
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(la, "Microsoft", "Edge", "Application", "msedge.exe"),
        shutil.which("msedge"),
        *(shutil.which(name) for name in (
            "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
            "brave-browser", "microsoft-edge", "microsoft-edge-stable",
        )),
        "/snap/bin/chromium",
    ]
    
    for path in system_paths:
        if path and os.path.isfile(path) and path not in found:
            found.append(path)
            
    return found


def _clear_crash_state(profile_dir):
    """Reset Chromium's crash flag so the 'didn't shut down correctly' bubble never appears."""
    prefs_path = os.path.join(profile_dir, "Default", "Preferences")
    if not os.path.isfile(prefs_path):
        return
    try:
        with open(prefs_path, "r", encoding="utf-8") as fh:
            prefs = json.load(fh)
        if isinstance(prefs, dict):
            profile = prefs.setdefault("profile", {})
            if isinstance(profile, dict):
                profile["exited_cleanly"] = True
                profile["exit_type"] = "Normal"
            with open(prefs_path, "w", encoding="utf-8") as fh:
                json.dump(prefs, fh)
    except Exception:
        pass


def _kill_profile_chromium(profile_dir):
    """Terminate ONLY Chromium processes bound to BrassFork's temp profile.

    Never touches the user's personal Chrome/Edge browsers. Prevents multiple
    orphaned Chromium windows from piling up in the taskbar.
    """
    # Child Chromium processes are bound to _Win32BrowserJob and terminated via the job
    # handle or direct tracked PIDs rather than spawning a hidden PowerShell WMI sweep.
    _ = profile_dir
    return


def _win32_query_process_exe(pid: int) -> str:
    """Return normalized executable path for a PID using QueryFullProcessImageNameW."""
    if sys.platform != "win32" or not pid:
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        ]
        k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        proc = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not proc:
            return ""
        try:
            buf_len = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(buf_len.value)
            if k32.QueryFullProcessImageNameW(proc, 0, buf, ctypes.byref(buf_len)):
                return os.path.normcase(os.path.abspath(buf.value))
        finally:
            k32.CloseHandle(proc)
    except Exception:
        pass
    return ""


def _win32_taskbar_list_set_visible(hwnds, visible: bool) -> None:
    """Remove or restore Windows taskbar buttons via ITaskbarList::DeleteTab / AddTab."""
    if sys.platform != "win32" or not hwnds:
        return
    try:
        import ctypes
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        CLSID_TaskbarList = _GUID(
            0x56FDF344, 0xFD6D, 0x11D0,
            (ctypes.c_ubyte * 8)(0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90),
        )
        IID_ITaskbarList = _GUID(
            0x56FDF342, 0xFD6D, 0x11D0,
            (ctypes.c_ubyte * 8)(0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90),
        )
        CLSCTX_INPROC_SERVER = 1

        ole32 = ctypes.windll.ole32
        ole32.CoInitialize.argtypes = [ctypes.c_void_p]
        ole32.CoInitialize.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None
        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(_GUID), ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p),
        ]
        ole32.CoCreateInstance.restype = ctypes.c_long

        hr_init = ole32.CoInitialize(None)
        co_inited = hr_init in (0, 1)  # S_OK or S_FALSE
        obj_ptr = ctypes.c_void_p()
        try:
            hr = ole32.CoCreateInstance(
                ctypes.byref(CLSID_TaskbarList), None, CLSCTX_INPROC_SERVER,
                ctypes.byref(IID_ITaskbarList), ctypes.byref(obj_ptr),
            )
            if hr != 0 or not obj_ptr.value:
                return
            vtbl = ctypes.cast(
                ctypes.cast(obj_ptr, ctypes.POINTER(ctypes.c_void_p)).contents,
                ctypes.POINTER(ctypes.c_void_p),
            )
            ReleaseFn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
            HrInitFn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
            TabFn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND)
            try:
                HrInitFn(vtbl[3])(obj_ptr)
                tab_op = TabFn(vtbl[4] if visible else vtbl[5])  # AddTab=4, DeleteTab=5
                for hwnd in hwnds:
                    tab_op(obj_ptr, hwnd)
            finally:
                ReleaseFn(vtbl[2])(obj_ptr)
        finally:
            if co_inited:
                ole32.CoUninitialize()
    except Exception:
        pass


def _is_dedicated_chromium_exe(exe_path: str) -> bool:
    low = (exe_path or "").lower()
    return ("playwright-chromium" in low) or ("ms-playwright" in low)


def _set_taskbar_hidden_win32(hidden=True, target_pids=None, target_exe_path=None):
    """Hide/restore BrassFork's Chromium window from the Windows taskbar.

    Uses WS_EX_TOOLWINDOW + SWP_FRAMECHANGED + ITaskbarList::DeleteTab so Chromium
    stays rendered at full speed off-screen while showing zero taskbar icons.
    Matches strictly by owning PID, or by exact executable path when using BrassFork's
    dedicated playwright-chromium binary (never touching personal Chrome/Edge).
    Returns True if at least one matching Chromium window was processed.
    """
    if sys.platform != "win32":
        return False
    pid_filter = {int(p) for p in (target_pids or ()) if p}
    norm_exe = (
        os.path.normcase(os.path.abspath(target_exe_path))
        if target_exe_path and _is_dedicated_chromium_exe(target_exe_path)
        else ""
    )
    matched_hwnds = []
    pid_exe_cache = {}
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        GWL_EXSTYLE = -20
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_TOOLWINDOW = 0x00000080
        SWP_NOSIZE = 0x0001
        SWP_NOMOVE = 0x0002
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020
        SWP_FLAGS = SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = wintypes.LONG
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
        user32.SetWindowLongW.restype = wintypes.LONG
        user32.SetWindowPos.argtypes = [
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL

        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        class_buf = ctypes.create_unicode_buffer(64)

        def _cb(hwnd, _lparam):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                user32.GetClassNameW(hwnd, class_buf, 64)
                if class_buf.value != "Chrome_WidgetWin_1":
                    return True
                owner_pid_dw = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_pid_dw))
                owner_pid = int(owner_pid_dw.value)
                matched = False
                if pid_filter and owner_pid in pid_filter:
                    matched = True
                elif norm_exe and owner_pid:
                    exe = pid_exe_cache.get(owner_pid)
                    if exe is None:
                        exe = _win32_query_process_exe(owner_pid)
                        pid_exe_cache[owner_pid] = exe
                    if exe == norm_exe:
                        matched = True
                elif not pid_filter and not norm_exe and hidden:
                    rect = RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                        if rect.left <= -5000 or rect.top <= -5000:
                            matched = True
                if not matched:
                    return True
                matched_hwnds.append(hwnd)
                ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                if hidden:
                    new_ex = (ex | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
                else:
                    new_ex = (ex | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
                if new_ex != ex:
                    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_ex)
                    user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_FLAGS)
            except Exception:
                pass
            return True

        user32.EnumWindows(EnumWindowsProc(_cb), 0)
        if matched_hwnds:
            _win32_taskbar_list_set_visible(matched_hwnds, visible=not hidden)
    except Exception:
        pass
    return bool(matched_hwnds)

class _Win32BrowserJob:
    """Win32 Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE so BrassFork's
    Chromium process tree vanishes instantaneously on exit or crash without ever
    touching the user's personal Chrome/Edge browsers."""

    def __init__(self):
        self._lock = threading.Lock()
        self._handle = None
        if sys.platform == "win32":
            self._handle = self._create_job()

    @staticmethod
    def _create_job():
        if sys.platform != "win32":
            return None
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.windll.kernel32
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            job = k32.CreateJobObjectW(None, None)
            if not job:
                return None

            class _IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
                )]

            class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", _IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
            JobObjectExtendedLimitInformation = 9
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            k32.SetInformationJobObject.argtypes = [
                wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
            ]
            k32.SetInformationJobObject.restype = wintypes.BOOL
            k32.SetInformationJobObject(
                job, JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info)
            )
            return job
        except Exception:
            return None

    def assign_pid(self, pid: int) -> bool:
        if sys.platform != "win32" or not pid:
            return False
        with self._lock:
            if not self._handle:
                self._handle = self._create_job()
            job = self._handle
        if not job:
            return False
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.windll.kernel32
            PROCESS_SET_QUOTA = 0x0100
            PROCESS_TERMINATE = 0x0001
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k32.AssignProcessToJobObject.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL
            proc = k32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, int(pid))
            if not proc:
                return False
            try:
                return bool(k32.AssignProcessToJobObject(job, proc))
            finally:
                k32.CloseHandle(proc)
        except Exception:
            return False

    def terminate_all(self) -> None:
        if sys.platform != "win32":
            return
        with self._lock:
            job = self._handle
            self._handle = None
        if not job:
            return
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.windll.kernel32
            k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k32.TerminateJobObject.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL
            k32.TerminateJobObject(job, 0)
            k32.CloseHandle(job)
        except Exception:
            pass


def _terminate_pid_tree_fast(pid: int, wait: bool = False) -> None:
    """Terminate a Chromium PID and its child processes immediately without PowerShell."""
    if not pid:
        return
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.windll.kernel32
            PROCESS_TERMINATE = 0x0001
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k32.TerminateProcess.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL
            proc = k32.OpenProcess(PROCESS_TERMINATE, False, int(pid))
            if proc:
                try:
                    k32.TerminateProcess(proc, 1)
                finally:
                    k32.CloseHandle(proc)
        except Exception:
            pass
        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            cmd = ["taskkill", "/F", "/T", "/PID", str(int(pid))]
            if wait:
                subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2.0,
                    creationflags=creationflags,
                )
            else:
                subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
        except Exception:
            pass
    else:
        try:
            os.kill(int(pid), 9)
        except Exception:
            pass


class SolverAborted(Exception):
    """Raised when a single task is paused or cancelled during CAPTCHA resolution."""


class TurnstileSolver:
    MAX_ATTEMPTS = 2
    # Extra time the user gets once the window is shown for a check that
    # didn't pass on its own (an interactive "Verify you are human").
    USER_SOLVE_TIME = 90

    def __init__(self, profile_dir=None, timeout=10, show_window=False):
        self.TOKEN_TIMEOUT = timeout
        # Off-screen by default. Not minimized: Chrome treats a minimized page
        # as hidden and stops rendering it, which Turnstile can stall on. Takes
        # effect the next time the browser starts.
        self.show_window = show_window
        self._notify = None      # per resolution: notify(waiting_for_user: bool)
        self._revealed = False   # window currently shown for the user
        self._profile_dir = profile_dir or os.path.join(
            tempfile.gettempdir(), "silverspoon_browser_profile"
        )
        self._loop = None
        self._loop_thread = None
        self._browser = None
        self._tab = None
        self._browser_lock = None
        self._user_agent = None
        self._cookies = None
        self._stop_requested = False
        self._init_lock = threading.Lock()
        self._pid_lock = threading.Lock()
        self._active_pids = set()
        self._browser_exe_path = None
        self._temp_profile_dir = None
        self._win32_job = _Win32BrowserJob()
        self._idle_close_task = None

    def _ensure_loop(self):
        with self._init_lock:
            if self._loop is not None:
                return
            ready = threading.Event()
    
            def _run_loop():
                self._loop = asyncio.new_event_loop()
                asyncio.set_event_loop(self._loop)
                self._browser_lock = asyncio.Lock()
                ready.set()
                self._loop.run_forever()
    
            self._loop_thread = threading.Thread(
                target=_run_loop, name="TurnstileSolver-AsyncLoop", daemon=True
            )
            self._loop_thread.start()
            ready.wait(timeout=5)

    def _submit(self, coro):
        self._ensure_loop()
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result()

    def _is_aborted(self, should_stop=None) -> bool:
        if self._stop_requested:
            return True
        if should_stop is not None:
            try:
                return bool(should_stop())
            except Exception:
                return False
        return False

    def _check_aborted(self, should_stop=None) -> None:
        if self._is_aborted(should_stop):
            raise SolverAborted("Task paused or cancelled during CAPTCHA resolution.")

    async def _sleep_interruptible(self, seconds: float, should_stop=None, step: float = 0.25) -> None:
        remaining = float(seconds)
        while remaining > 0:
            self._check_aborted(should_stop)
            chunk = min(step, remaining)
            await asyncio.sleep(chunk)
            remaining -= chunk
        self._check_aborted(should_stop)

    def _extract_browser_pid(self, browser):
        """Extract the Chromium OS process ID across nodriver versions."""
        if browser is None:
            return None
        pid = getattr(browser, "_process_pid", None)
        if pid:
            return int(pid)
        proc = getattr(browser, "_process", None)
        if proc is not None and getattr(proc, "pid", None):
            return int(proc.pid)
        return None

    def _tracked_pids_snapshot(self):
        with self._pid_lock:
            return set(self._active_pids)

    async def _hide_taskbar_if_needed(self, timeout=2.0):
        """Poll briefly until BrassFork's off-screen Chromium window is hidden from the taskbar."""
        if sys.platform != "win32" or self.show_window or self._revealed:
            return False
        pids = self._tracked_pids_snapshot()
        exe_path = getattr(self, "_browser_exe_path", None)
        deadline = time.monotonic() + max(0.05, float(timeout))
        hid = False
        while time.monotonic() < deadline:
            if self._revealed or self.show_window or self._browser is None:
                return hid
            if _set_taskbar_hidden_win32(True, target_pids=pids, target_exe_path=exe_path):
                hid = True
                # One follow-up pass in case Chromium re-applies styles while mapping the initial tab
                await asyncio.sleep(0.15)
                if not self._revealed and not self.show_window and self._browser is not None:
                    _set_taskbar_hidden_win32(True, target_pids=pids, target_exe_path=exe_path)
                return True
            await asyncio.sleep(0.05)
        return hid

    def _force_kill_browser_tree(self, browser, pid, saved_proc=None):
        """Ensure the entire Chromium process tree is terminated (no zombie windows)."""
        for proc in (saved_proc, getattr(browser, "_process", None)):
            if proc is not None:
                try:
                    if getattr(proc, "returncode", None) is None:
                        proc.kill()
                except Exception:
                    pass
        try:
            self._win32_job.terminate_all()
        except Exception:
            pass
        with self._pid_lock:
            pids_to_kill = set(self._active_pids)
            self._active_pids.clear()
        if pid:
            pids_to_kill.add(int(pid))
        for p in pids_to_kill:
            _terminate_pid_tree_fast(p, wait=True)
        _kill_profile_chromium(self._profile_dir)

    def _is_profile_locked(self, profile_dir):
        for name in ("SingletonLock", "lockfile"):
            path = os.path.join(profile_dir, name)
            if os.path.exists(path) or os.path.islink(path):
                try:
                    os.remove(path)
                except OSError:
                    return True
        return False

    async def _wait_profile_unlocked(self, timeout=1.5, profile_dir=None):
        """Wait briefly for Chromium's profile lockfile to clear before relaunching."""
        target_dir = profile_dir or self._profile_dir
        deadline = time.monotonic() + max(0.0, float(timeout))
        while time.monotonic() < deadline:
            if not self._is_profile_locked(target_dir):
                return True
            await asyncio.sleep(0.1)
        return not self._is_profile_locked(target_dir)

    def _cleanup_temp_profile_dir(self):
        tmp_dir = getattr(self, "_temp_profile_dir", None)
        self._temp_profile_dir = None
        if tmp_dir and os.path.isdir(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)

    async def _close_browser(self):
        browser = self._browser
        self._browser = None
        self._tab = None
        pid = self._extract_browser_pid(browser)
        # Capture _process before browser.stop() because nodriver clears it synchronously.
        saved_proc = getattr(browser, "_process", None) if browser is not None else None
        if browser is not None:
            try:
                logger.info("TurnstileSolver: stopping browser (pid=%s)", pid)
                result = browser.stop()
                if inspect.isawaitable(result):
                    await asyncio.wait_for(result, timeout=2.0)
                await asyncio.sleep(0.25)
            except Exception as e:
                logger.error("TurnstileSolver: error stopping browser gracefully: %s", e)
        if browser is not None or pid or self._tracked_pids_snapshot():
            self._force_kill_browser_tree(browser, pid, saved_proc=saved_proc)
            await self._wait_profile_unlocked(timeout=1.5)
        self._cleanup_temp_profile_dir()

    async def _ensure_browser(self):
        if self._browser is not None:
            return
        candidates = find_browsers()
        if not candidates:
            raise RuntimeError(
                "Bundled Playwright Chromium was not found. Reinstall "
                "SilverSpoon and keep the playwright-chromium folder beside the executable."
            )
        os.makedirs(self._profile_dir, exist_ok=True)
        _kill_profile_chromium(self._profile_dir)
        active_profile = self._profile_dir
        if not await self._wait_profile_unlocked(timeout=0.5, profile_dir=self._profile_dir):
            # Another process still holds the shared profile lock; use an isolated temp
            # profile instead of triggering Chrome's single-instance New Tab window handoff.
            self._cleanup_temp_profile_dir()
            self._temp_profile_dir = tempfile.mkdtemp(prefix="brassfork_cf_")
            active_profile = self._temp_profile_dir
            logger.warning("TurnstileSolver: profile locked; using isolated profile %s", active_profile)
        _clear_crash_state(active_profile)

        last_err = None
        started_browser = None
        started_pid = None
        started_proc = None
        started_exe = None
        for bp in candidates:
            try:
                logger.info("TurnstileSolver: starting browser %s", bp)
                started_browser = await nodriver.start(
                    headless=False,
                    browser_executable_path=bp,
                    user_data_dir=active_profile,
                    sandbox=False,
                    browser_args=[
                        "--no-first-run",
                        "--no-default-browser-check",
                        "--disable-restore-session-state",
                        "--hide-crash-restore-bubble",
                        "--disable-session-crashed-bubble",
                        "--noerrdialogs",
                        "--window-size=500,550",
                        "--window-position=50,50" if self.show_window
                        else "--window-position=-32000,-32000",
                        # Keep timers and rendering at full speed while the
                        # window is off-screen or covered by other windows.
                        "--disable-backgrounding-occluded-windows",
                        "--disable-renderer-backgrounding",
                        "--disable-background-timer-throttling",
                    ],
                )
                started_pid = self._extract_browser_pid(started_browser)
                started_proc = getattr(started_browser, "_process", None)
                started_exe = os.path.normcase(os.path.abspath(bp))
                break
            except Exception as e:
                last_err = e
                logger.warning("TurnstileSolver: %s failed to start: %s", bp, e)
                started_browser = None

        if started_browser is None:
            self._cleanup_temp_profile_dir()
            raise RuntimeError(f"No candidate browser could start. Last error: {last_err}")

        # Phase B: bind process tracking immediately and never leak the browser on setup failure.
        self._browser = started_browser
        self._browser_exe_path = started_exe
        if started_pid:
            with self._pid_lock:
                self._active_pids.add(started_pid)
            self._win32_job.assign_pid(started_pid)
        try:
            self._tab = await self._browser.get("about:blank")
            await self._tab.send(cdp.page.add_script_to_evaluate_on_new_document(
                """(() => {
                    Object.defineProperty(window, 'open', {
                        configurable: true, writable: false, value: () => null,
                    });
                    const blockBlank = e => {
                        const el = e.target?.closest?.('a[target="_blank"], form[target="_blank"]');
                        if (el) { el.target = '_self'; e.preventDefault(); }
                    };
                    document.addEventListener('click', blockBlank, true);
                    document.addEventListener('auxclick', blockBlank, true);
                    const origAnchorClick = HTMLAnchorElement.prototype.click;
                    HTMLAnchorElement.prototype.click = function () {
                        if (this.target === '_blank') this.target = '_self';
                        return origAnchorClick.call(this);
                    };
                    const origFormSubmit = HTMLFormElement.prototype.submit;
                    HTMLFormElement.prototype.submit = function () {
                        if (this.target === '_blank') this.target = '_self';
                        return origFormSubmit.call(this);
                    };
                    new MutationObserver(records => {
                        for (const r of records)
                            for (const n of r.addedNodes)
                                if (n.nodeType === 1 && n.getAttribute?.('target') === '_blank')
                                    n.setAttribute('target', '_self');
                    }).observe(document, {childList: true, subtree: true});
                })();"""
            ))
            if not self.show_window:
                await self._hide_taskbar_if_needed(timeout=2.0)
            logger.info("TurnstileSolver: browser ready, popup creation blocked")
        except Exception as e:
            logger.error("TurnstileSolver: browser setup failed after launch: %s", e)
            self._browser = None
            self._tab = None
            try:
                res = started_browser.stop()
                if inspect.isawaitable(res):
                    await asyncio.wait_for(res, timeout=1.5)
            except Exception:
                pass
            self._force_kill_browser_tree(started_browser, started_pid, saved_proc=started_proc)
            await self._wait_profile_unlocked(timeout=1.5, profile_dir=active_profile)
            self._cleanup_temp_profile_dir()
            raise

    async def _navigate(self, link, referrer=None):
        if self._tab is None:
            logger.info("TurnstileSolver: retained tab missing; recreating")
            try:
                self._tab = await self._browser.get("about:blank")
            except Exception:
                raise RuntimeError("Failed to create new tab in browser.")

        tab = self._tab
        targets_before = len(self._browser.targets)
        logger.info(
            "TurnstileSolver: navigating tab to %s; targets_before=%s", link, targets_before,
        )
        try:
            if referrer:
                # Same as following a link on the referrer's page.
                await asyncio.wait_for(tab.send(cdp.page.navigate(url=link, referrer=referrer)), timeout=15.0)
            else:
                await asyncio.wait_for(tab.get(link), timeout=15.0)
            await asyncio.sleep(2)
        except Exception as e:
            logger.warning("TurnstileSolver: navigation timed out or failed (%s). Tab is likely dead.", e)
            self._tab = None
            raise RuntimeError("Tab navigation failed/hung.")

        await self._browser.update_targets()
        logger.info(
            "TurnstileSolver: navigation settled; targets=%s (delta=%+d)",
            len(self._browser.targets), len(self._browser.targets) - targets_before,
        )

        try:
            page_url = await asyncio.wait_for(
                tab.evaluate("JSON.stringify(location.href)", return_by_value=True),
                timeout=5.0
            )
            page_url = json.loads(page_url) if isinstance(page_url, str) else str(page_url)
        except Exception:
            page_url = ""

        # bzzhr.to may send the browser to the uploader's site (e.g. steamrip.com);
        # _resolve_bzzhr_async handles that, so it isn't a hijack there.
        if not (page_url.startswith("https://fuckingfast.co/") or "datanodes.to" in page_url
                or "bzzhr.to" in page_url or ("bzzhr.to" in link and page_url.startswith("http"))):
            logger.warning("TurnstileSolver: unexpected URL after navigation: %s; tab might be hijacked or blank.", page_url)
            self._tab = None
            raise RuntimeError("Tab hijacked or failed to load correct URL.")
            
        if not self.show_window and not self._revealed and sys.platform == "win32":
            _set_taskbar_hidden_win32(True, target_pids=self._tracked_pids_snapshot(), target_exe_path=getattr(self, '_browser_exe_path', None))
        logger.info("TurnstileSolver: page loaded: %s", page_url)
        return tab

    async def _close_extra_targets(self):
        """Close any stray popup tabs/windows beyond our single retained tab."""
        if not self._browser:
            return
        try:
            await self._browser.update_targets()
            for target in list(self._browser.targets):
                if target is self._tab:
                    continue
                if getattr(target, "type_", "") == "page":
                    try:
                        await target.close()
                    except Exception:
                        pass
        except Exception:
            pass

    def _cancel_idle_close(self):
        if self._idle_close_task is not None and not self._idle_close_task.done():
            self._idle_close_task.cancel()
        self._idle_close_task = None

    def _schedule_idle_close(self, delay=15.0):
        self._cancel_idle_close()
        async def _delayed():
            try:
                await asyncio.sleep(delay)
                async with self._browser_lock:
                    if self._browser is not None:
                        logger.info("TurnstileSolver: closing idle browser after %.0fs", delay)
                        await self._close_browser()
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        self._idle_close_task = asyncio.ensure_future(_delayed())

    async def _ask_user(self, tab):
        """Bring the (normally off-screen) window in front of the user so they
        can complete a check that didn't pass on its own."""
        if self._revealed:
            return
        self._revealed = True
        logger.warning("TurnstileSolver: check didn't pass on its own; showing the window for the user")
        try:
            if not self.show_window:
                await tab.set_window_state(left=50, top=50, width=500, height=550, state="normal")
                _set_taskbar_hidden_win32(False, target_pids=self._tracked_pids_snapshot(), target_exe_path=getattr(self, '_browser_exe_path', None))
            await tab.bring_to_front()
        except Exception as e:
            logger.warning("TurnstileSolver: could not show the window: %s", e)
        if self._notify:
            self._notify(True)

    async def _user_done(self, tab):
        """Send the window back off-screen once the check has passed."""
        if not self._revealed:
            return
        self._revealed = False
        try:
            if not self.show_window:
                await tab.set_window_state(left=-32000, top=-32000, width=500, height=550, state="normal")
                await self._hide_taskbar_if_needed(timeout=1.0)
        except Exception as e:
            logger.warning("TurnstileSolver: could not hide the window: %s", e)
        if self._notify:
            self._notify(False)

    async def _resolve_fuckingfast_async(self, link, tab, should_stop=None):
        self._check_aborted(should_stop)
        file_id = link.split("/")[-1].split("#")[0]
        challenge_state = await tab.evaluate(
            "JSON.stringify({token:window.turnstileToken||"
            "document.querySelector('[name=\"cf-turnstile-response\"]')?.value||'',"
            "hasWidget:!!(document.querySelector('.cf-turnstile')||"
            "document.querySelector('[name=\"cf-turnstile-response\"]')||"
            "document.querySelector('iframe[src*=\"turnstile\"]'))})",
            return_by_value=True,
        )
        try:
            challenge_state = json.loads(challenge_state) if isinstance(challenge_state, str) else {}
        except (TypeError, ValueError):
            challenge_state = {}

        token = challenge_state.get("token", "")
        has_widget = bool(challenge_state.get("hasWidget"))
        logger.info("TurnstileSolver (FuckingFast): has_widget=%s token_present=%s", has_widget, bool(len(token) > 20))

        if has_widget and len(token) <= 20:
            for attempt in range(self.MAX_ATTEMPTS):
                last = attempt == self.MAX_ATTEMPTS - 1
                # The last attempt runs with the window shown, so it also gets
                # time for the user to click an interactive check.
                wait = self.TOKEN_TIMEOUT + (self.USER_SOLVE_TIME if last else 0)
                for i in range(wait):
                    self._check_aborted(should_stop)
                    try:
                        raw = await asyncio.wait_for(tab.evaluate(
                            "JSON.stringify(window.turnstileToken || "
                            "document.querySelector('[name=\"cf-turnstile-response\"]')?.value || null)",
                            return_by_value=True,
                        ), timeout=2.0)
                    except Exception:
                        raw = None
                        
                    if isinstance(raw, str):
                        try:
                            token = json.loads(raw)
                        except (TypeError, ValueError):
                            token = None
                        if isinstance(token, str) and len(token) > 20:
                            logger.info("TurnstileSolver (FuckingFast): token received after %ss", i + 1)
                            break
                    if i % 5 == 0:
                        logger.info("TurnstileSolver (FuckingFast): waiting for token; attempt=%s elapsed=%ss", attempt + 1, i)
                    await self._sleep_interruptible(1.0, should_stop)
                    
                if isinstance(token, str) and len(token) > 20:
                    break
                    
                if not last:
                    self._check_aborted(should_stop)
                    logger.warning("TurnstileSolver (FuckingFast): no token yet; reloading with the window shown")
                    self._tab = None
                    tab = await self._navigate(link)
                    self._check_aborted(should_stop)
                    await self._ask_user(tab)
                    await self._sleep_interruptible(3.0, should_stop)

            if not isinstance(token, str) or len(token) <= 20:
                waited = self.TOKEN_TIMEOUT * self.MAX_ATTEMPTS + self.USER_SOLVE_TIME
                raise RuntimeError(
                    f"Cloudflare Turnstile was not completed after {waited} seconds. "
                    "Your IP may be flagged, or the check in the browser window wasn't completed."
                )
            await self._user_done(tab)

        fetch_js = (
            "(async()=>{const r=await fetch('/f/" + file_id + "/go',"
            "{method:'POST',headers:{'HX-Request':'true','HX-Target':'',"
            "'HX-Current-URL':'" + link + "','Referer':'" + link + "'},"
            "body:new URLSearchParams({'cf-turnstile-response':window.turnstileToken||"
            "document.querySelector('[name=\"cf-turnstile-response\"]')?.value||''})});"
            "const h=r.headers.get('Hx-Redirect')||r.headers.get('hx-redirect');"
            "const t=await r.text();"
            "return JSON.stringify({status:r.status,hxRedirect:h,"
            "bodyLen:t.length,bodyHead:t.substring(0,200)});})()"
        )

        self._check_aborted(should_stop)
        raw = await tab.evaluate(fetch_js, await_promise=True, return_by_value=True)
        self._check_aborted(should_stop)

        if isinstance(raw, dict):
            result = raw
        elif isinstance(raw, str):
            try:
                result = json.loads(raw)
            except Exception:
                result = json.loads(raw.replace("\\'", "'").replace('\\"', '"'))
        else:
            raise RuntimeError(f"Unexpected fetch result type: {type(raw)}")

        status = result.get("status")
        direct_url = result.get("hxRedirect")
        logger.info(
            "TurnstileSolver (FuckingFast): POST /go status=%s redirect=%s body=%s",
            status, bool(direct_url), result.get("bodyHead", "")[:200],
        )
        if status != 200 or not direct_url:
            raise RuntimeError(
                f"Could not resolve direct link. POST /go returned HTTP {status}. "
                f"Response: {result.get('bodyHead', '')}"
            )
        return direct_url

    #   step 1  "Continue to Download" (#method_free, enabled after a short
    #           "Preparing File" animation) -> form POST op=download1
    #   step 2  Turnstile widget; the button only renders once it passes:
    #           "Free Download" -> countdown ("Ready in Ns") -> "Start Download"
    #           -> fetch POST op=download2 answering JSON {url}
    # Each page load wipes window state, so the fetch hook is (re)installed on
    # every tick. The hook keeps the URL and hands the page an empty reply, so
    # the solver's own browser never starts downloading the file itself.
    _DATANODES_STEP_JS = """
        JSON.stringify((() => {
            if (!window.__dn_hooked) {
                window.__dn_hooked = true;
                window.__dn_direct_url = null;
                const origFetch = window.fetch;
                window.fetch = async function(...args) {
                    const resp = await origFetch.apply(this, args);
                    try {
                        const data = await resp.clone().json();
                        if (data && data.url) {
                            window.__dn_direct_url = decodeURIComponent(data.url);
                            return new Response('{}', {status: 200, headers: {'Content-Type': 'application/json'}});
                        }
                    } catch (e) {}
                    return resp;
                };
            }
            if (window.__dn_direct_url) {
                return {url: window.__dn_direct_url};
            }
            const links = Array.from(document.querySelectorAll('a')).map(a => a.href).filter(h => h && (h.includes('dlproxy') || h.includes('.rar') || (h.includes(':8080') && !h.includes('datanodes.to/app'))));
            if (links.length) {
                return {url: links[0]};
            }
            const hasCaptcha = !!document.querySelector('.cf-turnstile, iframe[src*="turnstile"]');
            const btns = Array.from(document.querySelectorAll('button, input[type="submit"]'));
            for (const b of btns) {
                // First line only: the buttons carry a subtitle ("Standard speed").
                const txt = (b.innerText || b.value || '').trim().split('\\n')[0].trim();
                if (!/^(Continue to Download|Free Download|Start Download)/i.test(txt)) continue;
                // Disabled while "Preparing File" runs; give a click 5 s to take effect.
                if (b.disabled || !b.offsetParent || Date.now() - (+b.dataset.dnClicked || 0) < 5000) {
                    return {waiting: txt, hasCaptcha};
                }
                b.dataset.dnClicked = Date.now();
                b.scrollIntoView({behavior: 'instant', block: 'center'});
                b.click();
                return {clicked: txt, hasCaptcha};
            }
            return {hasCaptcha};
        })())
    """

    async def _resolve_datanodes_async(self, link, tab, should_stop=None):
        self._check_aborted(should_stop)
        direct_url = None

        def on_network_response(event: cdp.network.ResponseReceived):
            nonlocal direct_url
            url = event.response.url
            if any(keyword in url for keyword in ['dlproxy', '/d/', '.rar']) and 'datanodes.to' not in url:
                direct_url = url
                logger.info("TurnstileSolver (DataNodes): captured direct URL via CDP network: %s", direct_url[:60])

        tab.add_handler(cdp.network.ResponseReceived, on_network_response)
        await tab.send(cdp.network.enable())

        logger.info("TurnstileSolver (DataNodes): working through download steps...")
        # Turnstile gets reveal_after seconds to pass on its own, then the window
        # is shown and the user gets USER_SOLVE_TIME more to complete it.
        reveal_after = max(10, self.TOKEN_TIMEOUT)
        captcha_timeout = reveal_after + self.USER_SOLVE_TIME
        # Step 1 animation (~10 s) + Turnstile + countdown (~10 s) + POST;
        # extended below if the user is asked to solve the check.
        deadline = asyncio.get_running_loop().time() + max(30, self.TOKEN_TIMEOUT + 15) + 45
        captcha_since = None
        state = {}
        while not direct_url:
            self._check_aborted(should_stop)
            now = asyncio.get_running_loop().time()
            if now > deadline:
                break
            await self._sleep_interruptible(1.0, should_stop)
            try:
                state = json.loads(await tab.evaluate(self._DATANODES_STEP_JS)) or {}
            except Exception:
                # Mid-navigation (step 1 submits a form); try again next tick.
                continue

            if state.get("url"):
                direct_url = state["url"]
                logger.info("TurnstileSolver (DataNodes): captured direct URL from page state: %s", direct_url[:60])
                break
            if state.get("clicked"):
                logger.info("TurnstileSolver (DataNodes): clicked '%s'", state["clicked"])

            # Turnstile showing with no download button yet means it hasn't passed.
            if state.get("hasCaptcha") and not (state.get("clicked") or state.get("waiting")):
                captcha_since = captcha_since or now
                if now - captcha_since > reveal_after and not self._revealed:
                    await self._ask_user(tab)
                    deadline += self.USER_SOLVE_TIME
                if now - captcha_since > captcha_timeout:
                    raise RuntimeError(
                        f"DataNodes Turnstile was not completed after {captcha_timeout} seconds. "
                        "Your IP may be flagged, or the check in the browser window wasn't completed."
                    )
            else:
                captcha_since = None
                await self._user_done(tab)  # passed (no-op if it was never shown)

        if not direct_url:
            raise RuntimeError(
                "DataNodes did not produce a direct download link "
                f"(last step seen: {state.get('clicked') or state.get('waiting') or 'no download button'}). "
                "The page layout may have changed."
            )

        return direct_url

    # bzzhr.to: the whole site sits behind a Cloudflare "Just a moment..." page;
    # past it, the file page's "Download File" button is an htmx GET
    # (/<code>/download?t=<signed>) answering 204 with an HX-Redirect to the file.
    _BZZHR_STATE_JS = """
        JSON.stringify((() => {
            const btn = document.querySelector('a.download-btn[hx-get]');
            return {
                origin: location.origin,
                href: btn ? btn.getAttribute('hx-get') : null,
                challenge: !btn && (/just a moment/i.test(document.title)
                    || !!document.querySelector('iframe[src*="challenges.cloudflare.com"], [name="cf-turnstile-response"]')),
            };
        })())
    """

    async def _resolve_bzzhr_async(self, link, tab, should_stop=None):
        self._check_aborted(should_stop)
        # Cloudflare gets reveal_after seconds to clear on its own, then the
        # window is shown and the user gets USER_SOLVE_TIME more.
        reveal_after = max(10, self.TOKEN_TIMEOUT)
        challenge_timeout = reveal_after + self.USER_SOLVE_TIME
        loop = asyncio.get_running_loop()
        start = loop.time()
        challenge_since = None
        href = None
        partner = None
        parsed = urllib.parse.urlparse(link)
        link_origin = f"{parsed.scheme}://{parsed.netloc}"
        while href is None:
            self._check_aborted(should_stop)
            await self._sleep_interruptible(1.0, should_stop)
            now = loop.time()
            try:
                state = json.loads(await tab.evaluate(self._BZZHR_STATE_JS)) or {}
            except Exception:
                continue  # mid-navigation (the challenge reloads the page)
            if state.get("href"):
                href = state["href"]
                break
            if state.get("origin") and state["origin"] != link_origin:
                # bzzhr only serves a partner's upload to visitors coming from
                # the partner's site; anyone else is sent there (seen: SteamRIP
                # files -> steamrip.com). Come back the way a click on that site
                # would, with it as the referrer.
                if partner:
                    raise RuntimeError(
                        f"bzzhr.to keeps sending the browser to {state.get('origin')} instead of the file page.")
                partner = state["origin"] + "/"
                logger.info("TurnstileSolver (bzzhr): sent to %s; reopening the link with it as referrer", partner)
                tab = await self._navigate(link, referrer=partner)
                start, challenge_since = loop.time(), None
                continue
            if state.get("challenge"):
                challenge_since = challenge_since or now
                if now - challenge_since > reveal_after and not self._revealed:
                    await self._ask_user(tab)
                if now - challenge_since > challenge_timeout:
                    raise RuntimeError(
                        f"bzzhr.to's Cloudflare check was not completed after {challenge_timeout} seconds. "
                        "Your IP may be flagged, or the check in the browser window wasn't completed.")
            elif now - start > 30:
                raise RuntimeError(
                    "The bzzhr.to page has no download button. The file may have been removed, "
                    "or the page layout changed.")
        await self._user_done(tab)
        self._check_aborted(should_stop)
        logger.info("TurnstileSolver (bzzhr): page ready; requesting download link")

        raw = await tab.evaluate(
            "(async () => { const r = await fetch(" + json.dumps(href) + ", {headers: "
            "{'HX-Request': 'true', 'HX-Current-URL': location.href}, redirect: 'manual'});"
            " return JSON.stringify({status: r.status, hx: r.headers.get('HX-Redirect')}); })()",
            await_promise=True, return_by_value=True,
        )
        result = json.loads(raw) if isinstance(raw, str) else (raw or {})
        if not result.get("hx"):
            raise RuntimeError(
                f"bzzhr.to didn't return a download link (HTTP {result.get('status')}). "
                "The link may have expired or the file is unavailable.")
        return urllib.parse.urljoin(link, result["hx"])

    async def _resolve_single_attempt_locked(self, link, notify=None, should_stop=None):
        """Run one resolution attempt while the caller already holds self._browser_lock."""
        self._check_aborted(should_stop)
        self._cancel_idle_close()
        self._notify, self._revealed = notify, False
        reusing_warm_browser = self._browser is not None
        if reusing_warm_browser:
            await self._sleep_interruptible(0.4, should_stop)
        await self._ensure_browser()
        self._check_aborted(should_stop)
        logger.info("TurnstileSolver: resolving %s", link)
        tab = await self._navigate(link)

        try:
            await self._sleep_interruptible(2.0, should_stop)
            if "datanodes.to" in link.lower():
                direct_url = await self._resolve_datanodes_async(link, tab, should_stop=should_stop)
            elif "bzzhr.to" in link.lower():
                direct_url = await self._resolve_bzzhr_async(link, tab, should_stop=should_stop)
            else:
                direct_url = await self._resolve_fuckingfast_async(link, tab, should_stop=should_stop)
        except SolverAborted:
            logger.info("TurnstileSolver: aborted resolution for paused/cancelled task: %s", link)
            await self._close_extra_targets()
            if self._tab is not None:
                try:
                    await self._tab.get("about:blank")
                except Exception:
                    pass
            self._schedule_idle_close(15.0)
            raise
        finally:
            # Never leave the window on screen (a failure closes the browser).
            if self._revealed and self._tab is not None:
                await self._user_done(self._tab)
            self._notify, self._revealed = None, False

        self._check_aborted(should_stop)
        ua_raw = await tab.evaluate("JSON.stringify(navigator.userAgent)", return_by_value=True)
        user_agent = json.loads(ua_raw) if isinstance(ua_raw, str) else str(ua_raw)

        raw_cookies = await self._browser.cookies.get_all()
        cookies = {c.name: c.value for c in raw_cookies}

        self._user_agent = user_agent
        self._cookies = cookies
        logger.info("TurnstileSolver: resolved -> %s", direct_url[:60])

        # Navigating back to about:blank cleans up the solver window visually
        # and prevents the page from continuing to execute scripts or use RAM
        # while waiting for the next link.
        await self._close_extra_targets()
        try:
            await self._tab.get("about:blank")
        except Exception as e:
            logger.warning("TurnstileSolver: could not clear tab after solve: %s", e)
        self._schedule_idle_close(15.0)
        self._check_aborted(should_stop)
        return {"direct_url": direct_url, "cookies": cookies, "user_agent": user_agent}

    async def _resolve_direct_link_async(self, link, notify=None, should_stop=None):
        # Bail out immediately before waiting for the browser lock if paused/cancelled.
        self._check_aborted(should_stop)
        async with self._browser_lock:
            last_exc = None
            for attempt in range(2):
                self._check_aborted(should_stop)
                try:
                    return await self._resolve_single_attempt_locked(
                        link, notify=notify, should_stop=should_stop
                    )
                except SolverAborted:
                    raise
                except Exception as exc:
                    last_exc = exc
                    # Tear down inside _browser_lock so queued workers never inherit a broken browser.
                    await self._close_browser()
                    if attempt == 0 and not self._is_aborted(should_stop):
                        logger.warning(
                            "TurnstileSolver: attempt 1 failed for %s (%s); retrying with fresh browser",
                            link,
                            exc,
                        )
                        await self._sleep_interruptible(0.5, should_stop)
                        continue
                    raise last_exc

    def get_direct_link(self, link, notify=None, should_stop=None):
        """notify(True) is called when the window is shown because the user
        must complete the check, notify(False) once it's hidden again."""
        if self._is_aborted(should_stop):
            raise SolverAborted("Task paused or cancelled before CAPTCHA resolution.")
        return self._submit(self._resolve_with_cleanup(link, notify, should_stop=should_stop))

    async def _resolve_with_cleanup(self, link, notify=None, should_stop=None):
        return await self._resolve_direct_link_async(link, notify, should_stop=should_stop)

    @property
    def user_agent(self):
        return self._user_agent

    @property
    def cookies(self):
        return self._cookies or {}

    def stop_immediate(self):
        """Instantaneously terminate BrassFork's Chromium process tree (<5 ms) for app exit.
        Skips graceful DevTools close and PowerShell WMI scans so Chromium windows vanish
        simultaneously with BrassFork."""
        self._stop_requested = True
        browser = self._browser
        self._browser = None
        self._tab = None
        pids = set()
        bpid = self._extract_browser_pid(browser)
        if bpid:
            pids.add(bpid)
        with self._pid_lock:
            pids.update(self._active_pids)
            self._active_pids.clear()
        # 1. Instant Win32 Job termination kills main + renderer + GPU + crashpad children
        try:
            self._win32_job.terminate_all()
        except Exception:
            pass
        # 2. Defense-in-depth direct process + tree kill (non-blocking)
        for proc in (
            getattr(browser, "_process", None),
            getattr(getattr(browser, "config", None), "browser_process", None),
        ):
            if proc is not None:
                try:
                    if getattr(proc, "returncode", None) is None:
                        proc.kill()
                except Exception:
                    pass
        for pid in pids:
            _terminate_pid_tree_fast(pid, wait=False)
        loop = self._loop
        self._loop = None
        if loop is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass

    def stop(self, immediate: bool = False):
        if immediate:
            self.stop_immediate()
            return
        self._stop_requested = True
        if self._browser is not None and self._loop is not None:
            try:
                fut = self._submit(self._stop_browser_async())
                if fut is not None and hasattr(fut, "result"):
                    fut.result(timeout=0.8)
            except Exception:
                pass
        self._browser = None
        if self._loop is not None and self._loop.is_running():
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
            except Exception:
                pass
        self._loop = None

    async def _stop_browser_async(self):
        await self._close_browser()
