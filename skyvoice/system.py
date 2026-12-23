"""Windows settings of the running process."""
import ctypes
import msvcrt
import os
import sys
from contextlib import contextmanager
from ctypes import wintypes

_ABOVE_NORMAL_PRIORITY = 0x8000
_THREADS, _SET_AND_READ_THREAD = 4, 0x860
_NORMAL, _BELOW_NORMAL = 0, -1  # priority of a thread within the program
_POWER_THROTTLING = 4
_PER_MONITOR_AWARE_V2 = -4
_ALREADY_EXISTS = 183
_STANDARD_INPUT, _STANDARD_OUTPUT, _STANDARD_ERROR = -10, -11, -12
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.GetCurrentProcess.restype = ctypes.c_void_p
_kernel.CreateMutexW.restype = ctypes.c_void_p
_kernel.CreateToolhelp32Snapshot.restype = _kernel.OpenThread.restype = _kernel.GetCurrentThread.restype = ctypes.c_void_p


class _Thread(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("id", wintypes.DWORD),
                ("process", wintypes.DWORD), ("priority", wintypes.LONG), ("change", wintypes.LONG),
                ("flags", wintypes.DWORD)]


class MissingPart(Exception):
    """Windows lacks something that the user can add, as the message explains."""


def see_real_pixels():
    """Get true window sizes and sharp captures on scaled displays."""
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(_PER_MONITOR_AWARE_V2))


def save_resources():
    """Call before importing numpy or scipy."""
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # no memory reserved for a thread per processor


def run_at_full_speed():
    """Keep a busy computer, or Windows' background throttling, from breaking up the speech."""
    process = ctypes.c_void_p(_kernel.GetCurrentProcess())
    _kernel.SetPriorityClass(process, _ABOVE_NORMAL_PRIORITY)
    version, execution_speed, off = 1, 1, 0
    throttling = (ctypes.c_ulong * 3)(version, execution_speed, off)
    _kernel.SetProcessInformation(process, _POWER_THROTTLING, throttling, ctypes.sizeof(throttling))


def threads():
    """The numbers of the threads of this program."""
    found, thread = set(), _Thread(size=ctypes.sizeof(_Thread))
    snapshot = ctypes.c_void_p(_kernel.CreateToolhelp32Snapshot(_THREADS, 0))
    more = _kernel.Thread32First(snapshot, ctypes.byref(thread))
    while more:
        if thread.process == os.getpid():
            found.add(thread.id)
        more = _kernel.Thread32Next(snapshot, ctypes.byref(thread))
    _kernel.CloseHandle(snapshot)
    return found


def give_way(workers):
    """Let the other threads of this program go before these ones, if they are workers of a model."""
    for number in workers:
        thread, name = ctypes.c_void_p(_kernel.OpenThread(_SET_AND_READ_THREAD, False, number)), ctypes.c_wchar_p()
        if thread and _kernel.GetThreadDescription(thread, ctypes.byref(name)) >= 0:
            if "intra-op" in (name.value or ""):
                _kernel.SetThreadPriority(thread, _BELOW_NORMAL)
            _kernel.LocalFree(name)
            _kernel.CloseHandle(thread)


@contextmanager
def giving_way():
    """Let the other threads of this program go before this one for a while."""
    thread = ctypes.c_void_p(_kernel.GetCurrentThread())
    _kernel.SetThreadPriority(thread, _BELOW_NORMAL)
    try:
        yield
    finally:
        _kernel.SetThreadPriority(thread, _NORMAL)


def claim_single_instance():
    """Whether this is the only SkyVoice running. The claim lasts until the program ends."""
    mutex = _kernel.CreateMutexW(None, False, "Local\\SkyVoice.Engine")
    return bool(mutex) and ctypes.get_last_error() != _ALREADY_EXISTS


def take_standard_streams():
    """Return the standard input and output for our use alone, and leave empty ones to the libraries.

    Libraries print to the output, and Windows blocks any that looks at the input while it is being read.
    """
    source = open(os.dup(0), encoding="utf-8")
    target = open(os.dup(1), "w", encoding="utf-8", newline="\n")
    nothing = os.open(os.devnull, os.O_RDWR)
    for number, name in enumerate((_STANDARD_INPUT, _STANDARD_OUTPUT, _STANDARD_ERROR)):
        os.dup2(nothing, number)
        _kernel.SetStdHandle(name, ctypes.c_void_p(msvcrt.get_osfhandle(number)))
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    return source, target
