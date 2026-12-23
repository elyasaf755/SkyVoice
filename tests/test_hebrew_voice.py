import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from unittest import mock

import numpy as np

from skyvoice.files import RATE
from skyvoice.hebrew.grammar import address, clauses, startable, to_a_woman
from skyvoice.hebrew.opening import FRAME, Experience, Opening, Speaker, Take
from skyvoice.hebrew.prosody import join, lift_end, rise
from skyvoice.hebrew.voice import HebrewVoice


def new_opening():
    return Opening(None, Speaker(None), Experience())


def ready_made(text):
    opening = new_opening()
    opening.text, opening.end, opening.sound = text, 20, np.ones(40000, np.float32)
    return opening


class Starting(unittest.TestCase):
    def test_starts_early_and_continues_without_a_gap(self):
        """By the real clock, so a computer that is busy for a moment gets another try."""
        for _ in range(2):
            with suppress(AssertionError):
                return self.speak_in_time()
        self.speak_in_time()

    def speak_in_time(self):
        """With a stand-in for the model that takes 0.25 s and begins with 0.28 s of silence."""
        opening = new_opening()
        made, started = [], time.monotonic()

        def render(text, final=False, steps=5):
            time.sleep(0.25)
            opening.took = 0.25
            return text, final

        def go_over(take):
            text, opening.final = take
            if not made:
                opening.skipped = opening.sent = round(4 * FRAME * RATE)
            made.append((text, opening.heard))
            opening.text, opening.begin = text, 4.0
            opening.end = 4 + 6 * len(text.split())
            count = round((opening.end + 5) * FRAME * RATE)
            opening.sound = np.arange(count, dtype=np.float32)

        opening._render, opening._go_over = render, go_over
        words = "לתמנון יש שלושה לבבות גדולים ושמונה זרועות.".split()

        def read():
            seen = int((time.monotonic() - started) / 0.07)
            return " ".join(words[:seen]), seen > len(words)

        until, out = None, []
        for piece in opening.speak(read):
            now = time.monotonic()
            if until is None:
                self.assertLess(now - started, 0.6)
                until = now
            self.assertLess(now - until, 0.03, "the voice paused in the middle")
            until += len(piece) / RATE
            out.append(piece)
        self.assertEqual(made[0], ("לתמנון יש", 0))
        self.assertEqual(made[-1][0], " ".join(words))
        self.assertGreater(made[-1][1], 0)
        sound = np.concatenate(out)[:round(20 * FRAME * RATE)]
        self.assertTrue((np.diff(sound) == 1).all(), "some sound was skipped or repeated")


class Guessing(unittest.TestCase):
    def first_made(self, guess, written, stock=None):
        """The texts whose voice is made when `guess` was prepared and `written` turned out to be there."""
        voice, made = HebrewVoice.__new__(HebrewVoice), []
        voice.whole_phrases, voice._experience = False, Experience()
        voice._helper, voice._guess, voice._stock = ThreadPoolExecutor(1), None, {"elise": stock or {}}
        voice._model, voice._speaker = mock.Mock(), lambda name: Speaker(None)

        def make(opening, text, final=False):
            made.append(text)
            opening.text, opening.begin, opening.end = text, 0, 20
            opening.sound = np.ones(40000, np.float32)

        with mock.patch.object(Opening, "make", make):
            voice.prepare(guess, "elise")
            self.assertGreater(len(next(voice._open(lambda: (written, False), "elise"))), 0)
            voice._helper.shutdown()
        return made

    def test_right_guess_is_used_and_wrong_one_is_dropped(self):
        self.assertEqual(self.first_made("אני פותח", "אני פותח"), ["אני פותח"])
        self.assertEqual(sorted(self.first_made("אני פותה", "אני פותח")), ["אני פותה", "אני פותח"])

    def test_ready_made_beginning_is_used_at_once(self):
        ready = ready_made("אני")
        self.assertEqual(self.first_made("אני פותח", "אני פותח", {"אני": ready}), [])
        self.assertEqual(self.first_made("אבי פותח", "אני פותח", {"אני": ready}), ["אבי פותח"])


class SlowComputer(unittest.TestCase):
    TEXT = "לתמנון יש שלושה לבבות גדולים ושמונה זרועות"

    def opening(self, took):
        opening = ready_made("לתמנון")
        opening.took = took
        return opening

    def test_a_sentence_is_made_whole_while_the_one_before_is_still_heard(self):
        noise = np.random.default_rng(0).standard_normal(40000).astype(np.float32) / 10
        for busy, ready_made_ones in ((0.0, 1), (2.0, 0)):
            opening, adopted = self.opening(0.1), []
            opening.sound, opening.text = None, ""
            opening.adopt = lambda other: adopted.append(other) or Opening.adopt(opening, other)
            opening._render = lambda text, final, steps=5: Take(text, final, 1, 0, len(noise) - 1, noise)
            stock = {"לתמנון": ready_made("לתמנון")}
            sound = np.concatenate(list(opening.speak(lambda: ("לתמנון יש שלושה.", True), None, stock, busy)))
            self.assertEqual(len(adopted), ready_made_ones)
            self.assertGreater(len(sound), RATE)


class WholePhrases(unittest.TestCase):
    def speak(self, chosen=False, took=()):
        """What is spoken while a sentence is written, the opening being marked."""
        voice = HebrewVoice.__new__(HebrewVoice)
        voice.whole_phrases, voice._experience = chosen, Experience()
        for seconds in took:
            voice._experience.note(seconds, "אני פותח", 5)
        voice._open = lambda read, name, busy: iter(["opening"])
        voice.render = lambda text, name: text
        reads = iter([("אני", False), ("אני פותח את", False), ("אני פותח את ההגדרות.", False)])
        last = ("אני פותח את ההגדרות.", True)
        return list(voice.speak(lambda: next(reads, last), "elise"))

    def test_the_first_words_are_spoken_early_unless_the_user_or_a_slow_computer_waits(self):
        whole = ["אני פותח את ההגדרות."]
        self.assertEqual(self.speak(), ["opening"])
        self.assertEqual(self.speak(chosen=True), whole)
        self.assertEqual(self.speak(took=(0.4, 0.4, 0.4)), whole)

    def test_one_slow_moment_does_not_make_a_computer_slow(self):
        self.assertEqual(self.speak(took=(0.1, 0.9, 0.1)), ["opening"])
        self.assertEqual(self.speak(took=(0.4, 0.4, 0.4, 0.1, 0.1)), ["opening"])


class Joining(unittest.TestCase):
    """A new take of the sentence is continued from where the old one was."""

    def say(self, *sounds):
        """Tones as (pitch, seconds)."""
        waves = [np.sin(2 * np.pi * pitch * np.arange(int(RATE * seconds)) / RATE) for pitch, seconds in sounds]
        return 0.3 * np.concatenate(waves).astype(np.float32)

    def test_nothing_is_skipped_or_said_twice(self):
        slow = self.say((300, 0.3), (900, 0.45), (2000, 0.3))
        whole = self.say((300, 0.2), (900, 0.3), (2000, 0.2), (500, 0.2), (3000, 0.3))
        here, there = join(slow, whole, int(0.85 * RATE), int(1.0 * RATE))
        self.assertTrue(0.84 <= here / RATE <= 1.0)
        self.assertTrue(0.5 <= there / RATE <= 0.7, there / RATE)  # still in the third sound


class You(unittest.TestCase):
    """"To you" is spelled the same for a man and a woman."""

    TEXT = "אני כאן איתך, מוכנה לעזור במה שתרצה"

    def test_the_text_shows_who_is_spoken_to(self):
        self.assertIs(to_a_woman(self.TEXT), False)
        self.assertIs(to_a_woman("אם תרצי, אראה לך"), True)
        self.assertIsNone(to_a_woman("פתחתי את הקובץ"))

    def test_the_whole_sentence_speaks_to_the_same_person(self):
        mixed = "ʔanˈi kˈan ʔitˈaχ, muχanˈa laʔazˈoʁ bemˈa ʃetiʁtsˈe"
        self.assertEqual(address(self.TEXT, mixed, False), mixed.replace("ʔitˈaχ", "ʔitχˈa"))
        self.assertEqual(address(self.TEXT, mixed, True), mixed)

    def test_yours_and_to_you(self):
        self.assertEqual(address("שלחתי לך את הקובץ שלך", "lˈaχ ʃelˈaχ", False), "leχˈa ʃelχˈa")
        self.assertEqual(address("איך לעזור לך", "ʔˈejχ laʔazˈoʁ lˈeχ", False), "ʔˈejχ laʔazˈoʁ leχˈa")
        self.assertEqual(address("לך להגדרות", "lˈeχ lahagdaʁˈot", False), "lˈeχ lahagdaʁˈot")

    def test_other_words_that_sound_the_same_are_left_alone(self):
        self.assertEqual(address("הוא לח", "hˈu lˈaχ", False), "hˈu lˈaχ")


class Questions(unittest.TestCase):
    def tone(self, *pitches):
        phase = np.cumsum(np.interp(np.arange(RATE) / RATE, np.linspace(0, 1, len(pitches)), pitches)) / RATE
        return (0.2 * sum(np.sin(2 * np.pi * n * phase) / n for n in (1, 2, 3, 4))).astype(np.float32)

    def test_rise(self):
        self.assertGreater(rise(self.tone(200, 200, 200, 200, 300)), 2)
        self.assertLess(rise(self.tone(200, 200, 200, 200, 150)), 0)

    def test_another_take_is_made_if_it_does_not_sound_like_a_question(self):
        flat, up = self.tone(200, 200), self.tone(200, 200, 200, 200, 300)
        for patience, takes, expected in ((9, [flat, flat, up, up], up), (9, [up, flat], up), (0, [flat, up], flat)):
            opening, takes = new_opening(), iter(takes)
            opening._render = lambda text, final: Take(text, final, 1, 0, RATE, next(takes))
            take = opening._ask("מה תרצה לעשות?", patience)
            self.assertIs(take.sound, expected)
            opening._go_over(take)
            self.assertGreater(rise(opening.sound[opening.skipped:]), 0.5)

    def test_the_end_is_bent_upwards_and_the_rest_left_alone(self):
        for sound in (self.tone(200, 200), self.tone(220, 200, 180, 160)):
            bent = lift_end(sound)
            self.assertEqual(len(bent), len(sound))
            self.assertTrue(np.array_equal(bent[:RATE // 2], sound[:RATE // 2]))
            self.assertGreater(rise(bent), 0.5)
            self.assertLess(rise(bent), 3)
            heard = round(0.8 * RATE)
            self.assertTrue(np.array_equal(lift_end(sound, earliest=heard)[:heard], sound[:heard]))
            self.assertLess(np.abs(np.diff(bent)).max(), 2.5 * np.abs(np.diff(sound)).max())  # no clicks


class Clauses(unittest.TestCase):
    OPENING = "אני בודק עכשיו איזו גרסה של התוכנה הזאת מותקנת אצלך במחשב, "
    FIRST = "כן, אני פותח את ההגדרות של המחשב, ואז נמשיך יחד לשלב הבא והאחרון:"
    text = FIRST + " בחר 1,250 שקלים."

    def test_clauses_stay_the_same_while_text_is_added(self):
        done = clauses(self.text)
        self.assertEqual(done, [self.FIRST, "בחר 1,250 שקלים."])
        for n in range(1, len(self.text)):
            now = clauses(self.text[:n])
            self.assertEqual(now[:-1], done[:len(now) - 1])

    def test_long_sentence_without_commas(self):
        first = "לחץ על הכפתור הכחול שנמצא בצד ימין של המסך הראשי ליד שורת החיפוש הגדולה"
        self.assertEqual(clauses(first + " כדי להמשיך."), [first, "כדי להמשיך."])
        self.assertEqual(clauses("לחץ כאן כדי להמשיך."), ["לחץ כאן כדי להמשיך."])

    def speak(self, reads):
        voice, made = HebrewVoice.__new__(HebrewVoice), []
        voice.whole_phrases, voice._experience = False, Experience()
        voice.render = lambda text, name: made.append(text) or text
        voice._open = lambda read, name, busy: iter(())
        reads = iter(reads)
        last = [None]

        def read():
            last[0] = next(reads, last[0])
            return last[0]

        return list(voice.speak(read, "elise")), made

    def test_what_can_be_spoken_already(self):
        for clause, start in {"אני": "", "אני פותח": "אני פותח", "לתמנון": "", "שלום!": "שלום!", "יש לך 3": "יש לך",
                              "הגרסה היא 3.": "הגרסה היא", "כן.": "כן."}.items():
            self.assertEqual(startable(clause), start)
        self.assertEqual(startable("לתמנון", quick=True), "לתמנון")
        self.assertEqual(startable("אני", quick=True), "")

    def test_a_wrong_guess_is_never_heard(self):
        heard, made = self.speak([(self.OPENING + end, done) for end, done in (
            ("הגרסה היא 3.", False), ("הגרסה היא 3.", False), ("הגרסה היא 3.5 עכשיו.", True))])
        self.assertEqual(heard, ["הגרסה היא 3.5 עכשיו."])
        self.assertEqual(made, ["הגרסה היא 3.", "הגרסה היא 3.5 עכשיו."])


if __name__ == "__main__":
    unittest.main()
