"""Speak a sentence while it is still being written.

Pocket TTS makes sound in 80 ms frames, each based on the text and on the frames before it.
When more text arrives, the model is given the longer text together with the frames already
made, and carries on from there. The voice never restarts, and later words get the melody of
the full sentence.
"""
import math
import re
import time

import numpy as np

from ..files import RATE

FRAME = 0.08   # seconds of sound per step
AHEAD = 0.45   # how far to run ahead of playback while the text may still change
LOW = 0.25     # with less than this in hand, making sound comes before reading new text
CUSHION = 0.15
QUIET = 0.01
MAX_FRAMES = 1200  # 96 seconds
SHORTEST = 6  # frames before the model may end a sentence


class Intro:
    """The near-silent frames a voice begins with, made once so each sentence can skip them.

    The fixed seed makes every launch sound the same. The last silent frame is left out: it can
    hold the start of this sentence's "The", which would be heard before other words.
    """

    def __init__(self, model, voice):
        sentence = LiveSentence(model.reseeded(1), voice, lambda: ("The window is open now.", True))
        next(iter(sentence))
        self.frames = sentence.frames[:max(0, sentence.first_audible - 1)]
        self._decoder = model.decoder()
        for frame in self.frames:
            self._decoder.sound(frame)

    def decoder(self):
        return self._decoder.copy()


class LiveSentence:
    """Iterate to get audio chunks. `read()` returns (text so far, finished)."""

    def __init__(self, model, voice, read, intro=None, keep=0.06):
        self.model, self.voice, self.read, self.intro, self.keep = model, voice, read, intro, keep
        self.frames, self.first_audible = [], 0

    def _begin(self, text, finished, frames):
        """Give the model the text and every frame made so far, which it takes in with its next step."""
        tokens, tail = self.model.tokens(text, finished)
        limit = math.ceil((tokens.shape[1] / 3 + 2) / FRAME) + len(frames) + 40
        memory = self.model.memory(self.voice, tokens.shape[1] + limit + 1)
        return memory, (tokens, np.concatenate([self.model.BEGINNING, *frames], axis=1)), limit, tail

    def __iter__(self):
        m = self.model
        decoder = self.intro.decoder() if self.intro else m.decoder()
        frames = self.frames = list(self.intro.frames) if self.intro else []
        text, finished = self.read()
        while not finished and len(text.split()) < 2:  # "Your" alone is easily said as "You're"
            time.sleep(0.005)
            text, finished = self.read()
        memory = None
        audible, sent, ended = None, 0.0, None
        cushion, quiet = [], 0
        while len(frames) < MAX_FRAMES - 10:
            now_text, now_finished = self.read()
            ahead = sent - (time.monotonic() - audible) if audible else 0
            if memory is not None and ended is None and ahead < LOW and self._plenty(text, sent):
                now_text, now_finished = text, finished  # take in the new text a little later
            if memory is None or (now_text, now_finished) != (text, finished):
                same = memory is not None and ended is None and now_text == text and not self._changes_prompt(text)
                text, finished = now_text, now_finished
                if not same:
                    memory, unread, limit, tail = self._begin(text, finished, frames)
                    ended = None
            if not finished:
                if ended is not None or ahead > AHEAD:
                    time.sleep(0.005)
                    continue
            frame, over = memory.next(*unread)
            unread = m.NO_TOKENS, frame
            if over and ended is None and len(frames) >= SHORTEST:
                ended = len(frames)
                if not finished:
                    continue
            if ended is not None and len(frames) >= ended + tail or len(frames) >= limit:
                break
            frames.append(frame)
            chunk = decoder.sound(frame)
            if audible is None:
                loud = np.flatnonzero(np.abs(chunk) > QUIET)
                if not len(loud):
                    continue
                chunk = chunk[max(0, loud[0] - int(self.keep * RATE)):]
                audible, self.first_audible = time.monotonic(), len(frames) - 1
            sent += len(chunk) / RATE
            quiet = 0 if np.abs(chunk).max() > QUIET * 2 else quiet + 1
            if finished and self._overran(text, sent, quiet):
                break
            if cushion is not None:  # hold the first moments, so an early restart is not heard
                cushion.append(chunk)
                if sent < CUSHION:
                    continue
                chunk, cushion = np.concatenate(cushion), None
                audible = time.monotonic()
            yield chunk
        if cushion:
            yield np.concatenate(cushion)

    @staticmethod
    def _overran(text, sent, quiet):
        """The model occasionally misses the end and starts inventing words: cut at the pause."""
        letters = len(text)
        return quiet >= 3 and sent > 0.5 + letters / 14 or sent > 1.5 + letters / 8

    @staticmethod
    def _plenty(text, sent):
        """Whether the text the model already has lasts a while longer."""
        return len(text) > sent * 18 + 18

    @staticmethod
    def _changes_prompt(text):
        return not re.search(r"[.!?\u2026]$", text)
