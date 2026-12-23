"""Kyutai Pocket TTS on ONNX Runtime. `tools/convert.py` makes the files that this needs.

It has two parts. One gets words and the frames made so far, and makes the next frame. The other turns
each frame into 80 ms of sound.
"""
import copy

import numpy as np
from onnxruntime import InferenceSession
from safetensors.numpy import load_file
from tokenizers import Tokenizer

from ..files import VOICES
from ..inference import session_options

FOLDER = VOICES / "pocket"
THREADS = 2  # four begin 6 ms sooner, for half as much work again
TEMPERATURE = 0.3
THE_END = -4.0  # above this, the model means that the sentence is over
STEPS = 16  # of the sound part, in a frame
PLAIN_QUOTES = str.maketrans("\u2018\u2019", "''")


class Pocket:
    NO_TOKENS = np.zeros((1, 0), np.int64)
    BEGINNING = np.full((1, 1, 32), np.nan, np.float32)

    def __init__(self, folder=FOLDER):
        if not (folder / "language.onnx").exists():
            raise FileNotFoundError(f"{folder} is missing: run tools/convert.py")
        self.language, self.sound = (
            InferenceSession(folder / f"{part}.onnx", session_options(THREADS), providers=["CPUExecutionProvider"])
            for part in ("language", "sound"))
        self.random = self._noise()
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))

    @classmethod
    def _noise(cls, seed=None):
        generator = np.random.default_rng(seed)
        while True:
            yield generator.standard_normal((1, cls.BEGINNING.shape[2]), np.float32)

    def reseeded(self, seed):
        """The same model, but always with the same random numbers."""
        other = copy.copy(self)
        other.random = self._noise(seed)
        return other

    def voice(self, path):
        """How a prepared voice sounds: what the model remembers after hearing it."""
        parts = load_file(path)
        layers = range(sum(name.endswith("/cache") for name in parts))
        length = int(parts["transformer.layers.0.self_attn/offset"][0])
        return [parts[f"transformer.layers.{layer}.self_attn/cache"][kind, :, :length]
                for layer in layers for kind in (0, 1)]

    def tokens(self, text, finished):
        """The words as numbers, and how many frames still follow after the model says that it is done."""
        text = " ".join(text.translate(PLAIN_QUOTES).split())
        text = text[0].upper() + text[1:]
        if finished:
            text = _with_final_mark(text)
        return np.array([self._tokenizer.encode(text).ids], np.int64), 5 if len(text.split()) <= 4 else 3

    def memory(self, voice, room):
        return Memory(self, voice, room)

    def decoder(self):
        return Decoder(self)


def _with_final_mark(text):
    """The model expects a sentence to end with one, and may repeat or mispronounce the last word otherwise."""
    words = text.rstrip("\"'\u201d\u2019)]\u00bb ")
    closing = text[len(words):].strip()
    if not words or words[-1] in ".!?\u2026":
        return text
    if words[-1] in ",;:-\u2013\u2014":
        return words.rstrip(",;:-\u2013\u2014 ") + "." + closing
    return text + "."


class Memory:
    """What the model has read and said in a sentence, with room for that many more tokens and frames."""

    def __init__(self, model, voice, room):
        self._model, self._length = model, voice[0].shape[1]
        self._names = [part.name for part in model.language.get_inputs()[3:]]
        self._parts = [np.empty((1, self._length + room, *part.shape[2:]), np.float32) for part in voice]
        for part, start in zip(self._parts, voice):
            part[:, :self._length] = start

    def next(self, tokens, frames):
        """Add these, and return the frame that follows, and whether the sentence is over."""
        noise = next(self._model.random) * np.float32(TEMPERATURE ** 0.5)
        frame, end, *new = self._model.language.run(None, {
            "tokens": tokens, "frames": frames, "noise": noise,
            **{name: part[:, :self._length] for name, part in zip(self._names, self._parts)}})
        before, self._length = self._length, self._length + new[0].shape[1]
        for part, added in zip(self._parts, new):
            part[:, before:self._length] = added
        return frame, end.item() > THE_END


class Decoder:
    """Turns frames into sound, each based on those before it."""

    def __init__(self, model):
        self._session, self._position = model.sound, 0
        parts = model.sound.get_inputs()[2:]
        self._names = [part.name for part in parts]
        self._memory = [np.zeros([size if isinstance(size, int) else 0 for size in part.shape], np.float32) for part in parts]

    def copy(self):
        return copy.copy(self)

    def sound(self, frame):
        chunk, *self._memory = self._session.run(None, {
            "frame": frame, "position": np.array(self._position), **dict(zip(self._names, self._memory))})
        self._position += STEPS
        return chunk
