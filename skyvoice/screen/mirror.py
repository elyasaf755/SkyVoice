"""A live copy of Skydive's window that can be captured.

A DWM live thumbnail (what taskbar previews use) mirrors that one window onto a hidden window
of ours with a flat background, and we capture our own window.
"""
import ctypes
import threading
import time
from ctypes import wintypes

import numpy as np
import win32api
import win32con
import win32gui

KEY = (255, 0, 255)  # background colour that Skydive's drawings are separated from
_dwm = ctypes.windll.dwmapi


class _Thumb(ctypes.Structure):
    _fields_ = [("flags", wintypes.DWORD), ("dest", wintypes.RECT), ("source", wintypes.RECT),
                ("opacity", ctypes.c_ubyte), ("visible", wintypes.BOOL), ("client", wintypes.BOOL)]


def _remove_taskbar_button(window):
    """Windows gives every window that can be captured a button on the taskbar, even an invisible one."""
    def remove():
        import pythoncom
        from win32com.shell import shell

        pythoncom.CoInitialize()
        taskbar = pythoncom.CoCreateInstance(
            shell.CLSID_TaskbarList, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_ITaskbarList)
        taskbar.HrInit()
        taskbar.DeleteTab(window)
        del taskbar  # before COM ends
        pythoncom.CoUninitialize()

    # In a thread of its own, because the text recognition needs another kind of COM in this one.
    thread = threading.Thread(target=remove)
    thread.start()
    thread.join()


class Mirror:
    """Live copy of a Skydive layer on one display. `take()` returns the newest unseen frame.

    Starting a capture takes a quarter of a second, so mirrors are made before they are needed.
    """

    _class = _brush = None

    def __init__(self, rect):
        from windows_capture import WindowsCapture

        self.rect, self.source, self.made, self.dead = rect, None, time.monotonic(), False
        self.attached = 0.0  # when it began to show the source
        self._thumb = None
        self._frame = self._previous = self._capture = None
        self._lock = threading.Lock()
        width, height = rect[2] - rect[0], rect[3] - rect[1]
        if Mirror._class is None:
            wc = win32gui.WNDCLASS()
            wc.lpszClassName = "SkyVoiceMirror"
            wc.lpfnWndProc = {}
            Mirror._brush = win32gui.CreateSolidBrush(win32api.RGB(*KEY))  # keep: freed when collected
            wc.hbrBackground = Mirror._brush
            Mirror._class = win32gui.RegisterClass(wc)
        # APPWINDOW: Windows only lets app-style windows be captured.
        self._host = win32gui.CreateWindowEx(
            win32con.WS_EX_NOACTIVATE | win32con.WS_EX_APPWINDOW, Mirror._class, "SkyVoice",
            win32con.WS_POPUP, rect[0], rect[1], width, height, 0, 0, 0, None)
        try:
            # Cloaked: never shown to the user or in Alt+Tab, yet painted and capturable.
            # (Off-screen windows are not painted; the tool-window style ends the capture.)
            self._check(_dwm.DwmSetWindowAttribute(
                wintypes.HWND(self._host), 13, ctypes.byref(wintypes.BOOL(1)), 4))
            win32gui.ShowWindow(self._host, win32con.SW_SHOWNOACTIVATE)
            win32gui.UpdateWindow(self._host)
            _remove_taskbar_button(self._host)
            capture = WindowsCapture(cursor_capture=False, draw_border=False, window_hwnd=self._host)

            @capture.event
            def on_frame_arrived(frame, control):
                raw, previous = np.ascontiguousarray(frame.frame_buffer).view(np.uint32), self._previous
                if self.dead or previous is not None and np.array_equal(raw, previous):
                    return  # Windows re-sends unchanged frames many times a second
                raw = raw.copy()
                with self._lock:
                    if not self.dead:
                        self._previous, self._frame = raw, raw.view(np.uint8)[..., 2::-1]

            @capture.event
            def on_closed():
                self.dead = True

            self._capture = capture.start_free_threaded()
        except Exception:
            self.close()
            raise

    @staticmethod
    def _check(result):
        if result:
            raise OSError(f"DWM call failed: {result & 0xFFFFFFFF:#x}")

    def attach(self, hwnd):
        self.detach()
        thumb = wintypes.HANDLE()
        self._check(_dwm.DwmRegisterThumbnail(
            wintypes.HWND(self._host), wintypes.HWND(hwnd), ctypes.byref(thumb)))
        self._thumb, self.source, self.attached = thumb, hwnd, time.monotonic()
        area = wintypes.RECT(0, 0, self.rect[2] - self.rect[0], self.rect[3] - self.rect[1])
        props = _Thumb(1 | 4 | 8, area, wintypes.RECT(), 255, True, False)
        self._check(_dwm.DwmUpdateThumbnailProperties(thumb, ctypes.byref(props)))

    def detach(self):
        if self._thumb:
            _dwm.DwmUnregisterThumbnail(self._thumb)  # fails harmlessly if Skydive's window is gone
        self._thumb = self.source = None

    def take(self):
        with self._lock:
            frame, self._frame = self._frame, None
        return frame

    def close(self):
        with self._lock:  # the capture library never lets go of a mirror, so its pictures must go now
            self.dead, self._previous, self._frame = True, None, None
        if self._capture:
            try:
                self._capture.stop()
            except Exception:
                pass  # already ended with its window
            self._capture = None
        if self._host:
            try:
                win32gui.DestroyWindow(self._host)  # also releases the thumbnail
            except win32gui.error:
                pass  # Windows already closed it, as it can when a display changes
            self._host = None
