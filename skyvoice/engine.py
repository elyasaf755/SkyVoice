"""The part that works without a window: follows Skydive's replies and speaks them.

SkyVoice.exe runs it as a child process. Commands arrive as lines of JSON on the standard input, and
events are written to the standard output in the same way:

    {"set": {"voice": "elise", "volume": 0.8, "hebrew": true, "wholePhrases": false, "muted": false}}   any of these
    {"do": "stop" | "repeat" | "preview" | "quit"}

The end of the input means that the window is gone, and quits too.
"""
import ctypes
import gc
import logging
import threading
import time

import win32con
import win32gui

from .files import on_progress
from .hebrew.reader import HebrewReader
from .hebrew.voice import HebrewVoice
from .screen.watcher import Watcher
from .settings import VOICE_LABELS, Settings
from .speech.voice import Voice
from .text import has_hebrew, speakable

VK_OEM_PERIOD = 0xBE
MAX_FAILURES = 20  # in a row, before following the replies is given up
OFF, LOADING, ON, FAILED = "off", "loading", "on", "failed"  # Hebrew

log = logging.getLogger(__name__)


class Engine:
    def __init__(self, channel):
        self.channel = channel
        self.settings = Settings.load()
        self.voice = Voice(self.settings.voice, self.settings.volume)
        self.voice.on_no_sound = lambda: channel.send("noSound")
        self.watcher = None
        self.muted = False
        self.hebrew = OFF
        self.last_reply = ""
        self._lines = {}  # replies being written right now, by their number
        self._failures = 0
        self._running = True
        on_progress(lambda title, done, total: channel.send("progress", title=title, done=done, total=total))

    def run(self):
        self.report()
        try:
            self._start()
            while self._running:
                self._step()
        finally:
            if self.watcher:
                self.watcher.close()
            self.voice.close()

    def report(self):
        self.channel.send(
            "state", ready=self.watcher is not None, muted=self.muted, hebrew=self.hebrew,
            wholePhrases=self.settings.whole_phrases,
            voice=self.settings.voice, volume=self.settings.volume, canRepeat=bool(self.last_reply),
            voices=[{"id": name, "label": label} for name, label in VOICE_LABELS.items()])

    def _start(self):
        started = time.monotonic()
        self.voice.load()
        self.voice.start()
        log.info("voice ready in %.0fs", time.monotonic() - started)
        self.watcher = Watcher(self._on_reply)
        if self.settings.hebrew:
            self._start_hebrew()
        if not ctypes.windll.user32.RegisterHotKey(
                None, 1, win32con.MOD_CONTROL | win32con.MOD_ALT, VK_OEM_PERIOD):
            log.warning("Ctrl+Alt+. is taken by another program")
        self.report()

    def _step(self):
        self._handle_messages()
        self._handle_commands()
        if self.hebrew != LOADING:  # until then Hebrew would be read as nonsense
            self._follow_replies()
        if self.watcher.active and not self.muted:
            self.voice.wake()
        time.sleep(0.005 if self.watcher.active else 0.05)

    def _handle_messages(self):
        while True:
            found, message = win32gui.PeekMessage(None, 0, 0, win32con.PM_REMOVE)
            if not found:
                return
            if message[1] == win32con.WM_HOTKEY:
                self._stop()
            win32gui.TranslateMessage(message)
            win32gui.DispatchMessage(message)

    def _handle_commands(self):
        while not self.channel.commands.empty():
            command = self.channel.commands.get()
            if "set" in command:
                self._change(command["set"])
            action = command.get("do")
            if action == "stop":
                self._stop()
            elif action == "repeat" and self.last_reply:
                self.voice.say(self.last_reply)
            elif action == "preview":
                self._preview()
            elif action == "quit":
                self._running = False

    def _change(self, values):
        if values.get("voice") in VOICE_LABELS:
            self.voice.speaker = self.settings.voice = values["voice"]
        if "volume" in values:
            self.voice.volume = self.settings.volume = min(1.0, max(0.0, float(values["volume"])))
        if "muted" in values:
            self.muted = bool(values["muted"])
            if self.muted:
                self._stop()
        if "wholePhrases" in values:
            self.settings.whole_phrases = bool(values["wholePhrases"])
            if self.voice.hebrew:
                self.voice.hebrew.whole_phrases = self.settings.whole_phrases
        if "hebrew" in values and self.hebrew != LOADING and values["hebrew"] != self.settings.hebrew:
            self.settings.hebrew = bool(values["hebrew"])
            if self.settings.hebrew:
                self._start_hebrew()
            else:
                self.hebrew = OFF
                self.voice.hebrew = self.watcher.reader.hebrew = None
                gc.collect()  # its parts refer to each other, and would keep 800 MB for a long time
        self.settings.save()
        self.report()

    def _stop(self):
        self.voice.stop()
        if self.watcher:
            self.watcher.stop()

    def _preview(self):
        self._stop()
        self.voice.say("Hey, this is how I sound." + (" וככה זה נשמע בעברית." if self.voice.hebrew else ""))

    def _follow_replies(self):
        """Passing problems, such as a display being unplugged, must not end the program."""
        try:
            self.watcher.tick()
            self._failures = 0
        except Exception:
            self._failures += 1
            if self._failures == 1:
                log.exception("could not follow the replies, trying again")
            if self._failures > MAX_FAILURES:
                raise
            time.sleep(0.2)

    def _on_reply(self, number, text, complete):
        text = speakable(text, complete)
        if number in self._lines:
            if text or complete:
                self._lines[number].update(text, complete)
        elif text and not self.muted:
            self._lines[number] = self.voice.begin(text, complete)
        if complete:
            self._lines.pop(number, None)
            if text:
                self.last_reply = speakable(self.watcher.last_reply)
                log.info("reply, %d characters%s%s", len(text), " of Hebrew" if has_hebrew(text) else "",
                         " (muted)" if self.muted else "")
                self.report()

    def _start_hebrew(self):
        """Load Hebrew in the background, so that commands are still followed."""
        self.hebrew = LOADING
        self.report()
        threading.Thread(target=self._load_hebrew, daemon=True).start()

    def _load_hebrew(self):
        started = time.monotonic()
        try:
            reader, speaker = HebrewReader(), HebrewVoice()
            reader.on_guess = lambda text: speaker.prepare(text, self.voice.speaker)
            speaker.warm_up(self.voice.speaker)
            speaker.whole_phrases = self.settings.whole_phrases
            self.voice.hebrew, self.watcher.reader.hebrew = speaker, reader
            self.hebrew = ON
            log.info("Hebrew ready in %.0fs", time.monotonic() - started)
        except Exception:
            self.settings.hebrew, self.hebrew = False, FAILED
            log.exception("Hebrew could not start")
        self.report()
