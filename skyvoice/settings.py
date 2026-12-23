"""The user's choices, kept in settings.json."""
import json
import logging
import time
from contextlib import suppress
from dataclasses import asdict, dataclass, fields

from .files import DATA

PATH = DATA / "settings.json"
log = logging.getLogger(__name__)
VOICE_LABELS = {
    "quinn": "Quinn (calm, smooth)",
    "riley": "Riley (podcast host)",
    "casey": "Casey (warm, upbeat)",
    "jasper": "Jasper (male, warm and confident)",
    "stella": "Stella (female, low and velvety)",
    "helen": "Helen (female, rich and composed)",
    "elise": "Elise (female, soft and gentle)",
    "tessa": "Tessa (female, witty and playful)",
    "imogen": "Imogen (female, British)",
    "nora": "Nora (female, warm and grounded)",
    "maya": "Maya (female, bright and friendly)",
    "michael": "Michael (American)",
    "george": "George (American, asks questions well)",
    "am_fenrir": "Fenrir (American, lively)",
    "am_puck": "Puck (American, lively)",
    "am_liam": "Liam (American, quick)",
}


def _replace(part, path):
    """Windows refuses this while another program, such as a virus scanner, reads the old file."""
    for _ in range(5):
        with suppress(PermissionError):
            return part.replace(path)
        time.sleep(0.05)
    return part.replace(path)


@dataclass
class Settings:
    voice: str = "quinn"
    volume: float = 1.0
    hebrew: bool = False
    whole_phrases: bool = False  # Hebrew starts later, but flows better

    @classmethod
    def load(cls, path=PATH):
        """Read the saved settings; anything missing or unusable gets its default."""
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        known = {field.name for field in fields(cls)}
        saved = saved if isinstance(saved, dict) else {}
        settings = cls(**{name: value for name, value in saved.items() if name in known})
        if settings.voice not in VOICE_LABELS:
            settings.voice = cls.voice
        if type(settings.volume) not in (int, float) or not 0 <= settings.volume <= 1:
            settings.volume = cls.volume
        for name in "hebrew", "whole_phrases":
            if type(getattr(settings, name)) is not bool:
                setattr(settings, name, getattr(cls, name))
        return settings

    def save(self, path=PATH):
        """Write the settings, or carry on without: they still hold until SkyVoice closes."""
        part = path.with_suffix(".part")
        try:
            part.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
            _replace(part, path)  # at once, so that a full disk cannot leave half a file
        except OSError as error:
            log.warning("could not save the settings: %s", type(error).__name__)
            with suppress(OSError):
                part.unlink()
