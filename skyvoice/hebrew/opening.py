"""The first clause of a Hebrew sentence, spoken while it is still being written.

Whenever there is more text, the whole clause is made anew, and the sound goes over from the old
take into the new one where both say the same. (Letting the model continue the sound so far makes
it swallow the next sounds: it spreads the text evenly over the time.)

A slow computer would run out of sound before the next take is ready, and going over into a take after
a silence loses sounds. There every clause is made whole instead (see voice.py).
"""
import re
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..files import RATE
from .grammar import YOURS_WORD, address, clauses, count_sounds, pause_after, startable
from .prosody import LOUDNESS, join, lift_end, loudness, rise

FRAME = 3072 / 44100  # seconds of sound per frame of the model
STEPS, MORE_STEPS = 5, 8  # refinement of a take, normally and when there is time to spare
SLOW = 0.25  # seconds for a take of two words
AHEAD = 0.17  # seconds of sound handed out before it is needed
CFG = 4.0  # how closely the text and the voice are followed
LATE = 0.15  # seconds after the sound handed out within which to go over into a new take

FINISHED = re.compile(r"[.!?\u2026]$")

_maker = ThreadPoolExecutor(1)


def _work(text, steps):
    """How long a take needs, compared with an ordinary one of two short words. Found by measuring."""
    return (len(text) + 22) / 32 * (steps + 4) / (STEPS + 4)


@dataclass
class Speaker:
    style: Any
    asking: Any = None  # the same voice asking questions, if there is a sample of that

    def style_for(self, text):
        return self.asking if self.asking and text.endswith("?") else self.style


@dataclass
class Experience:
    """What one opening learns for the next ones."""
    took: float = 0.3  # seconds it takes to make two words, judging by the last take
    quick: bool = False  # whether a first take is made fast enough to start with a single word
    woman: bool = False  # whether the replies speak to a woman, as far as they have shown
    lately: deque = field(default_factory=lambda: deque(maxlen=3))  # what the last takes took

    def note(self, seconds, text, steps):
        self.took = seconds / _work(text, steps)
        self.lately.append(self.took)

    @property
    def slow(self):
        """Whether sound is made too slowly to follow a clause while it is written."""
        return len(self.lately) == 3 and sorted(self.lately)[1] > SLOW


@dataclass
class Take:
    text: str
    final: bool  # whether it was made for the finished clause
    sounds: int  # how many speech sounds the text has
    first: int  # samples between which there is speech
    last: int
    sound: np.ndarray


@dataclass
class Guess:
    """An opening made for words that are probably the first of the next reply."""
    text: str
    name: str
    opening: "Opening"
    job: Future


class Opening:
    _PROGRESS = "text", "sound", "final", "begin", "end", "sounds", "heard", "sent", "skipped"

    def __init__(self, tts, speaker, experience):
        self.tts, self.speaker, self.experience = tts, speaker, experience
        self.seed = int(np.random.default_rng().integers(1 << 30))
        self.took, self.woman = experience.took, experience.woman
        self.text, self.sound = "", None
        self.final = False
        self.begin, self.end = 0.0, 0  # frames between which there is speech
        self.sounds = 0
        self.heard = 0  # frames that have been handed out
        self.sent = 0  # samples that have been handed out
        self.skipped = 0  # samples of silence left out at the start

    def adopt(self, other):
        """Take over the sound of another opening of the same voice."""
        for name in self._PROGRESS:
            setattr(self, name, getattr(other, name))

    def resume(self, other):
        """Carry on as the other opening would have."""
        self.adopt(other)
        self.seed, self.took, self.woman = other.seed, other.took, other.woman

    def speak(self, read, guess=None, stock=None, busy=0.0):
        """Yield the sound of the first clause. `stock` holds ready-made openings by their text.

        `busy` is how many seconds of sound are still to be heard before it.
        """
        due = time.monotonic() + busy
        started = job = None
        while True:
            text, finished = read()
            parts = clauses(text)
            if not parts:
                if finished:
                    return
                time.sleep(0.005)
                continue
            clause, ready = parts[0], finished or len(parts) > 1
            guessed = guess is not None and guess.text == clause
            wanted = clause if ready else startable(clause, self.experience.quick or guessed)
            if self.sound is None:
                if not self._start(clause, wanted, ready, guess, stock or {}, due - time.monotonic()):
                    time.sleep(0.005)
                continue
            if job and job.done():
                self._go_over(job.result())
                job = None
            changed = wanted != self.text or ready and not self.final
            if ready and not changed and not job:
                yield self._take(len(self.sound), pause_after(wanted))
                return
            ahead = (self.sent - self.skipped) / RATE + (started or max(due, time.monotonic())) - time.monotonic()
            left = ahead + self.end * FRAME - self.sent / RATE
            # The later the next take is made, the more words it has, and the fewer times the
            # voice has to go over from one take into another.
            if wanted and changed and not job and (ready or left < self._soon(wanted)):
                job = self._next_take(wanted, ready, left)
            if ahead < AHEAD:
                frames = self._frames_due(running_out=started is not None and ahead < 0.03)
                if frames > self.heard:
                    self.heard = frames
                    sound = self._take(round((frames - 1) * FRAME * RATE))
                    started = started or max(due, time.monotonic())
                    yield sound
                    continue
            time.sleep(0.003)

    def _start(self, clause, wanted, ready, guess, stock, left):
        """Get the first sound, in the quickest way unless there is time. Returns whether there is any."""
        if left > self._soon(clause) and not (ready or FINISHED.search(clause)):
            return False
        if wanted and left > self._soon(wanted):
            self._go_over(self._next_take(wanted, ready, left).result())
            return True
        word = clause.split()[0]
        guessed = guess is not None and bool(wanted) and guess.text == wanted
        if word in stock and not (guessed and guess.job.done()):
            self.adopt(stock[word])
        elif guessed:
            guess.job.result()
            self.resume(guess.opening)
        elif wanted:
            self.make(wanted, ready)
        else:
            return False
        return True

    def _time_for(self, text, steps=STEPS):
        """Seconds that a take of the text will probably need."""
        return self.took * _work(text, steps)

    def _soon(self, text, steps=STEPS):
        """With so many seconds left, it is time to make a take of the text."""
        return 1.2 * self._time_for(text, steps) + 0.25

    def _next_take(self, text, ready, left):
        if text.endswith("?"):
            return _maker.submit(self._ask, text, left - 0.15)
        steps = MORE_STEPS if left > self._soon(text, MORE_STEPS) else STEPS
        return _maker.submit(self._render, text, ready, steps)

    def _frames_due(self, running_out):
        """Stop short of the end, which will sound different once more words follow it."""
        limit = self.end if running_out else max(self.end - 2, int(self.begin) + 2)
        return min(max(self.heard + 1, int(self.begin) + 3), limit)

    def _take(self, until, pause=0.0):
        """Hand out the sound up to a sample."""
        if pause:
            until = min(until, round((self.end + 1) * FRAME * RATE))
        until = max(until, self.sent)
        sound = self.sound[self.sent:until].copy()
        self.sent = until
        if pause:
            fade = min(len(sound), RATE // 100)
            sound[len(sound) - fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
            sound = np.concatenate([sound, np.zeros(int(pause * RATE), np.float32)])
        return sound

    def keep_only(self, text):
        """Forget all but the first words, whose end is estimated from their share of the sounds."""
        sounds = count_sounds(self._phonemes(text))
        cut = self.begin + (self.end - self.begin) * sounds / self.sounds
        size = round(FRAME * RATE)
        near = range(max(int(self.begin) + 3, int(cut) - 1), int(cut) + 2)
        self.end = min(near, key=lambda frame: np.abs(
            self.sound[frame * size - size // 4:frame * size + size // 4]).mean())  # the quietest spot
        self.text, self.sounds = text, sounds

    def to_arrays(self):
        """The sound and its measures, as stored in voices/*.hebrew.npz."""
        length = round((self.end + 2) * FRAME * RATE)
        sound = (self.sound[:length] * 32767).astype(np.int16)
        return sound, np.array([self.begin, self.end, self.sounds, self.skipped])

    def load(self, text, sound, numbers):
        self.text, self.sound = text, sound.astype(np.float32) / 32767
        self.begin = float(numbers[0])
        self.end, self.sounds, self.skipped = (int(numbers[i]) for i in (1, 2, 3))
        self.sent = self.skipped

    def _phonemes(self, text):
        from blue_onnx import _strip_tags_keep_spans, prepare_text_for_synthesis, tag_latin_runs

        text = tag_latin_runs(prepare_text_for_synthesis(text, lang="he", mark_slow=False), "he")
        phonemes = _strip_tags_keep_spans(self.tts.g2p.phonemize(text, lang="he"), "he")[0]
        if not (self.heard and YOURS_WORD.search(self.text)):  # a "you" that was heard stays as it was
            self.woman = self.experience.woman
        return address(text, phonemes, self.woman)

    def make(self, text, final=False):
        """Make the sound of a text, continuing what was already heard."""
        self._go_over(self._ask(text, 0) if text.endswith("?") else self._render(text, final))

    def _ask(self, text, patience):
        """Make a question that sounds like one, trying again while `patience` (in seconds) lasts."""
        began, best = time.monotonic(), None
        while True:
            take = self._render(text, True)
            tone = rise(take.sound[take.first:take.last])
            if best is None or abs(tone - 3) < abs(best[0] - 3):  # much more sounds theatrical
                best = tone, take
            if 1 < best[0] < 6 or time.monotonic() - began + self._time_for(text) > patience:
                return best[1]
            self.seed += 1

    def _render(self, text, final=False, steps=STEPS):
        began, final = time.monotonic(), final or bool(FINISHED.search(text))
        phonemes = self._phonemes(text)
        sound = self._synthesize(phonemes, self.speaker.style_for(text), steps)
        sound = np.clip(sound * LOUDNESS / max(loudness(sound, RATE), 0.02), -0.95, 0.95)
        loud = np.flatnonzero(np.abs(sound) > 0.04 * max(0.01, np.abs(sound).max()))
        first, last = (loud[0], loud[-1]) if len(loud) else (0, len(sound) - 1)
        self.experience.note(time.monotonic() - began, text, steps)
        self.took = self.experience.took
        return Take(text, final, count_sounds(phonemes), first, last, sound)

    def _synthesize(self, phonemes, style, steps):
        """Run the stages of the voice model, always from the same noise so that takes resemble each other."""
        from scipy.signal import resample_poly

        tts = self.tts
        ids, mask = tts.text_processor([phonemes], ["he"], tts.affricate_ligatures, tts.lang_tags)
        seconds = tts.dp_ort.run(None, {"text_ids": ids, "style_dp": style.dp, "text_mask": mask})[0]
        count = max(int(np.ceil(float(np.asarray(seconds).reshape(-1)[0]) / FRAME)), 4)
        size = tts.ldim * tts.chunk_compress_factor
        made = np.random.default_rng(self.seed).standard_normal((count, size)).astype(np.float32).T[None]
        text = tts.text_enc_ort.run(None, {"text_ids": ids, "style_ttl": style.ttl, "text_mask": mask})[0]
        inputs = {"text_emb": text, "style_ttl": style.ttl, "text_mask": mask,
                  "latent_mask": np.ones((1, 1, count), np.float32), "total_step": np.array([steps], np.float32)}
        if "cfg_scale" in tts._vf_inputs:
            inputs["cfg_scale"] = np.array([CFG], np.float32)
        for step in range(steps):
            made = tts.vector_est_ort.run(None, {
                **inputs, "noisy_latent": made, "current_step": np.array([step], np.float32)})[0]
        sound = tts.vocoder_ort.run(None, {"latent": tts._prepare_vocoder_latent(made)})[0].reshape(-1)
        return resample_poly(sound, RATE // 300, tts.sample_rate // 300).astype(np.float32)

    def _go_over(self, take):
        """Continue with a new take, from where the old one is at."""
        sound, last = take.sound, take.last
        start = max(0, take.first - int(0.01 * RATE))
        if self.heard:
            old, sent = self.sound[self.skipped:], self.sent - self.skipped
            here, there = join(old, sound[start:], sent, sent + int(LATE * RATE))
            here, there = here + self.skipped, there + start
            glide = min(RATE // 100, len(self.sound) - here, len(sound) - there)
            mix = np.linspace(0, 1, glide, dtype=np.float32)
            rest = sound[there:].copy()
            rest[:glide] = rest[:glide] * mix + self.sound[here:here + glide] * (1 - mix)
            sound, last = np.concatenate([self.sound[:here], rest]), last + here - there
        else:
            self.sent = self.skipped = start  # leave out the silence it begins with
            self.begin = take.first / RATE / FRAME
            self.experience.quick = self.took < 0.2
        if take.text.endswith("?"):  # only now it shows how high the end must be to follow what was heard
            asked = lift_end(sound[self.skipped:last], earliest=self.sent - self.skipped)
            sound = np.concatenate([sound[:self.skipped], asked, sound[last:]])
        self.end = max(self.heard, int(last / RATE / FRAME) + 1)
        self.text, self.final, self.sounds, self.sound = take.text, take.final, take.sounds, sound
