"""Lines of JSON between SkyVoice.exe and this process."""
import json
import logging
import queue
import threading

log = logging.getLogger(__name__)


class Channel:
    def __init__(self, source, target):
        self.commands = queue.Queue()
        self._source, self._target = source, target
        self._lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self._source:
            try:
                self.commands.put(json.loads(line))
            except ValueError:
                log.warning("ignored a command that is not JSON")
        self.commands.put({"do": "quit"})

    def send(self, event, **values):
        with self._lock:
            try:
                self._target.write(json.dumps({"event": event, **values}) + "\n")
                self._target.flush()
            except OSError:
                pass  # the window is gone, which ends the input as well
