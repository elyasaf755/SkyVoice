"""Speaking Hebrew with BlueV3, in the voice of our own samples where there is one.

The model makes a stretch of speech at once rather than word by word, so a sentence is spoken
clause by clause, each made while the one before is heard. The first starts after two words, and
is remade as more are written (see opening.py).
"""
import re
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from ..files import RATE, VOICES
from ..inference import session_options
from .grammar import address, clauses, pause_after, startable, to_a_woman
from .models import BLUE, STANDARD, fetch_all, pronouncer
from .opening import MORE_STEPS, Experience, Guess, Opening, Speaker
from .prosody import LOUDNESS, lift_end, loudness


class HebrewVoice:
    def __init__(self):
        fetch_all()
        from blue_onnx import BlueTTS
        from renikud_onnx import G2P

        self._model = BlueTTS(str(BLUE / "onnx"), style_json=str(BLUE / STANDARD))
        self._model.tts.g2p.renikud = G2P(pronouncer(), session_options=session_options(6))
        self._calm_threads()
        self._speakers, self._stock = {}, {}
        self._experience = Experience()
        self._address_consistently()
        self._helper, self._guess = ThreadPoolExecutor(1), None
        self.whole_phrases = False  # whether to make each clause at once, although it starts later

    def _calm_threads(self):
        """As loaded, the waiting threads of each part get in the way of the next: twice as slow."""
        for part in ("dp_ort", "text_enc_ort", "vector_est_ort", "vocoder_ort"):
            session = getattr(self._model.tts, part)
            setattr(self._model.tts, part, type(session)(
                session._model_path, session_options(6), providers=["CPUExecutionProvider"]))

    def _address_consistently(self):
        """Make the model say every "you" to the person that the replies have shown."""
        pronounce = self._model.tts.g2p.phonemize

        def phonemize(text, **options):
            shown = to_a_woman(text)
            if shown is not None:
                self._experience.woman = shown
            return address(text, pronounce(text, **options), self._experience.woman)

        self._model.tts.g2p.phonemize = phonemize

    def warm_up(self, name):
        for _ in range(4):  # the first time says nothing about how fast the computer is
            for _ in self.speak(lambda: ("שלום.", True), name):
                pass

    def prepare(self, text, name):
        """Start making the voice for words that are probably the first of the next reply."""
        words = text.split()
        if self._waits or words and words[0] in self.openers(name):
            return
        if clauses(text)[:1] == [text] and startable(text, True) == text:
            opening = self.new_opening(name)
            self._guess = Guess(text, name, opening, self._helper.submit(opening.make, text))

    @property
    def _waits(self):
        return self.whole_phrases or self._experience.slow

    def speak(self, read, name, busy=0.0):
        """`read()` returns (sentence so far, finished). Yield its sound, clause by clause.

        `busy` is how many seconds of sound are still to be heard before it.
        """
        index, made_for, sound = 0, None, None
        if not self._waits:
            yield from self._open(read, name, busy)
            index = 1
        while True:
            text, finished = read()
            parts = clauses(text)
            if index >= len(parts):
                if finished:
                    return
                time.sleep(0.005)
                continue
            clause = parts[index]
            ready = finished or index < len(parts) - 1
            # One that looks finished is made already, before it is certain that nothing follows.
            if made_for != clause and (ready or re.search(r"[.!?\u2026]$", clause)):
                made_for, sound = clause, self.render(clause, name)
            elif ready:
                yield sound
                index += 1
            else:
                time.sleep(0.005)

    def _open(self, read, name, busy=0.0):
        guess, self._guess = self._guess, None
        if guess and guess.name != name:
            guess = None
        yield from self.new_opening(name).speak(read, guess, self.openers(name), busy)

    def new_opening(self, name):
        return Opening(self._model.tts, self._speaker(name), self._experience)

    def openers(self, name):
        """Ready-made beginnings of a voice by their text (made by tools/hebrew_openers.py)."""
        if name not in self._stock:
            stock = {}
            file = VOICES / f"{name}.hebrew.npz"
            if file.exists():
                with np.load(file) as saved:
                    for i, text in enumerate(map(str, saved["texts"])):
                        stock[text] = self.new_opening(name)
                        stock[text].load(text, saved[f"sound{i}"], saved[f"numbers{i}"])
            self._stock[name] = stock
        return self._stock[name]

    def _speaker(self, name):
        if name not in self._speakers:
            self._speakers[name] = self._load_speaker(name)
        return self._speakers[name]

    def _load_speaker(self, name):
        sample = VOICES / f"{name}.wav"
        if not sample.exists():
            return Speaker(self._model.style)
        # The model takes the melody from the sample too, so livelier ones are used where they exist.
        lively, asks = VOICES / f"{name}.hebrew.wav", VOICES / f"{name}.asks.wav"
        return Speaker(*(self._model.voice_from_wav(str(file)) if file.exists() else None
                         for file in (lively if lively.exists() else sample, asks)))

    def render(self, text, name):
        """The sound of a whole clause, with the pause that follows it."""
        from scipy.signal import resample_poly

        speaker, began = self._speaker(name), time.monotonic()
        audio, rate = self._model.synthesize(text, "he", total_step=MORE_STEPS, style=speaker.style_for(text))
        self._experience.note(time.monotonic() - began, text, MORE_STEPS)
        audio = resample_poly(audio, RATE // 300, rate // 300).astype(np.float32)
        audio *= LOUDNESS / max(loudness(audio, RATE), 0.02)
        audio /= max(1.0, float(np.abs(audio).max()) / 0.95)
        # The model surrounds speech with up to a second of silence: leave a natural pause.
        heard = np.flatnonzero(np.abs(audio) > 0.04 * np.abs(audio).max(initial=0.01))
        if not len(heard):
            return audio[:0]
        audio = audio[max(0, heard[0] - int(0.04 * RATE)):heard[-1] + int(0.08 * RATE)]
        fade = np.linspace(0, 1, RATE // 100, dtype=np.float32)
        if len(audio) > 2 * len(fade):
            audio[:len(fade)] *= fade
            audio[-len(fade):] *= fade[::-1]
        if text.endswith("?"):
            audio = lift_end(audio)
        return np.concatenate([audio, np.zeros(int(pause_after(text) * RATE), np.float32)])
