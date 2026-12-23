"""Follow the texts Skydive shows and report new replies while they are being written."""
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from .text import has_hebrew

SETTLE_END = 0.15  # seconds without change before text ending a sentence counts as complete
SETTLE_MID = 0.45  # ... and text that does not (a label, or a pause in the writing)
SETTLE_LONG = 1.2  # ... and Hebrew that does not: making its voice can hold up both the writing and the reading
GROWING = 4.0      # a bubble unchanged for longer than this is finished, not growing
DRAWING = 1.0      # the last letters of a text changed within this time may be half drawn
LEFT_STILL = 2.0   # seconds without change before what is left of a reply counts as a new, short reply
UNSURE = 0.6       # a reply's first words may be misread this long, while its bubble is still appearing
GONE = 0.5         # seconds off screen before a reply is over: a bubble can be blank while it is redrawn
AT_ONCE = 12       # more letters than this never appear at once while a reply is being written
REMEMBER = 60.0    # seconds after which a spoken reply that pops up again is no longer recognised
DOUBT = 0.25       # seconds to see whether text that begins like the last reply is that one popping up again
FORGET = 1.5       # seconds off screen before the same text counts as a new reply


def _key(text):
    return "".join(re.findall(r"\w", text.lower()))


def _close(a, b):
    """Equal apart from recognition jitter. Differing numbers are always different."""
    if a == b:
        return True
    if re.findall(r"\d+", a) != re.findall(r"\d+", b) or min(len(a), len(b)) < 20:
        return False
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.95


def _grew(old, new, drawing=False):
    """`new` continues `old`, whose last few letters may have been half drawn."""
    if drawing and new != old and len(new) >= len(old) >= 4 and new.startswith(old[:-2]):
        if len(new) > len(old) or not re.search(r"\d", old[-2:] + new[-2:]):
            return True
    if len(new) <= len(old):
        return False
    return new.startswith(old) or (len(old) >= 28 and _close(old[:-8], new[:len(old) - 8]))


def _left_of(old, new):
    """`new` is the beginning, or pieces of the lines, of `old`, whose bubble is going away."""
    if len(new) >= len(old):
        return False
    if old.startswith(new):
        return True
    blocks = SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks()
    return sum(b.size for b in blocks if b.size >= 2) >= 0.75 * len(new)


def _redrawn(old, new):
    """Hebrew being written is misread more, but is spoken by the sentence, so it may still be corrected."""
    shared = min(len(old), len(new))
    return (shared >= 3 and has_hebrew(old + new)
            and SequenceMatcher(None, old[:shared], new[:shared], autojunk=False).ratio() >= 0.6)


@dataclass
class _Item:
    text: str
    first: float     # when this text, or its newest unspoken part, appeared
    changed: float
    last: float
    spoken: int = 0  # letters and digits in parts already reported as complete
    line: int = 0    # number of the part being reported, 0 when none is open
    told: str = ""   # what was last reported for it
    present: bool = True
    left: str = ""   # what is still visible of it while it goes away
    left_at: float = 0.0
    blank: bool = False  # the screen has been empty since it was last whole
    over: bool = False  # another reply has taken its place
    steps: int = 0   # how many times it has grown
    stopped: bool = False  # the user does not want to hear more of it

    def rest(self):
        left = self.spoken
        for i, ch in enumerate(self.text):
            if left <= 0 and re.match(r"[\w\"\u201c'(\[$\u20ac\u00a3#@+-]", ch):
                return self.text[i:]
            left -= bool(re.match(r"\w", ch))
        return ""


class Tracker:
    def __init__(self):
        self._items = []
        self._lines = 0
        self.last_reply = ""  # the whole text of the one reported last
        self._heard = {}  # when replies that were spoken were last on screen, by their letters

    def stop(self):
        """Report nothing more of the replies on screen, even if they are still being written."""
        for item in self._items:
            item.stopped = True

    def _again(self, text, now, last=False):
        """Whether a text is (part of) a reply that was spoken lately, or of the `last` one."""
        key = _key(text)
        olds = [old for old, seen in self._heard.items() if now - seen <= REMEMBER]
        for old in olds[-1:] if last else olds:
            if old.startswith(key) or _close(old, key):
                return True
            if not last and len(key) < len(old):
                blocks = SequenceMatcher(None, old, key, autojunk=False).get_matching_blocks()
                if sum(b.size for b in blocks if b.size >= 3) >= 0.85 * len(key):
                    return True
        return False

    def seen(self, texts, now, silent=False):
        """Record every text currently on screen. `silent` marks them as already handled."""
        for item in self._items:
            item.present = False
            item.blank = item.blank or not texts
        matches = [(text, self._match(text, now)) for text in texts]
        matched = [id(item) for _, item in matches]
        for text, item in matches:
            if item is None and len(texts) == 1:
                # A new text in place of one that has only just appeared is the same reply, read better.
                item = next((i for i in self._items if id(i) not in matched and not (i.over or i.spoken)
                             and now - i.first <= UNSURE and len(_key(i.text)) <= 12), None)
                if item:
                    item.text, item.changed, item.left = text, now, ""
            if item is None:
                item = _Item(text, now, now, now)
                self._items.append(item)
                if len(_key(text)) > AT_ONCE and self._again(text, now):  # an old bubble that is shown again
                    item.spoken = len(_key(text))
            item.present, item.last = True, now
            if silent:
                item.spoken = len(_key(item.text))

    def _match(self, text, now):
        key = _key(text)
        item = self._match_whole(text, key, now)
        if item:
            item.left, item.blank = "", False
            return item
        for item in reversed(self._items):
            old, left = _key(item.text), _key(item.left)
            if item.over or not _left_of(old, key):
                continue
            if left and len(key) > len(left):  # it was going away, so growing text is the next reply
                item.over = True
                return None
            if left or not (old.startswith(key) and len(key) >= 0.6 * len(old)):
                if text != item.left:
                    item.left, item.left_at = text, now
            return item
        return None

    def _match_whole(self, text, key, now):
        for item in self._items:
            if item.over:
                continue
            old = _key(item.text)
            if now - item.changed <= GROWING and (item.stopped or not item.spoken) and _redrawn(old, key):
                if len(key) >= 0.9 * len(old):
                    if text != item.text:
                        self._grow(item, text, now)
                return item
            if now - item.changed <= GROWING:  # before _close: a few added letters are not jitter
                if _grew(old, key, now - item.changed <= DRAWING):
                    if item.spoken >= len(old):
                        item.first = now
                    self._grow(item, text, now)
                    return item
            if _close(old, key):
                if old == key and len(text) > len(item.text):  # only punctuation was added
                    item.text, item.changed = text, now
                return item
        return None

    def _grow(self, item, text, now):
        old, key = _key(item.text), _key(text)
        item.steps += len(key) > len(old)
        item.text, item.changed = text, now
        if item.steps == 1 and not item.told and len(key) - len(old) > AT_ONCE and self._again(text, now):
            item.spoken = len(key)  # an old bubble that is shown again

    def updates(self, now):
        """Report changes as (line, text so far, complete).

        A line is reported from its first whole word on, and exactly once as complete.
        """
        out = []
        for item in list(self._items):
            still = SETTLE_MID if item.blank else LEFT_STILL
            if (item.present and item.left and len(_key(item.left)) <= AT_ONCE
                    and now - item.left_at >= still):
                # It stopped going away: this is a short new reply that resembles the last one.
                item.over, item.present = True, False
                self._items.append(_Item(item.left, item.left_at, item.left_at, now))
        for item in self._items:
            rest = item.rest()
            if item.present:
                item.last = now
            if item.stopped:
                if item.line:
                    out.append((item.line, item.told, True))
                    item.line, item.told = 0, ""
                continue
            if item.present:
                ended = re.search(r"[.!?\u2026][\"'\u201d\u2019)]*$", rest)
                long = rest.count(" ") > 1 and has_hebrew(rest)
                complete = now - item.changed >= (SETTLE_END if ended else SETTLE_LONG if long else SETTLE_MID)
                text = rest.strip() if complete or ended else rest[:rest.rfind(" ") + 1].strip()
            elif now - item.last < GONE:
                continue
            else:  # gone: whatever was started is all there is
                complete, text = bool(item.line), item.told
            if not _key(text) or (text == item.told and not complete):
                continue
            if (not item.line and not item.spoken and item.steps < 2 and now - item.first < DOUBT
                    and self._again(item.text, now, last=True)):
                continue
            if not item.line:
                self._lines += 1
                item.line = self._lines
            out.append((item.line, text, complete))
            item.told, self.last_reply = text, item.text
            if complete:
                item.spoken += len(_key(text))
                item.line, item.told, item.first = 0, "", now
        for item in self._items:
            if (item.spoken or item.stopped) and item.present:
                key = _key(item.text) if item.stopped else _key(item.text)[:item.spoken]
                self._heard.pop(key, None)
                self._heard[key] = now
        self._heard = {key: seen for key, seen in self._heard.items() if now - seen <= REMEMBER}
        self._items = [i for i in self._items if now - i.last <= FORGET]
        return out
