import unittest

from skyvoice.replies import Tracker
from skyvoice.text import join_lines, sentences, speakable


def play(steps, silent_first=False):
    """steps: [(time, [texts on screen])]. Returns {line: [(time, text, complete)]}, as polled every 10 ms."""
    tracker, lines, now = Tracker(), {}, 0.0

    def poll():
        for line, text, complete in tracker.updates(now):
            lines.setdefault(line, []).append((round(now, 2), text, complete))

    for i, (at, texts) in enumerate(steps):
        while now < at - 1e-6:
            poll()
            now += 0.01
        tracker.seen(texts, now, silent=silent_first and i == 0)
    end = now + 3
    while now < end:
        poll()
        now += 0.01
    for updates in lines.values():
        assert [c for _, _, c in updates].count(True) == 1 and updates[-1][2], updates
    return lines


def spoken(steps, **options):
    return [updates[-1][1] for updates in play(steps, **options).values()]


def typed(text, start=0.0):
    """The way Skydive writes: about 9 letters every 0.105 s."""
    return [(start + i * 0.105, [text[:1 + 9 * i]]) for i in range((len(text) + 16) // 9)]


def erased(text, start):
    """The bubble goes away from the end of its text."""
    return [(start + i * 0.03, [text[:n]]) for i, n in enumerate(range(len(text) - 9, 0, -9))]


def squeezed(text, start):
    """The bubble closes sideways, so each of its two lines is cut off."""
    words = text.split()
    half = len(words) // 2
    rows = [" ".join(words[:half]), " ".join(words[half:])]
    return [(start + i * 0.03, [" ".join(row[:n] for row in rows)])
            for i, n in enumerate(range(max(map(len, rows)) - 5, 2, -5))]


class Replies(unittest.TestCase):
    PAIRS = [("The ocean holds most of our water, and most of it is unexplored.", "Would you like another one?"),
             ("I'll open the settings window now.", "I'll open the display page next."),
             ("אני פותח את ההגדרות עכשיו, רק רגע.", "שמחה לשמוע! איך אפשר לעזור?"),
             ("אני פותח את ההגדרות עכשיו.", "אני פותח את הדפדפן בשבילך.")]

    def test_a_reply_going_away_is_not_spoken_again(self):
        for first, second in self.PAIRS:
            for leave in (erased, squeezed):
                for at in (3, 9):  # soon after it was written, and long after
                    with self.subTest(first=first, leave=leave.__name__, at=at):
                        steps = typed(first) + leave(first, at + 3)
                        self.assertEqual(spoken(steps + [(at + 3.6, [])]), [first])
                        self.assertEqual(spoken(steps + typed(second, at + 3.6)), [first, second])

    def test_short_reply_resembling_the_last_is_spoken(self):
        first = "Yes, I can do that for you."
        self.assertEqual(spoken(typed(first) + erased(first, 6) + typed("Yes.", 6.2)), [first, "Yes."])
        self.assertEqual(spoken(typed(first) + [(6, ["Yes"])]), [first, "Yes"])
        updates = play(typed(first) + [(6, []), (6.1, ["Yes."])])
        self.assertEqual([u[-1][1] for u in updates.values()], [first, "Yes."])
        self.assertLess(updates[2][-1][0], 6.7)

    def test_a_reply_that_goes_away_haltingly_is_not_spoken_again(self):
        first = "I'll open the settings window now."
        self.assertEqual(spoken(typed(first) + [(9, [first[:15]]), (10.5, [first[:8]]), (12, [])]), [first])

    def test_an_old_reply_that_pops_up_before_the_next_is_not_spoken_again(self):
        for first, second in self.PAIRS:
            grown = [(20, [first[:4]]), (20.1, [first])]
            for name, back in (("whole", [(20, [first])]), ("part", [(20, [first[:24]])]), ("appearing", grown)):
                with self.subTest(first=first, back=name):
                    steps = typed(first) + erased(first, 9) + [(9.6, [])] + back + [(20.8, [])]
                    self.assertEqual(spoken(steps + typed(second, 21)), [first, second])
                    self.assertEqual(spoken(steps[:-1] + typed(second, 20.8)), [first, second])

    def test_what_stays_of_an_old_reply_is_not_spoken(self):
        for first, second in self.PAIRS:
            steps = typed(first) + [(9, []), (9.1, [first[:22]]), (12, [])]
            self.assertEqual(spoken(steps + typed(second, 12.2)), [first, second])

    def test_a_reply_that_begins_like_the_last_starts_soon(self):
        first, second = self.PAIRS[3]
        updates = play(typed(first) + [(9, [])] + typed(second, 12))
        self.assertLess(updates[2][0][0], 12.35)

    def test_same_reply_written_again_is_spoken_again(self):
        first = "I'll open the settings window now."
        self.assertEqual(spoken(typed(first) + erased(first, 6) + typed(first, 6.3)), [first, first])

    def test_half_drawn_letters_do_not_start_the_reply_over(self):
        for full in ("Octopuses have three hearts and blue blood.", "אני פותח את ההגדרות עכשיו, רק רגע."):
            steps = [(at, [t[:-1] + "l" if 4 < len(t) < len(full) else t]) for at, (t,) in typed(full)]
            self.assertEqual(spoken(steps), [full])

    def test_misread_first_words_are_not_a_reply_of_their_own(self):
        for first, full in (("N nnl", "אני פותח את ההגדרות."), ("lim op", "I'm opening it now.")):
            self.assertEqual(spoken([(0, [first]), (0.15, [full])]), [full])
        self.assertEqual(spoken([(0, ["Sure."]), (2, ["Another fact."])]), ["Sure.", "Another fact."])

    def test_spoken_once_while_it_stays_or_moves(self):
        self.assertEqual(spoken([(0, ["Hello!"]), (1, ["Hello!"]), (9, ["Hello!"])]), ["Hello!"])

    def test_begins_with_the_first_whole_word(self):
        updates = play(typed("Octopuses have three hearts."))[1]
        self.assertEqual([t for _, t, _ in updates], [
            "Octopuses", "Octopuses have", "Octopuses have three hearts.", "Octopuses have three hearts."])
        self.assertLess(updates[0][0], 0.13)

    def test_replacement_is_spoken_in_order(self):
        self.assertEqual(spoken([(0, ["One fact."]), (2, ["Another fact."])]), ["One fact.", "Another fact."])

    def test_long_text_is_one_line_with_nothing_lost(self):
        full = "Sure, I can do that. First I will open the settings window, then the display page. Dr. Lee said 1.5 km."
        self.assertEqual(spoken(typed(full)), [full])

    def test_every_word_exactly_once_with_pauses_and_jitter(self):
        full = "Sure, I can do that for you right now. First I will open the settings window, then the display page."
        steps = [(0, [full[:20]]), (0.3, [full[:45]]), (0.9, [full[:80]]), (1.0, [full]),
                 (1.05, [full.replace("window", "wlndow")]), (2, [full])]
        self.assertEqual(" ".join(spoken(steps)), full)

    def test_added_sentence_is_a_new_line(self):
        self.assertEqual(spoken([(0, ["Sure."]), (1, ["Sure. Opening it now."])]), ["Sure.", "Opening it now."])

    def test_same_reply_later_is_spoken_again(self):
        self.assertEqual(spoken([(0, ["Done."]), (1, []), (5, ["Done."])]), ["Done.", "Done."])

    def test_vanishing_mid_sentence_still_completes(self):
        self.assertEqual(spoken([(0, ["I will open the wi"]), (0.1, [])]), ["I will open the"])

    def test_recognition_jitter_is_not_a_new_reply(self):
        a, b = "I'll open the settings window for you now.", "I'll open the settlngs window for you now."
        self.assertEqual(spoken([(0, [a]), (1, [b])]), [a])

    def test_different_numbers_are_a_new_reply(self):
        a, b = "Step 1 of the installation is complete.", "Step 2 of the installation is complete."
        self.assertEqual(spoken([(0, [a]), (1, [b])]), [a, b])

    def test_text_already_there_at_start_is_ignored(self):
        self.assertEqual(spoken([(0, ["Old"]), (2, ["New"])], silent_first=True), ["New"])

    def test_sentences_stay_the_same_while_text_is_added(self):
        full = "Dr. Lee swam 1.5 km. Really? Yes! " + "It was a long way, and " * 12 + "then it ended."
        done = sentences(full)
        self.assertEqual(done[:3], ["Dr. Lee swam 1.5 km.", "Really?", "Yes!"])
        self.assertLess(max(map(len, done)), 200)
        self.assertEqual(" ".join(done), full)
        for n in range(1, len(full)):
            now = sentences(full[:n])
            self.assertEqual(now[:-1], done[:len(now) - 1])

    def test_speakable(self):
        self.assertEqual(speakable("ראה https://x.y/z"), "ראה קישור.")
        self.assertEqual(speakable("**Done**\nsee https://x.y/z"), "Done see a link.")
        self.assertEqual(speakable("\u2022\u2022\u2022"), "")
        self.assertEqual(speakable("I will", complete=False), "I will")


class StoppingAndRepeating(unittest.TestCase):
    def play(self, stop_at, steps):
        """The lines completed up to 12 s, when the user presses Stop at some moment, and the last reply."""
        tracker, done = Tracker(), []
        for i in range(1200):
            if i == round(stop_at * 100):
                tracker.stop()
            for at, texts in steps:
                if i == round(at * 100):
                    tracker.seen(texts, i / 100)
            done += [(i / 100, text) for _, text, complete in tracker.updates(i / 100) if complete]
        return done, tracker.last_reply

    def test_stop_holds_for_the_rest_of_a_reply_that_pauses(self):
        for first, second in Replies.PAIRS:
            whole = f"{first} {second}"
            pause = typed(first) + [(at + 0.4, texts) for at, texts in typed(whole) if len(texts[0]) > len(first)]
            with self.subTest(first=first):
                self.assertEqual([text for _, text in self.play(99, pause)[0]], [first, second])
                self.assertEqual([t for at, t in self.play(0.4, pause)[0] if at > 0.41], [])
                following = pause + erased(whole, 6) + typed("Another reply.", 7)
                self.assertEqual([t for at, t in self.play(0.4, following)[0] if at > 0.41], ["Another reply."])

    def test_the_last_reply_is_whole(self):
        self.assertEqual(self.play(99, [(0, ["Sure."]), (1, ["Sure. Opening it now."])])[1], "Sure. Opening it now.")

    def test_a_reply_that_is_read_again_and_again_is_finished(self):
        """As when something else moves on the screen."""
        text = "I will open the folder for you."
        done, _ = self.play(99, [(i / 20, [text]) for i in range(100)])
        self.assertEqual([t for _, t in done], [text])
        self.assertLess(done[0][0], 0.5)


class Lists(unittest.TestCase):
    def test_items_are_sentences(self):
        text = join_lines(["Do this", "1. Open Settings", "2. Click Display", "3. Choose 60 Hz."])
        self.assertEqual(sentences(text), ["Do this.", "1. Open Settings.", "2. Click Display.", "3. Choose 60 Hz."])

    def test_an_item_does_not_change_the_earlier_ones_while_it_is_written(self):
        self.assertEqual(spoken([(i / 10, [join_lines(lines)]) for i, lines in enumerate((
            ["1. Open Settings"], ["1. Open Settings", "2"], ["1. Open Settings", "2. Cl"],
            ["1. Open Settings", "2. Click Display"]))]), ["1. Open Settings. 2. Click Display"])

    def test_a_number_that_happens_to_begin_a_line_is_no_item(self):
        self.assertEqual(join_lines(["The room is on floor", "3. It is open."]), "The room is on floor 3. It is open.")
        self.assertEqual(join_lines(["It is", "97% water"]), "It is 97% water")


class HebrewReplies(unittest.TestCase):
    def test_misread_words_while_written_are_corrected(self):
        tracker, told = Tracker(), {}
        steps = ["לחץ על הכפתור", "לחץ על הכפור SSti", "לחץ על הכפתור Settings כדי", "לחץ על הכפתור Settings כדי להמשיך."]
        for i in range(200):
            now = i / 100
            if i % 10 == 0:
                tracker.seen([steps[min(i // 10, 3)]], now)
            for line, text, complete in tracker.updates(now):
                told.setdefault(line, []).append((text, complete))
        self.assertEqual([lines[-1] for lines in told.values()], [(steps[-1], True)])

    def lines(self, text):
        """What is reported when only the first part of a text is seen for 0.7 s."""
        tracker, done = Tracker(), []
        for i in range(400):
            if i in (0, 70):
                tracker.seen([text if i else text[:text.index("|")]], i / 100)
            done += [t for _, t, complete in tracker.updates(i / 100) if complete]
        return done

    def test_slow_reading_does_not_split_a_long_sentence(self):
        text = "לתמנון יש שלושה לבבות גדולים, שניים מהם עוצרים כשהוא| שוחה."
        self.assertEqual(len(self.lines(text)), 1)
        self.assertEqual(len(self.lines("לחץ על הכפתור Set|tings כדי להמשיך.")), 1)

    def test_blank_moment_does_not_end_a_sentence(self):
        tracker, done = Tracker(), []
        first, whole = "לתמנון יש שלושה לבבות גדולים", "לתמנון יש שלושה לבבות גדולים, שניים מהם עוצרים."
        for i in range(200):
            if i in (0, 20, 53):
                tracker.seen({0: [first], 20: [], 53: [whole]}[i], i / 100)
            done += [t for _, t, complete in tracker.updates(i / 100) if complete]
        self.assertEqual(done, [whole])


if __name__ == "__main__":
    unittest.main()
