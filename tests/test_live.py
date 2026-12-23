import itertools
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from skyvoice.files import VOICES
from skyvoice.settings import VOICE_LABELS
from skyvoice.speech import english, live, pocket


class FakeSession:
    """Answers with the length of each part of the memory that it was given, and with one new step in each."""

    def __init__(self, inputs):
        self._inputs = [SimpleNamespace(name=name, shape=shape) for name, shape in inputs.items()]
        self.given = []

    def get_inputs(self):
        return self._inputs

    def run(self, _, given):
        self.given.append(given)
        frame, end, new = np.zeros((1, 1, 32), np.float32), np.array([[-9.0]]), np.ones((1, 1, 2, 2), np.float32)
        return [frame, end, new, new] if "tokens" in given else [frame.reshape(-1), new]


class ModelMemory(unittest.TestCase):
    def setUp(self):
        self.model = SimpleNamespace(
            random=itertools.repeat(np.zeros((1, 32), np.float32)),
            language=FakeSession({"tokens": [], "frames": [], "noise": [], "keys0": [], "values0": []}),
            sound=FakeSession({"frame": [], "position": [], "keys0": [1, "length", 2, 2]}))

    def test_each_step_sees_the_voice_and_all_steps_before_it(self):
        voice = [np.full((1, 3, 2, 2), 7, np.float32)] * 2
        memory = pocket.Memory(self.model, voice, room=2)
        for _ in range(2):
            _, over = memory.next(pocket.Pocket.NO_TOKENS, pocket.Pocket.BEGINNING)
            self.assertFalse(over)
        self.assertEqual([call["keys0"].shape[1] for call in self.model.language.given], [3, 4])
        self.assertEqual(self.model.language.given[1]["keys0"][0, :, 0, 0].tolist(), [7, 7, 7, 1])
        self.assertEqual(voice[0].shape[1], 3)

    def test_a_copied_decoder_goes_on_by_itself(self):
        first = pocket.Decoder(self.model)
        first.sound(None)
        first.copy().sound(None)
        first.sound(None)
        self.assertEqual([int(call["position"]) for call in self.model.sound.given], [0, 16, 16])
        self.assertEqual([call["keys0"].shape[1] for call in self.model.sound.given], [0, 1, 1])


class SentenceEnds(unittest.TestCase):
    def test_a_missing_mark_is_added(self):
        for text, expected in (("Yes", "Yes."), ("Really?", "Really?"), ('He said "no"', 'He said "no".'), ('"Hi."', '"Hi."'),
                               ("First,", "First."), ("Open this: ", "Open this."), ("...", "...")):
            with self.subTest(text):
                self.assertEqual(pocket._with_final_mark(text), expected)


@unittest.skipUnless((pocket.FOLDER / "language.onnx").exists(), "tools/convert.py has not been run")
class RealVoice(unittest.TestCase):
    TEXT = "The ocean is deep, and most of it is dark."

    @classmethod
    def setUpClass(cls):
        cls.model = pocket.Pocket()
        cls.voice = cls.model.voice(VOICES / "quinn.safetensors")
        cls.intro = live.Intro(cls.model, cls.voice)

    def spoken(self, read, seed=3):
        return np.concatenate(list(live.LiveSentence(self.model.reseeded(seed), self.voice, read, self.intro)))

    def test_the_same_random_numbers_make_the_same_sound(self):
        first, second = (self.spoken(lambda: (self.TEXT, True)) for _ in range(2))
        np.testing.assert_array_equal(first, second)
        self.assertTrue(1.5 < len(first) / live.RATE < 6)

    def test_text_that_grows_is_spoken_to_its_end(self):
        words, calls = self.TEXT.split(), 0

        def read():
            nonlocal calls
            calls += 1
            count = min(2 + calls // 3, len(words))
            return " ".join(words[:count]), count == len(words)

        whole = len(self.spoken(lambda: (self.TEXT, True)))
        self.assertTrue(0.7 < len(self.spoken(read)) / whole < 1.4)

    def test_every_voice_can_be_read(self):
        for name in VOICE_LABELS:
            if not name.startswith("am_"):
                path = VOICES / f"{name}.safetensors"
                parts = self.model.voice(path if path.exists() else pocket.FOLDER / path.name)
                self.assertEqual({part.shape[2:] for part in parts}, {(16, 64)}, name)


class SafetyCut(unittest.TestCase):
    """For when the model misses the end of a sentence and starts to invent words."""

    SENTENCE = "I found three files with that name in your Documents folder: notes, budget, and photos."

    def test_a_late_pause_does_not_end_the_sentence(self):
        self.assertFalse(live.LiveSentence._overran(self.SENTENCE, 4.32, 4))  # the slowest voice, after "notes"

    def test_it_ends_at_a_pause_after_all_words_had_time(self):
        self.assertTrue(live.LiveSentence._overran(self.SENTENCE, 7.0, 3))
        self.assertFalse(live.LiveSentence._overran(self.SENTENCE, 7.0, 2))

    def test_it_ends_even_without_a_pause(self):
        self.assertTrue(live.LiveSentence._overran(self.SENTENCE, 12.5, 0))


class Loudness(unittest.TestCase):
    def test_every_voice_is_made_equally_loud(self):
        self.assertEqual(english.OWN_LOUDNESS.keys(), VOICE_LABELS.keys())
        voice = english.EnglishVoice()
        for name, own in english.OWN_LOUDNESS.items():
            sound = np.full(4, 10 ** (own / 20), np.float32)
            with self.subTest(name), mock.patch.object(voice, "_speaker", return_value=(None, None)), \
                    mock.patch.object(voice, "_speak_whole", return_value=sound), \
                    mock.patch.object(english, "LiveSentence", return_value=[sound]):
                (chunk,) = voice.speak(None, name)
                self.assertAlmostEqual(20 * np.log10(chunk[0]), english.LOUDNESS, places=3)
                self.assertEqual(chunk.dtype, np.float32)


if __name__ == "__main__":
    unittest.main()
