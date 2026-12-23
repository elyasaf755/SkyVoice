"""Speaks replies in order, streamed to the default speakers.

One thread generates and another plays, so the next reply is prepared during the current one.
The sound device stays open while Skydive is active, because monitor and wireless speakers can
take a second to wake up.
"""
import logging
import queue
import threading
import time
import traceback

import numpy as np

from ..files import RATE
from ..text import has_hebrew, is_hebrew, sentences
from .output import Speakers

AWAKE = 20  # seconds to keep the sound device open after it was last wanted

log = logging.getLogger(__name__)


class _Stopped(Exception):
    pass


class _TurnedHebrew(Exception):
    """A sentence that began in English letters turned out to be Hebrew."""


def _describe(error):
    """Name an error without its message, which can quote the text being spoken."""
    place = traceback.extract_tb(error.__traceback__)[-1]
    return f"{type(error).__name__} at {place.filename}:{place.lineno}"


class Line:
    """One reply. `update()` it as more is written; `complete` means nothing will be added."""

    def __init__(self, text, complete, epoch):
        self.epoch, self.asked = epoch, time.monotonic()
        self.chunks, self.seconds, self.played, self.done = queue.Queue(), 0.0, 0.0, False
        self._state = text, complete  # replaced as a whole, because two threads use it

    def update(self, text, complete):
        self._state = text, complete

    @property
    def text(self):
        return self._state[0]

    @property
    def complete(self):
        return self._state[1]

    def sentence(self, index):
        """Return (sentence so far, whether it is finished), or (None, whether the line is)."""
        text, complete = self._state
        parts = sentences(text)
        if index >= len(parts):
            return None, complete
        return parts[index], complete or index < len(parts) - 1


class Voice:
    """Speaks queued lines in order. `stop()` silences the current and queued lines."""

    def __init__(self, speaker="quinn", volume=1.0, english=None):
        self.speaker, self.volume = speaker, volume
        self.hebrew = None  # a HebrewVoice, when Hebrew is on
        self.on_no_sound = lambda: None  # called when something could not be played
        self._english = english
        self._speakers = Speakers()
        self._epoch = 0
        self._awake_until = 0.0
        self._lines, self._clips = queue.Queue(), queue.Queue()
        self._closing, self._player = False, None

    def load(self):
        """Load and warm up the voice now, not on the first reply."""
        if self._english is None:
            from .english import EnglishVoice

            self._english = EnglishVoice()
        for _ in self._speak(Line("Ready when you are.", True, self._epoch), self.speaker, 0):
            pass

    def start(self):
        generator, self._player = (
            threading.Thread(target=self._forever, args=(step,), daemon=True) for step in (self._generate, self._play))
        generator.start()
        self._player.start()

    def close(self):
        """Fall silent and let go of the sound device, which must not be in use when Python exits."""
        self.stop()
        self._closing = True
        if self._player:
            self._player.join(timeout=3)

    def begin(self, text, complete=False):
        """Start speaking a line that may still grow. Returns it, to `update()`."""
        line = Line(text, complete, self._epoch)
        self._lines.put(line)
        return line

    def say(self, text):
        self.begin(text, True)

    def stop(self):
        self._epoch += 1  # lines from earlier epochs are dropped

    def wake(self):
        """Keep the speakers ready: a reply is likely soon."""
        self._awake_until = time.monotonic() + AWAKE

    def wait(self):
        """Block until everything asked for so far has been spoken."""
        self._lines.join()
        self._clips.join()
        time.sleep(0.5)  # let the device play out its buffer

    def _speak(self, line, name, index):
        """Yield the audio of one sentence of the line, following it while it is written."""
        latest = ""
        hebrew = self.hebrew

        def read():
            nonlocal latest
            if line.epoch != self._epoch:
                raise _Stopped
            text, complete = line.sentence(index)
            latest = text or latest
            return latest, complete

        def read_english():
            text, complete = read()
            if hebrew and has_hebrew(text):
                raise _TurnedHebrew
            return text, complete

        if not (hebrew and is_hebrew(read()[0], line.text)):
            try:
                yield from self._english.speak(read_english, name)
                return
            except _TurnedHebrew:
                pass
        yield from hebrew.speak(read, name, line.seconds - line.played)

    def _forever(self, step):
        while not self._closing:
            try:
                step()
            except Exception as error:  # one bad line or a missing audio device must not end the voice
                log.error("speech failed: %s", _describe(error))
                time.sleep(0.5)
        if step == self._play:
            self._speakers.close()

    def _generate(self):
        line = self._lines.get()
        self._clips.put(line)
        name = self.speaker
        try:
            index = 0
            while line.epoch == self._epoch:
                text, complete = line.sentence(index)
                if text is None:
                    if complete:
                        break
                    time.sleep(0.005)
                    continue
                for chunk in self._speak(line, name, index):
                    line.seconds += len(chunk) / RATE
                    line.chunks.put(chunk)
                index += 1
        except _Stopped:
            pass
        finally:
            line.done = True
            self._lines.task_done()

    def _play(self):
        """Play one clip, or a moment of silence to keep an open device awake."""
        try:
            clip = self._clips.get(timeout=0 if self._speakers.is_open else 0.1)
        except queue.Empty:
            self._idle()
            return
        try:
            self.wake()
            self._speakers.ensure_open()
            self._play_clip(clip)
        except Exception:
            self._speakers.close()  # the next line tries again
            self.on_no_sound()
            raise
        finally:
            self._clips.task_done()

    def _idle(self):
        if time.monotonic() > self._awake_until:
            self._speakers.close()
            return
        self._speakers.ensure_open()
        self._speakers.silence(0.02)

    def _play_clip(self, clip):
        while not clip.done and not clip.seconds:
            if clip.epoch != self._epoch:
                return
            self._speakers.silence(0.01)
        waited, broke_up, unwritten = time.monotonic() - clip.asked, 0.0, 0.0
        while clip.epoch == self._epoch:
            try:
                chunk = clip.chunks.get_nowait()
            except queue.Empty:
                if clip.done and clip.chunks.empty():
                    break
                self._speakers.silence(0.01)
                broke_up += 0.01
                unwritten += 0 if clip.complete else 0.01
                continue
            self._play_chunk(chunk, clip)
        if clip.epoch != self._epoch:
            log.info("stopped early")
        else:
            log.info("spoken: began %.2fs after it was asked, broke up %.2fs (%.2fs of it before the text"
                     " was complete)", waited, broke_up, unwritten)

    def _play_chunk(self, chunk, clip):
        samples, size = np.clip(chunk * self.volume, -1, 1), RATE // 20
        for start in range(0, len(samples), size):  # short writes, so that stop() acts at once
            if clip.epoch != self._epoch:
                return
            self._speakers.follow_default()
            self._speakers.write(samples[start:start + size])
            clip.played += size / RATE
