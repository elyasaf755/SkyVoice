"""Run SkyVoice without its window.

    python -m skyvoice --say "text"        speak one line and exit
    python -m skyvoice --download hebrew   get the files that a feature needs
    python -m skyvoice --engine            work for SkyVoice.exe (see engine.py)
"""
import argparse
import logging
import logging.handlers
import os
import sys

from . import system
from .channel import Channel
from .files import DATA, fetch, keep_to_data_folder, on_progress
from .settings import Settings
from .text import has_hebrew

FEATURES = "hebrew", "kokoro"
log = logging.getLogger("skyvoice")


def start_logging():
    """Log SkyVoice's own messages only: those of libraries can quote the text being spoken."""
    DATA.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        DATA / "skyvoice.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False


def say(text):
    from .speech.voice import Voice

    settings = Settings.load()
    voice = Voice(settings.voice, settings.volume)
    if has_hebrew(text):
        from .hebrew.voice import HebrewVoice

        voice.hebrew = HebrewVoice()
    voice.load()
    voice.say(text)
    voice.start()
    voice.wait()
    voice.close()


def download(features, channel):
    """Get everything the features need, so that they also start without the internet."""
    from .hebrew import models
    from .speech import english

    sources = {"hebrew": models.files, "kokoro": english.kokoro_files}
    preparations = {"hebrew": models.pronouncer}
    missing = {feature: [file for file in sources[feature]() if not file.exists()] for feature in features}
    total, before = sum(file.size for files in missing.values() for file in files), 0
    on_progress(lambda feature, done, _: channel.send("progress", feature=feature, done=before + done, total=total))
    for feature, files in missing.items():
        fetch(feature, files)
        before += sum(file.size for file in files)
    for feature in features:
        if feature in preparations:
            channel.send("preparing", feature=feature)
            preparations[feature]()
    channel.send("done")


def run_engine(channel):
    if not system.claim_single_instance():
        channel.send("failed", message="Another SkyVoice is already running.")
        return
    system.run_at_full_speed()
    from .engine import Engine

    Engine(channel).run()
    logging.shutdown()
    os._exit(0)  # Windows' text recognition can crash while Python unloads it


def main():
    parser = argparse.ArgumentParser(prog="skyvoice")
    task = parser.add_mutually_exclusive_group(required=True)
    task.add_argument("--say", metavar="TEXT", help="speak one line and exit")
    task.add_argument("--download", nargs="+", choices=FEATURES, help="get the files that features need")
    task.add_argument("--engine", action="store_true", help="follow Skydive, controlled over the standard streams")
    args = parser.parse_args()

    system.save_resources()
    keep_to_data_folder()
    start_logging()
    system.see_real_pixels()
    if args.say:
        say(args.say)
        return
    channel = Channel(*system.take_standard_streams())
    try:
        download(args.download, channel) if args.download else run_engine(channel)
    except system.MissingPart as error:
        log.error("%s", error)
        channel.send("failed", message=str(error))
        sys.exit(1)
    except Exception as error:
        log.exception("SkyVoice stopped")
        channel.send("failed", message="If a voice or language still had to be downloaded, check your internet "
                                     f"connection. Otherwise, see {DATA / 'skyvoice.log'} ({type(error).__name__}).")
        sys.exit(1)


if __name__ == "__main__":
    main()
