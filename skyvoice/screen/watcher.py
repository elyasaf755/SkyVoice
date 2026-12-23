"""Following Skydive's replies on every display."""
import logging
import time

from ..replies import Tracker
from .mirror import Mirror
from .overlay import PROCESS, displays, find_layers
from .reading import TextReader, drawings

log = logging.getLogger(__name__)


class Watcher:
    """Follows Skydive's replies. Call `tick()` often.

    `on_reply(line, text, complete)` is called as each reply is written: with the same line
    number and longer text each time, and a last time with complete=True.
    """

    RENEW = 600  # seconds after which an idle mirror is replaced, in case the display changed

    def __init__(self, on_reply, process=PROCESS):
        self._on_reply, self._process = on_reply, process
        self.reader, self._tracker = TextReader(), Tracker()
        self._mirrors, self._texts = {}, {}  # by display rectangle
        self._unsure = {}  # frames that should be read once more, also by display rectangle
        self._next_scan, self._next_upkeep = 0.0, 0.0
        self._silent = set(find_layers(process))  # already on screen when SkyVoice started
        self._upkeep()

    def tick(self):
        now = time.monotonic()
        if now >= self._next_scan:
            self._next_scan = now + 0.05
            self._scan(now)
        changed = False
        for rect, mirror in self._mirrors.items():
            frame, unsure = mirror.take(), self._unsure.pop(rect, None)
            frame = unsure if frame is None else frame
            if frame is None or mirror.source is None:
                continue
            self.reader.unsure = False
            self._texts[rect] = [t for t in map(self.reader.read, drawings(frame)) if t]
            if self.reader.unsure:
                self._unsure[rect] = frame
            changed = True
            if mirror.source in self._silent:
                # Its first frames can still be blank.
                if self._texts[rect] or now - mirror.attached > 1.5:
                    self._silent.discard(mirror.source)
                if now - mirror.attached <= 1.5:
                    self._tracker.seen(self._all(), now, silent=True)
        if changed:
            # Time spent on a slow read is not a pause in the writing.
            self._tracker.seen(self._all(), max(now, time.monotonic() - 0.1))
        for line, text, complete in self._tracker.updates(now):
            self._on_reply(line, text, complete)
        if now >= self._next_upkeep and not self.active:
            self._next_upkeep = now + 5
            self._upkeep()

    @property
    def last_reply(self):
        return self._tracker.last_reply

    def stop(self):
        """Report nothing more of the replies that are on screen now."""
        self._tracker.stop()

    @property
    def active(self):
        """Whether Skydive currently has a reply layer up."""
        return any(m.source for m in self._mirrors.values())

    def _all(self):
        return [t for texts in self._texts.values() for t in texts]

    def _upkeep(self):
        """Keep one fresh, unattached mirror ready for every display."""
        connected = displays()
        for rect in set(self._mirrors) | connected:
            mirror = self._mirrors.get(rect)
            if mirror and rect in connected and not mirror.dead and time.monotonic() - mirror.made < self.RENEW:
                continue
            if mirror:
                self._mirrors.pop(rect).close()
            if rect in connected:
                self._prepare(rect)

    def _prepare(self, rect):
        try:
            self._mirrors[rect] = Mirror(rect)
        except Exception as error:
            log.warning("could not prepare display %s: %s", rect, error)

    def _scan(self, now):
        layers = {rect: hwnd for hwnd, rect in find_layers(self._process).items()}
        for rect, mirror in list(self._mirrors.items()):
            if mirror.source and (layers.get(rect) != mirror.source or mirror.dead):
                mirror.detach()
                self._texts.pop(rect, None)
                self._tracker.seen(self._all(), now)
        for rect, hwnd in layers.items():
            mirror = self._mirrors.get(rect)
            if mirror and mirror.source == hwnd:
                continue
            if mirror is None or mirror.dead:
                if mirror:
                    self._mirrors.pop(rect).close()
                self._prepare(rect)
                mirror = self._mirrors.get(rect)
            try:
                if mirror:
                    mirror.attach(hwnd)
                    log.info("watching Skydive's reply layer")
            except OSError as error:  # the layer can vanish at this moment; retried shortly
                mirror.detach()
                log.info("could not watch layer yet: %s", error)

    def close(self):
        for mirror in self._mirrors.values():
            mirror.close()
        self._mirrors.clear()
