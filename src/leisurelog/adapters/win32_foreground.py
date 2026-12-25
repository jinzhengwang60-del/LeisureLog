"""Opt-in, local foreground sampling. Never request window text or input contents."""

import ctypes as ct
import ntpath
import sys
from ctypes import wintypes as wt
from datetime import datetime, timezone

from leisurelog.domain.window_sampling import WindowSample


class LastInput(ct.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def _bind(lib, name, result, *args):
    func = getattr(lib, name)
    func.argtypes, func.restype = args, result
    return func


class SessionPrefix(ct.Structure):
    # WTSINFOEXW.Level followed by the 8-byte aligned Level1 structure.
    _fields_ = [
        ("level", wt.DWORD),
        ("padding", wt.DWORD),
        ("session_id", wt.DWORD),
        ("state", wt.DWORD),
        ("flags", wt.LONG),
    ]


class WindowsProbe:
    """Bindings are initialized only on a confirmed native start."""

    def __init__(self):
        if sys.platform != "win32":
            raise OSError("Windows is required")
        user = ct.WinDLL("user32", use_last_error=True)
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        wts = ct.WinDLL("wtsapi32", use_last_error=True)
        self.foreground = _bind(user, "GetForegroundWindow", wt.HWND)
        self.process_id = _bind(user, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, wt.LPDWORD)
        self.last_input = _bind(user, "GetLastInputInfo", wt.BOOL, ct.POINTER(LastInput))
        self.awake_time = _bind(
            kernel, "QueryUnbiasedInterruptTime", wt.BOOL, ct.POINTER(ct.c_ulonglong)
        )
        self.ticks = _bind(kernel, "GetTickCount", wt.DWORD)
        self.open_process = _bind(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
        self.close_process = _bind(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)
        self.image_name = _bind(
            kernel,
            "QueryFullProcessImageNameW",
            wt.BOOL,
            wt.HANDLE,
            wt.DWORD,
            wt.LPWSTR,
            wt.LPDWORD,
        )
        self.open_desktop = _bind(user, "OpenInputDesktop", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
        self.close_desktop = _bind(user, "CloseDesktop", wt.BOOL, wt.HANDLE)
        self.desktop_info = _bind(
            user,
            "GetUserObjectInformationW",
            wt.BOOL,
            wt.HANDLE,
            ct.c_int,
            wt.LPVOID,
            wt.DWORD,
            wt.LPDWORD,
        )
        self.query_session = _bind(
            wts,
            "WTSQuerySessionInformationW",
            wt.BOOL,
            wt.HANDLE,
            wt.DWORD,
            ct.c_int,
            ct.POINTER(wt.LPVOID),
            wt.LPDWORD,
        )
        self.free_session = _bind(wts, "WTSFreeMemory", None, wt.LPVOID)

    def unlocked(self):
        data, size = wt.LPVOID(), wt.DWORD()
        # WTSSessionInfoEx exposes a distinct lock flag even on an active session.
        # Restricted desktops can deny it. Keep both original gates in that case.
        if not self.query_session(None, 0xFFFFFFFF, 25, ct.byref(data), ct.byref(size)):
            return True
        try:
            if not data or size.value < ct.sizeof(SessionPrefix):
                return False
            info = ct.cast(data, ct.POINTER(SessionPrefix)).contents
            return info.level == 1 and info.state == 0 and info.flags == 1
        finally:
            self.free_session(data)

    def interactive(self):
        # WTS_CURRENT_SESSION, WTSConnectState. Disconnected sessions may still
        # have an input desktop. Only WTSActive (0) should be observed.
        data, size = wt.LPVOID(), wt.DWORD()
        if not self.query_session(None, 0xFFFFFFFF, 8, ct.byref(data), ct.byref(size)):
            return False
        try:
            if not data or size.value < 4 or ct.cast(data, wt.LPDWORD).contents.value != 0:
                return False
        finally:
            self.free_session(data)
        if not self.unlocked():
            return False
        desktop = self.open_desktop(0, False, 1)  # DESKTOP_READOBJECTS
        if not desktop:
            return False
        try:
            name = ct.create_unicode_buffer(128)
            return bool(
                self.desktop_info(desktop, 2, name, ct.sizeof(name), ct.byref(size))
                and name.value.casefold() == "default"
            )
        finally:
            self.close_desktop(desktop)

    def executable(self, pid):
        handle = self.open_process(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            path = ct.create_unicode_buffer(32768)
            size = wt.DWORD(len(path))
            if self.image_name(handle, 0, path, ct.byref(size)):
                return ntpath.basename(path.value)
        finally:
            self.close_process(handle)
        return None

    def __call__(self):
        if not self.interactive():
            return None
        window = self.foreground()
        pid = wt.DWORD()
        if not window or not self.process_id(window, ct.byref(pid)) or not pid.value:
            return None
        app = self.executable(pid.value)
        if not app or app.casefold() in {"lockapp.exe", "logonui.exe"}:
            return None
        info = LastInput(ct.sizeof(LastInput), 0)
        if not self.last_input(ct.byref(info)) or self.foreground() != window:
            return None
        idle_ms = (self.ticks() - info.dwTime) & 0xFFFFFFFF
        # Unlike wall time, this clock excludes sleep. Even a suspend shorter
        # than the normal delayed-poll cutoff breaks the interval on resume.
        awake = ct.c_ulonglong()
        if not self.awake_time(ct.byref(awake)) or not self.interactive():
            return None
        return WindowSample(
            datetime.now(timezone.utc), awake.value / 10_000_000, app, idle_ms / 1000
        )
