"""Finding the transparent windows on which Skydive draws its replies."""
import ctypes
from contextlib import suppress
from ctypes import wintypes

import win32api
import win32con
import win32gui
import win32process

OVERLAY_CLASS = "OpenAI.Skydive.Overlay"
PROCESS = "skydive.exe"


def _program(hwnd):
    """The file name of the program that a window belongs to."""
    process = win32api.OpenProcess(
        win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, win32process.GetWindowThreadProcessId(hwnd)[1])
    path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    ctypes.windll.kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(int(process)), 0, path, ctypes.byref(size))
    return path.value.rpartition("\\")[2].lower()


def displays():
    """The rectangles of all connected displays."""
    return {tuple(monitor[2]) for monitor in win32api.EnumDisplayMonitors()}


def find_layers(process=PROCESS):
    """Skydive's visible display-sized overlay windows as {hwnd: (left, top, right, bottom)}."""
    overlays, overlay, found = [], 0, {}
    with suppress(win32gui.error):  # raised, here and below, if a window closes in the meantime
        while (overlay := win32gui.FindWindowEx(None, overlay, OVERLAY_CLASS, None)) and overlay not in overlays:
            overlays.append(overlay)
    for hwnd in overlays:
        with suppress(win32gui.error):
            if win32gui.IsWindowVisible(hwnd) and _program(hwnd) == process:
                found[hwnd] = win32gui.GetWindowRect(hwnd)
    if not found:
        return {}
    whole = displays()
    return {hwnd: rect for hwnd, rect in found.items() if rect in whole}
