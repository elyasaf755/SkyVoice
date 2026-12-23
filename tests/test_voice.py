import unittest

from skyvoice.speech.voice import Line, Voice, _describe
from skyvoice.text import sentences


def read_whole(read):
    text, complete = read()
    while not complete:
        text, complete = read()
    return text


class FakeEnglish:
    def speak(self, read, name):
        yield "EN " + read_whole(read)


class FakeHebrew:
    def speak(self, read, name, busy):
        yield read_whole(read)


class Speaking(unittest.TestCase):
    def spoken(self, text):
        voice, out = Voice("am_test", english=FakeEnglish()), []
        voice.hebrew = FakeHebrew()
        line = Line(text, True, 0)
        for index in range(len(sentences(text))):
            out += voice._speak(line, "am_test", index)
        return out

    def test_each_sentence_goes_to_its_own_voice(self):
        self.assertEqual(self.spoken("שלום. Hello there. בשעה 14:30. 42."),
                         ["שלום.", "EN Hello there.", "בשעה 14:30.", "42."])
        self.assertEqual(self.spoken("Settings הוא הכפתור."), ["Settings הוא הכפתור."])
        self.assertEqual(self.spoken("42."), ["EN 42."])

    def test_a_sentence_that_turns_hebrew_while_written(self):
        voice = Voice("am_test", english=FakeEnglish())
        voice.hebrew = FakeHebrew()
        line = Line("Settings", False, 0)
        reads = iter([("Settings", False), ("Settings הוא", False), ("Settings הוא הכפתור.", True)])
        last = [None]

        def sentence(_):
            last[0] = next(reads, last[0])
            return last[0]

        line.sentence = sentence
        self.assertEqual(list(voice._speak(line, "am_test", 0)), ["Settings הוא הכפתור."])

    def test_errors_are_logged_without_the_text(self):
        try:
            raise ValueError("Nothing to synthesize, 'a private reply' produced no phonemes")
        except ValueError as error:
            described = _describe(error)
        self.assertIn("ValueError at", described)
        self.assertNotIn("private", described)


if __name__ == "__main__":
    unittest.main()
