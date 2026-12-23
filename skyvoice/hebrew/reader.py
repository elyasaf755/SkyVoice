"""Reading Hebrew off the screen, which Windows' text recognition cannot do.

A tiny model spots which bubbles are Hebrew and a larger one reads those. It is good at words but
drops digits, so numbers are checked against Windows, which reads them well. If the two cannot be
matched up, a slower and more accurate model reads the line.
"""
import re
import time
from collections import OrderedDict
from difflib import SequenceMatcher

import numpy as np

from ..text import HEBREW_LETTER, has_hebrew, join_lines
from .lines import begins_with, inked_columns, model_input, model_width, text_lines, word_starts
from .models import ALPHABET, DECODER, ENCODER, OCR, READER, SPOTTER, fetch_all, ocr_session

LONG = 0.35  # seconds of reading that a voice which is speaking already should not have to wait for
_NUMBER = re.compile(r"\d(?:[\d.,:/]*\d)?%?")
_ASKING = re.compile(r"(?:מה|איך|האם|מתי|איפה|למה|מי|איזה|איזו|כמה|רוצה|תרצה|תרצי|אפשר) ")


def check_numbers(text, windows):
    """Correct the numbers in a Hebrew line from what Windows read, or None if they cannot be matched up."""
    if re.search(r"\b\u05d5-\d", text):
        windows = re.sub(r"(?<=\d)-1\b", "", windows)  # the word "and" before a number, taken for a 1
    words = [w for w in windows.split() if not re.search(r"[^\W\d_]", w)]
    right = [n for w in words for n in _NUMBER.findall(w)]
    if _NUMBER.findall(text) == right:
        return text
    right.reverse()  # Windows reads from left to right, Hebrew runs the other way
    if len(_NUMBER.findall(text)) != len(right):
        return None
    return _NUMBER.sub(lambda _: right.pop(0), text)


def check_english(text, windows):
    """Correct the English words in a Hebrew line, which Windows reads better, if both saw nearly the same."""
    seen = re.findall(r"[A-Za-z]{3,}", windows)

    def better(match):
        word = match.group()
        alike = [(SequenceMatcher(None, word.lower(), s.lower(), autojunk=False).ratio(), s) for s in seen]
        ratio, best = max(alike, default=(0, word))
        return best if ratio >= 0.75 else word

    return re.sub(r"[A-Za-z]{3,}", better, text)


def _alike(a, b):
    a, b = (re.sub(r"[^a-z0-9]", "", t.lower()) for t in (a, b))
    return bool(a) and SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.6


class HebrewReader:
    """Reads the Hebrew drawings and leaves the others to Windows' text recognition."""

    def __init__(self):
        fetch_all()
        self._alphabet = ["", *(OCR / ALPHABET).read_text(encoding="utf-8").split("\n")[:120], " "]
        self._spotter, self._reader = ocr_session(SPOTTER, 4), ocr_session(READER, 6)
        self._encoder, self._decoder = ocr_session(ENCODER, 8), ocr_session(DECODER, 4)
        self._known = OrderedDict()  # lines read lately: most of a growing bubble stays the same
        self._growing = None  # the last line read, and its text
        self.on_guess = None  # called with a quick guess at the first words of a reply, before they are read
        self._last = 0.0  # when Hebrew was last seen
        self._pace = 0.0  # seconds that the larger model takes per column of its input
        self.unsure = False  # whether the drawing should be read once more, to correct it

    def read(self, crop, key, windows):
        """The text of a drawing, or None if it is not in Hebrew. `windows` is Windows' own reader."""
        lines = text_lines(crop, key)
        self.unsure = False
        grown = any(self._kept(line)[1] for line in lines)  # a line begins with words that were read already
        spotted = "" if grown else "".join(self._once(self._quick, line, self._spotter) for line in lines)
        if not grown and len(HEBREW_LETTER.findall(spotted)) < 2:
            # Windows turns Hebrew into nonsense like "N nnl", so it is English only if the tiny model agrees.
            if len(spotted) > 1 and _alike(spotted, windows(crop)):
                return None
            letters = "".join(self._once(self._quick, line, self._reader) for line in lines)
            hebrew = len(HEBREW_LETTER.findall(letters))
            if not hebrew or hebrew < len(re.findall(r"[A-Za-z]", letters)):
                return None
        now = time.monotonic()
        if self.on_guess and now - self._last > 0.8 and len(lines) == 1 and (guess := self._guess(lines[0])):
            self.on_guess(guess)
        self._last = now
        texts = [self._once(self._read, line, windows) for line in lines[:-1]]
        text = self._once(self._line, lines[-1], windows)
        if re.search(r"[.!?\u2026]$", text):  # finished: read it once more as a whole, to correct what was kept
            put_off = "put off", lines[-1].shape, lines[-1].tobytes()
            # On a slow computer the new words are told first, and the rest is corrected when it is read again.
            self.unsure = put_off not in self._known and self._pace * model_width(lines[-1]) > LONG
            if self.unsure:
                self._known[put_off] = True
            else:
                text = self._once(self._read, lines[-1], windows)
        texts.append(text)
        widest = max(line.shape[1] for line in lines)
        for i in range(1, len(lines)):
            if self._begins_anew(lines[i - 1], texts[i - 1], lines[i], texts[i], widest):
                texts[i - 1] += "."
        return join_lines(texts)

    @staticmethod
    def _begins_anew(before, text, line, following, widest):
        """Whether a line starts a new sentence though the one before it has no full stop."""
        words = following.split()
        if len(words) < 2 or not text or not (text[-1].isalnum() or text[-1] in "'\"%)"):
            return False
        if len(text.split()) > 2 and _ASKING.match(following):
            return True
        starts = word_starts(line, len(words))
        # Its first word would have fitted on the line before.
        return bool(starts) and before.shape[1] + starts[1] + before.shape[0] // 2 < widest

    def _guess(self, line):
        """What the tiny model makes of the finished words of a line: right four times out of five."""
        gaps = np.sort(-np.diff(inked_columns(line)[::-1]))[::-1]
        if len(gaps) < 6:
            return ""
        spaces = int(np.argmax(gaps[:4] / gaps[1:5]))  # where the widest gaps stand out most
        starts = word_starts(line, spaces + 2) if gaps[0] > 0.15 * line.shape[0] else [0]
        if not starts:
            return ""
        words, edges = [], [line.shape[1] - s for s in starts] + [0]
        for right, left in zip(edges, edges[1:]):
            word = line[:, left:right]
            inked = inked_columns(word)
            words.append(self._quick(word[:, max(0, inked[0] - 3):inked[-1] + 4], self._spotter))
        return " ".join(words if re.search(r"[.!?]$", words[-1]) else words[:-1])

    def _once(self, how, line, helper):
        name = how, helper, line.shape, line.tobytes()
        if name not in self._known:
            self._known[name] = how(line, helper)
            if len(self._known) > 200:
                self._known.popitem(last=False)
        self._known.move_to_end(name)
        return self._known[name]

    def _quick(self, line, model):
        began = time.monotonic()
        best = model(model_input(line))[0].argmax(axis=-1)
        if model is self._reader:
            self._pace = (time.monotonic() - began) / max(200, model_width(line))
        new = best[np.r_[True, best[1:] != best[:-1]] & (best != 0)]  # drop repeats and blanks
        return "".join(self._alphabet[i] for i in new)

    def _line(self, line, windows):
        """Read a line, or only its new words if it is the last one with more written."""
        kept, width = self._kept(line)
        if width:
            left = line[:, :line.shape[1] - width]
            left = left[:, max(0, inked_columns(left)[0] - 4):]
            text = f"{kept} {self._read(left, windows)}"
        if not width or word_starts(line, len(text.split())) is None:  # nothing kept, or a word was missed
            text = self._read(line, windows)
        self._growing = line, text
        return text

    def _kept(self, line):
        """The words of the last line that this one begins with, and their width."""
        if self._growing:
            old, text = self._growing
            words = text.split()
            starts = word_starts(old, len(words))
            count = len(words) - 1  # its last word may have been half written
            # Between words in English letters the order is the other way round: never cut there.
            while count > 0 and not (has_hebrew(words[count - 1]) and has_hebrew(words[count])):
                count -= 1
            if count > 0 and starts and begins_with(line, old, starts[count]):
                if len(inked_columns(line[:, :line.shape[1] - starts[count]])):
                    return " ".join(words[:count]), starts[count]
        return "", 0

    def _read(self, line, windows):
        text = self._once(self._quick, line, self._reader)
        seen = windows(np.repeat(line[..., None], 3, axis=2))
        text = check_numbers(text, seen)
        if text is None or text.endswith("\u05d5\u05df?"):  # the quick model often sees a letter too many there
            text = self._careful(line)
        text = check_english(text, seen)
        text = re.sub(r"[\u05f4\u201c\u201d]|(?<=[\u05d0-\u05ea])''", '"', text)
        text = re.sub(r"[\u05f3\u2018\u2019]", "'", text)
        return re.sub(r"\s+", " ", text).strip()

    def _careful(self, line):
        """Letter by letter, each one based on the picture and the letters before it."""
        picture, letters = self._encoder(model_input(line)), [2]  # 2 begins a text, 3 ends it
        while len(letters) < 120:
            letter = int(self._decoder(picture, np.array([letters], np.int64))[0].argmax())
            if letter == 3:
                break
            letters.append(letter)
        text = "".join(self._alphabet[i - 3] for i in letters[1:] if i > 3)
        text = re.sub(rf"% ({_NUMBER.pattern})", r"\1%", text)
        return re.sub(r"(\b[\u05d0-\u05ea]) -(?=\d)", r"\1-", text)
