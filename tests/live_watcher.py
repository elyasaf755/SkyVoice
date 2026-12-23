"""End-to-end check: draw simulated Skydive bubbles on a real layer, watch and speak them.

Run: python tests/live_watcher.py [--hebrew] [--erase]

It takes about 20 seconds. The bubbles cannot be seen, and the speech is silent. With --erase each
reply shrinks away before the next one.
"""
import argparse
import ctypes
import logging
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from skyvoice import system
from skyvoice.text import has_hebrew, speakable

BLACK_ON_WHITE, WHITE_ON_GREY, LABEL = ("white", "black"), ("#2b2b2b", "white"), (None, "white")
ENGLISH = [
    (BLACK_ON_WHITE, "Hello!"),
    (BLACK_ON_WHITE, "The ocean holds about 97% of Earth's water,\nand most of it is unexplored."),
    (WHITE_ON_GREY, "I'll open Settings next.\nIt's set to 60 Hz."),
    (LABEL, "Click this button to continue"),
    (BLACK_ON_WHITE, "Have you ever seen an octopus?"),
    (BLACK_ON_WHITE, "Octopuses have three hearts.\nTwo of them stop when they swim.\nWould you like another one?"),
]
HEBREW = [
    (BLACK_ON_WHITE, "שלום!"),
    (WHITE_ON_GREY, "אני פותח את ההגדרות עכשיו.\nיש לך 3 הודעות חדשות."),
    (BLACK_ON_WHITE, "I'll open Settings next."),
    (BLACK_ON_WHITE, "לחץ על הכפתור Settings כדי להמשיך."),
    (BLACK_ON_WHITE, "לתמנון יש שלושה לבבות גדולים, שניים מהם\nעוצרים כשהוא שוחה, והשלישי ממשיך לעבוד."),
]
WRITTEN_AT_ONCE = 9  # letters, like Skydive does


class FakeSkydive:
    """A transparent, click-through window with one bubble, like Skydive's."""

    def __init__(self):
        import win32api
        import win32con
        import win32gui

        self._bubble = None
        transparent = win32api.RGB(1, 2, 3)
        window = win32gui.WNDCLASS()
        window.lpszClassName, window.lpfnWndProc = "OpenAI.Skydive.Overlay", {win32con.WM_PAINT: self._paint}
        self._brush = window.hbrBackground = win32gui.CreateSolidBrush(transparent)  # freed when collected
        left, top, right, bottom = win32api.EnumDisplayMonitors()[0][2]
        style = (win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_TOPMOST
                 | win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE)
        self._window = win32gui.CreateWindowEx(
            style, win32gui.RegisterClass(window), "", win32con.WS_POPUP,
            left, top, right - left, bottom - top, 0, 0, 0, None)
        win32gui.SetLayeredWindowAttributes(self._window, transparent, 0, win32con.LWA_COLORKEY)
        # Cloaked: Windows draws it, and SkyVoice sees it, but it does not appear on the screen.
        cloak = ctypes.byref(wintypes.BOOL(True))
        if ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(self._window), 13, cloak, 4):
            raise OSError("the bubbles could not be hidden")
        win32gui.ShowWindow(self._window, win32con.SW_SHOWNOACTIVATE)

    def _paint(self, window, *_):
        import win32gui

        dc, paint = win32gui.BeginPaint(window)
        if self._bubble:
            self._draw(dc, *self._bubble)
        win32gui.EndPaint(window, paint)
        return 0

    @staticmethod
    def _draw(dc, style, text):
        import win32api
        import win32con
        import win32gui
        from PIL import ImageColor

        fill, ink = style
        if fill:
            brush = win32gui.CreateSolidBrush(win32api.RGB(*ImageColor.getrgb(fill)))
            win32gui.SelectObject(dc, brush)
            win32gui.SelectObject(dc, win32gui.GetStockObject(win32con.NULL_PEN))
        font = win32gui.LOGFONT()
        font.lfFaceName, font.lfHeight, font.lfWeight = "Segoe UI", -17, 400
        win32gui.SelectObject(dc, win32gui.CreateFontIndirect(font))
        # Just large enough for its text, and centred, so it moves as it grows.
        _, (_, _, width, height) = win32gui.DrawText(dc, text, -1, (0, 0, 800, 100), win32con.DT_CALCRECT)
        left, top = 890 - width // 2, 610
        if fill:
            win32gui.RoundRect(dc, left - 16, top - 11, left + width + 17, top + height + 13, 40, 40)
        win32gui.SetBkMode(dc, win32con.TRANSPARENT)
        win32gui.SetTextColor(dc, win32api.RGB(*ImageColor.getrgb(ink)))
        side = win32con.DT_RTLREADING | win32con.DT_RIGHT if has_hebrew(text) else win32con.DT_LEFT
        win32gui.DrawText(dc, text, -1, (left, top, left + width, top + height), side)

    def show(self, bubble, seconds):
        import win32gui

        self._bubble = bubble
        win32gui.InvalidateRect(self._window, None, True)
        self.hold(seconds)

    @staticmethod
    def hold(seconds):
        import win32gui

        end = time.time() + seconds
        while time.time() < end:
            win32gui.PumpWaitingMessages()
            time.sleep(0.01)


def draw_replies(replies, erase):
    """Write each reply like Skydive does, and print when its first letter appears."""
    skydive = FakeSkydive()
    skydive.hold(1.5)
    for style, text in replies:
        for end in range(1, len(text) + WRITTEN_AT_ONCE, WRITTEN_AT_ONCE):
            if end == 1:
                print(time.time(), flush=True)
            skydive.show((style, text[:end]), 0.105)
        skydive.hold(len(text) / 11 + 1.2)  # until it has been spoken
        if erase:
            skydive.hold(max(0, 3.2 - len(text) / 11))  # until the reply counts as finished
            for end in range(len(text) - WRITTEN_AT_ONCE, -WRITTEN_AT_ONCE, -WRITTEN_AT_ONCE):
                skydive.show((style, text[:end]) if end > 0 else None, 0.035)


class Messages(logging.Handler):
    def __init__(self):
        super().__init__()
        self.texts = []

    def emit(self, record):
        self.texts.append(record.getMessage())


def check(replies, hebrew):
    import win32gui
    from skyvoice.screen.watcher import Watcher
    from skyvoice.speech.voice import Voice

    messages, begun, final, lines = Messages(), [], [], {}
    log = logging.getLogger("skyvoice")
    log.addHandler(messages)
    log.setLevel(logging.INFO)
    system.run_at_full_speed()
    voice = Voice("elise", volume=0.0)
    if hebrew:
        from skyvoice.hebrew.reader import HebrewReader
        from skyvoice.hebrew.voice import HebrewVoice

        voice.hebrew = HebrewVoice()
        voice.hebrew.warm_up(voice.speaker)
    voice.load()
    voice.start()
    voice.wake()

    def on_reply(number, text, complete):
        if number not in lines:
            begun.append(time.time())
            lines[number] = voice.begin(speakable(text, complete), complete)
        lines[number].update(speakable(text, complete), complete)
        if complete:
            final.append(text)

    # The simulated window belongs to Python, not to skydive.exe.
    watcher = Watcher(on_reply, process=Path(sys._base_executable).name.lower())
    if hebrew:
        watcher.reader.hebrew = HebrewReader()
        watcher.reader.hebrew.on_guess = lambda text: voice.hebrew.prepare(text, voice.speaker)
    child = subprocess.Popen([sys.executable, __file__, "--fake", *sys.argv[1:]], stdout=subprocess.PIPE, text=True)
    while child.poll() is None:
        win32gui.PumpWaitingMessages()
        watcher.tick()
        time.sleep(0.005)
    voice.wait()
    watcher.close()
    voice.close()

    print(*messages.texts, sep="\n")
    shown = [float(line) for line in child.stdout.read().split()]
    waits = [float(text.split("began ")[1].split("s")[0]) for text in messages.texts if "began" in text]
    for start, begin, wait, text in zip(shown, begun, waits, final):
        noticed = begin - start
        print(f"first letter to voice {noticed + wait:.2f}s (noticed {noticed:.2f} + voice {wait:.2f})  {text}")
    assert " ".join(final) == " ".join(text.replace("\n", " ") for _, text in replies), final
    assert not any("failed" in text for text in messages.texts)
    print("PASS")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hebrew", action="store_true")
    parser.add_argument("--erase", action="store_true")
    parser.add_argument("--fake", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    replies = HEBREW if args.hebrew else ENGLISH
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles may not know Hebrew letters
    system.see_real_pixels()
    if args.fake:
        draw_replies(replies, args.erase)
    else:
        check(replies, args.hebrew)


if __name__ == "__main__":
    main()
