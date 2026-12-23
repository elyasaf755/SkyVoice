"""The English voices: Kyutai Pocket TTS, and Kokoro for the ones named am_*.

Both run on the processor on purpose: other programs keeping the graphics card busy made
speech stall for seconds.
"""
import os
import time

import numpy as np

from ..files import MODELS, RATE, VOICES, RemoteFile, fetch
from ..inference import session_options
from .live import Intro, LiveSentence
from .pocket import FOLDER, Pocket

KOKORO_URL = "https://huggingface.co/fastrtc/kokoro-onnx/resolve/8d07950c9b6c87ce6809e9bba7bd494336217c2a/"
KOKORO_FILES = {  # size and checksum
    "kokoro-v1.0.onnx": (325_532_387, "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"),
    "voices-v1.0.bin": (28_214_398, "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
}
LOUDNESS = -22  # of every voice, in LUFS
OWN_LOUDNESS = {  # as each voice comes out of its model, measured over ten sentences
    "quinn": -25.7, "riley": -22.3, "casey": -22.4, "jasper": -26.4, "stella": -23.0, "helen": -25.5,
    "elise": -22.2, "tessa": -21.4, "imogen": -25.8, "nora": -23.6, "maya": -26.0, "michael": -21.4,
    "george": -20.2, "am_fenrir": -18.9, "am_puck": -18.1, "am_liam": -21.1,
}


def kokoro_files():
    return [RemoteFile(KOKORO_URL + name, MODELS / name, *facts) for name, facts in KOKORO_FILES.items()]


class EnglishVoice:
    """Loads each model when a voice first needs it. Not safe to use from two threads at once."""

    def __init__(self):
        self._pocket, self._kokoro = None, None
        self._speakers = {}

    def speak(self, read, name):
        """`read()` returns (sentence so far, finished). Yield its sound."""
        gain = 10 ** ((LOUDNESS - OWN_LOUDNESS[name]) / 20)
        if name.startswith("am_"):
            yield gain * self._speak_whole(read, name)
        else:
            voice, intro = self._speaker(name)
            for chunk in LiveSentence(self._pocket, voice, read, intro):
                yield gain * chunk

    def _speaker(self, name):
        if self._pocket is None:
            self._pocket = Pocket()
        if name not in self._speakers:
            own = VOICES / f"{name}.safetensors"
            voice = self._pocket.voice(own if own.exists() else FOLDER / own.name)
            self._speakers[name] = voice, Intro(self._pocket, voice)
        return self._speakers[name]

    def _speak_whole(self, read, name):
        """Kokoro cannot continue a sentence, so wait for all of it."""
        text, finished = read()
        while not finished:
            time.sleep(0.01)
            text, finished = read()
        if self._kokoro is None:
            from kokoro_onnx import Kokoro
            from onnxruntime import InferenceSession

            fetch("the extra voices", kokoro_files())
            model, voices = (str(MODELS / name) for name in KOKORO_FILES)
            options = session_options(min(8, os.cpu_count()))
            self._kokoro = Kokoro.from_session(
                InferenceSession(model, options, providers=["CPUExecutionProvider"]), voices)
        audio, rate = self._kokoro.create(text, voice=name, lang="en-us")
        if rate != RATE:
            raise RuntimeError(f"unexpected sample rate {rate}")
        return np.asarray(audio, dtype=np.float32).reshape(-1)
