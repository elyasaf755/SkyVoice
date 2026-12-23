"""Check that memory stops growing: weeks of use in a few minutes.

Run: python tests/long_run.py [--minutes 5]

Nothing is seen or heard. Each part of the program is used over and over: replacing the mirrors of
the displays, reading replies, speaking in both languages, and turning Hebrew off and on.
"""
import argparse
import gc
import os
import sys
import time
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from skyvoice import system

ALLOWED = 40  # MB between the middle of a part and its end. One leaked picture of a display takes 8 or more.
ENGLISH = ["Your file is ready.", "I moved the report to your documents folder, next to the {} others.",
           "Would you like me to open the settings window, so that you can choose one of the {} displays?"]
HEBREW = ["הקובץ מוכן.", "העברתי את הדוח לתיקיית המסמכים שלך, ליד {} האחרים.",
          "לתמנון יש שלושה לבבות גדולים, שניים מהם עוצרים כשהוא שוחה, והשלישי ממשיך לעבוד, וזה קורה {} פעמים."]


def picture(text):
    """A reply as it looks on the screen."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype("segoeui.ttf", 18)
    image = Image.new("RGB", (int(font.getlength(text)) + 40, 50), "white")
    ImageDraw.Draw(image).text((20, 10), text, "black", font)
    return np.asarray(image)


def memory():
    import win32api
    import win32process

    gc.collect()
    return win32process.GetProcessMemoryInfo(win32api.GetCurrentProcess())["PagefileUsage"] / 1e6


class Program:
    def __init__(self):
        from skyvoice.screen.watcher import Watcher
        from skyvoice.speech.voice import Voice

        Watcher.RENEW = 0
        self.watcher, self.voice = Watcher(lambda *_: None, process="none"), Voice("elise")
        self.voice.load()
        self.hebrew(0)

    def mirrors(self, _):
        import win32gui

        self.watcher._upkeep()
        until = time.monotonic() + 0.2
        while time.monotonic() < until:
            win32gui.PumpWaitingMessages()
            self.watcher.tick()
            time.sleep(0.005)
        assert self.watcher._mirrors, "no display could be mirrored"

    def reading(self, i):
        for text in ENGLISH, HEBREW:
            assert self.watcher.reader.read(picture(text[i % 3].format(i)))

    def _speak(self, text):
        from skyvoice.speech.voice import Line

        assert sum(map(len, self.voice._speak(Line(text, True, self.voice._epoch), "elise", 0)))

    def english(self, i):
        self._speak(ENGLISH[i % 3].format(i % 90 + 2))

    def hebrew_voice(self, i):
        self._speak(HEBREW[i % 3].format(i % 90 + 2))

    def hebrew(self, i):
        """Turn it off and on."""
        from skyvoice.hebrew.reader import HebrewReader
        from skyvoice.hebrew.voice import HebrewVoice

        self.voice.hebrew = self.watcher.reader.hebrew = None
        gc.collect()
        self.voice.hebrew, self.watcher.reader.hebrew = HebrewVoice(), HebrewReader()
        self.reading(i)
        self.hebrew_voice(i)


def growth(part, seconds):
    """Use a part for so long. Returns how often that was, and the growth after the first half, in MB."""
    used, start = [], time.monotonic()
    while len(used) < 10 or time.monotonic() - start < seconds:
        part(len(used))
        used.append(memory())
    fifth = len(used) // 5
    return len(used), median(used[-fifth:]) - median(used[2 * fifth:3 * fifth])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=5)
    minutes = parser.parse_args().minutes
    system.see_real_pixels()
    program, leaking = Program(), []
    for part in program.mirrors, program.reading, program.english, program.hebrew_voice, program.hebrew:
        times, grown = growth(part, minutes * 60 / 5)
        print(f"{part.__name__}: {times} times, {grown:+.0f} MB", flush=True)
        if grown > ALLOWED:
            leaking.append(part.__name__)
    program.watcher.close()
    print(f"FAIL: memory keeps growing: {', '.join(leaking)}" if leaking else "PASS", flush=True)
    os._exit(bool(leaking))  # at once: nothing needs to be saved


if __name__ == "__main__":
    system.save_resources()
    main()
