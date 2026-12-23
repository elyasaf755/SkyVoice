"""Where things are kept, and downloading model files.

An installed SkyVoice keeps everything it writes in one folder of its own, given by SKYVOICE_DATA, so
that uninstalling can remove all of it. Run from its source, it uses the project folder.
"""
import hashlib
import logging
import os
import shutil
import ssl
import time
import urllib.request
from pathlib import Path
from typing import NamedTuple

import certifi

ROOT = Path(__file__).resolve().parent.parent
INSTALLED = "SKYVOICE_DATA" in os.environ
DATA = Path(os.environ.get("SKYVOICE_DATA", ROOT))
MODELS = DATA / "models"
VOICES = ROOT / "voices"
RATE = 24000  # samples per second of all speech in the program

log = logging.getLogger(__name__)
_listeners = []


def keep_to_data_folder():
    """Make the libraries write their temporary files there too. Call before importing them."""
    if not INSTALLED:
        return
    temporary = DATA / "skyvoice-temp"
    shutil.rmtree(temporary, ignore_errors=True)  # libraries leave files behind
    temporary.mkdir(parents=True, exist_ok=True)
    os.environ.update({"TEMP": str(temporary), "TMP": str(temporary), "XDG_CACHE_HOME": str(DATA / "cache")})


def on_progress(listener):
    """Call `listener(title, bytes so far, bytes in total)` during downloads, with 0 of 0 if one fails."""
    _listeners.append(listener)


def _report(title, done, total):
    for listener in _listeners:
        listener(title, done, total)


def _certificates():
    """Trust what Windows trusts, plus the usual public authorities.

    A new Windows adds most authorities only when one of its own programs first needs them.
    """
    context = ssl.create_default_context()
    context.load_verify_locations(certifi.where())
    return context


class RemoteFile(NamedTuple):
    url: str
    path: Path
    size: int
    sha256: str

    def exists(self):
        return self.path.exists()

    def download(self, advance):
        """Save and verify the file, calling `advance(bytes)` for each part that arrives."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        digest = hashlib.sha256()
        request = urllib.request.urlopen(self.url, timeout=30, context=_certificates())
        with request as source, part.open("wb") as file:
            while block := source.read1(1 << 20):  # what has arrived, even if it is slow
                file.write(block)
                digest.update(block)
                advance(len(block))
        if digest.hexdigest() != self.sha256:
            part.unlink()
            raise RuntimeError(f"{self.path.name} did not download correctly")
        part.replace(self.path)


def fetch(title, files):
    """Download the files that are not there yet, reported as one download."""
    missing = [file for file in files if not file.exists()]
    total, done, told = sum(file.size for file in missing), 0, time.monotonic()

    def advance(count):
        nonlocal done, told
        done = min(done + count, total)
        if done == total or time.monotonic() - told > 0.1:
            told = time.monotonic()
            _report(title, done, total)

    try:
        for file in missing:
            log.info("downloading a file of %.0f MB for %s", file.size / 1e6, title)
            file.download(advance)
    except Exception:
        _report(title, 0, 0)
        raise
