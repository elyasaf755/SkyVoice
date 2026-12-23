import unittest
from unittest import mock

import numpy as np

from skyvoice import system
from skyvoice.hebrew import models
from skyvoice.hebrew.lines import begins_with, text_lines, word_starts
from skyvoice.hebrew.reader import HebrewReader, _alike, check_english, check_numbers
from skyvoice.screen.mirror import KEY
from skyvoice.screen.reading import TextReader, drawings
from skyvoice.text import has_hebrew

SAMPLES = ["שלום!", "כן.", "אני פותח את ההגדרות עכשיו.", "יש לך 3 הודעות חדשות.",
           "האוקיינוס מכיל בערך 97% מהמים,\nורובו עדיין לא נחקר.", "לחץ על הכפתור Settings כדי להמשיך.",
           "בסדר, הפגישה נקבעה ליום שלישי בשעה 14:30.", "הורדתי 85% מהקובץ.", "יש 7 ימים בשבוע, ו-24 שעות ביממה.",
           "המחיר הוא 1,250 שקלים.", "אפשר לפתוח את Chrome ולחפש שם."]
STYLE = (255,) * 3, (0,) * 3
ENGLISH = ["OK.", "I'll open Settings next.\nIt's set to 60 Hz.", "Click this button to continue"]


def bubble(text, fill, ink, size=18):
    """Text drawn by Windows on the colour that surrounds Skydive's drawings."""
    import win32api
    import win32con
    import win32gui
    import win32ui

    width, height = 640, (size + 10) * (text.count("\n") + 1) + 60
    screen = win32gui.GetDC(0)
    source = win32ui.CreateDCFromHandle(screen)
    dc, bitmap = source.CreateCompatibleDC(), win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(source, width, height)
    dc.SelectObject(bitmap)
    handle = dc.GetSafeHdc()
    back = win32gui.CreateSolidBrush(win32api.RGB(*KEY))
    win32gui.FillRect(handle, (0, 0, width, height), back)
    if fill:
        brush = win32gui.CreateSolidBrush(win32api.RGB(*fill))
        win32gui.SelectObject(handle, brush)
        win32gui.SelectObject(handle, win32gui.GetStockObject(win32con.NULL_PEN))
        win32gui.RoundRect(handle, 10, 10, width - 10, height - 10, 40, 40)
    font = win32gui.LOGFONT()
    font.lfFaceName, font.lfHeight, font.lfWeight = "Segoe UI", -size, 600
    win32gui.SelectObject(handle, win32gui.CreateFontIndirect(font))
    win32gui.SetBkMode(handle, win32con.TRANSPARENT)
    win32gui.SetTextColor(handle, win32api.RGB(*ink))
    side = win32con.DT_RTLREADING | win32con.DT_RIGHT if has_hebrew(text) else win32con.DT_LEFT
    win32gui.DrawText(handle, text, -1, (30, 26, width - 30, height), side)
    pixels = np.frombuffer(bitmap.GetBitmapBits(True), np.uint8).reshape(height, width, 4)
    return pixels[..., 2::-1].copy()


@unittest.skipUnless(all((models.OCR / f).exists() for f in models.OCR_FILES), "Hebrew models not downloaded")
class Reading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader, cls.windows = HebrewReader(), TextReader().windows

    def read(self, text, *style):
        crops = drawings(bubble(text, *style))
        return [self.reader.read(crop, KEY, self.windows) for crop in crops]

    def test_bubbles_are_read_letter_for_letter(self):
        for style in (((255,) * 3, (0,) * 3), ((43,) * 3, (255,) * 3), ((47, 125, 246), (255,) * 3, 22)):
            for text in SAMPLES:
                with self.subTest(style=style, text=text):
                    self.assertEqual(self.read(text, *style), [text.replace("\n", " ")])

    def test_its_workers_go_after_those_of_the_voice(self):
        import win32api
        import win32process

        before = system.threads()
        model = models.ocr_session(models.SPOTTER, 4)  # its threads end with it
        workers = [win32api.OpenThread(0x40, False, number) for number in system.threads() - before]
        self.assertEqual([win32process.GetThreadPriority(worker) for worker in workers], [-1] * 3, model)

    def test_a_slow_computer_reads_new_words_first_and_all_of_them_later(self):
        text = "פתחתי את הקובץ ושמרתי עותק חדש בתיקייה שלך."
        with mock.patch.object(HebrewReader, "_quick", autospec=True, side_effect=self.slowly(HebrewReader._quick)) as quick:
            self.read(text[:28], *STYLE)
            quick.reset_mock()
            self.assertEqual(self.read(text, *STYLE), [text])
            self.assertTrue(self.reader.unsure)
            widest = max(call.args[1].shape[1] for call in quick.call_args_list)
            self.assertEqual(self.read(text, *STYLE), [text])
            self.assertFalse(self.reader.unsure)
            self.assertGreater(max(call.args[1].shape[1] for call in quick.call_args_list), 1.5 * widest)

    @staticmethod
    def slowly(quick):
        def read(reader, line, model):
            text = quick(reader, line, model)
            reader._pace = 0.001
            return text
        return read

    def test_english_is_left_to_windows(self):
        for style in (((255,) * 3, (0,) * 3), ((43,) * 3, (255,) * 3)):
            for text in ENGLISH:
                with self.subTest(text=text):
                    self.assertEqual(self.read(text, *style), [None])

    def test_label_without_a_bubble(self):
        crops = drawings(bubble("לחץ כאן כדי להמשיך", None, (255,) * 3))
        self.assertEqual(" ".join(self.reader.read(c, KEY, self.windows) or "?" for c in crops), "לחץ כאן כדי להמשיך")


class Numbers(unittest.TestCase):
    def test_numbers_are_checked(self):
        self.assertEqual(check_numbers("בשעה 4:0.", ".14:30 nyen"), "בשעה 14:30.")
        self.assertEqual(check_numbers("יש 7 ימים, ו-2 שעות.", "nlYU 24-1 ,Y12UJ2 DID' 7"), "יש 7 ימים, ו-24 שעות.")
        self.assertIsNone(check_numbers("הורדתי  מהקובץ.", ".pli)10D 85%"))


class SmallBubble(unittest.TestCase):
    """Skydive's bubbles are just large enough for their text, so the first words come in a tiny one."""

    def lines(self, width, height=46):
        crop = np.full((height + 26, width + 26, 3), KEY, np.uint8)
        crop[13:-13, 13:-13] = 255
        crop[30:42, 30:-30] = 0
        return text_lines(crop, KEY)

    def test_only_the_letters_are_cut_out(self):
        for width in (50, 90, 400):
            (line,) = self.lines(width)
            self.assertEqual(line.shape[0], 12 + 6)

    def test_nothing_drawn(self):
        self.assertEqual(text_lines(np.full((40, 40, 3), KEY, np.uint8), KEY), [])


class English(unittest.TestCase):
    def test_words_are_taken_from_windows(self):
        self.assertEqual(check_english("לחץ על Setings כדי", "'12 Settings nnl"), "לחץ על Settings כדי")
        self.assertEqual(check_english("פתח את Chrome", "nnl Inr)110"), "פתח את Chrome")

    def test_nonsense_from_hebrew_letters_is_not_english(self):
        self.assertTrue(_alike("Helo Ho", "Hello! How"))
        self.assertFalse(_alike("0,", "Inr)110 tp"))
        self.assertFalse(_alike("", ""))


class Lines(unittest.TestCase):
    def begins(self, before, text, following, widest):
        line = np.full((24, 200), 255, np.uint8)
        line[4:20, 150:195] = line[4:20, 100:140] = 0  # two words
        return HebrewReader._begins_anew(np.full((24, before), 255, np.uint8), text, line, following, widest)

    def test_a_new_line_can_be_a_new_sentence(self):
        text = "אני יכולה לחפש מידע במחשב"
        self.assertTrue(self.begins(430, text, "מה תרצה", 430))  # a question
        self.assertTrue(self.begins(200, text, "הקובץ נשמר", 430))  # it would have fitted on the line before
        self.assertFalse(self.begins(400, text, "הקובץ נשמר", 430))  # an ordinary line break
        self.assertFalse(self.begins(200, text + ",", "מה תרצה", 430))
        self.assertFalse(self.begins(200, text, "מה", 430))  # its first word may not be finished


class WordStarts(unittest.TestCase):
    def test_growing_line_keeps_its_words(self):
        def line(*words):  # blocks of ink from right to left, with a small gap inside each word
            picture = np.full((24, 14 + sum(w + 8 for w in words)), 255, np.uint8)
            right = picture.shape[1] - 5
            for w in words:
                picture[4:20, right - w:right] = 0
                picture[4:20, right - w // 2 - 1:right - w // 2 + 1] = 255
                right -= w + 8
            return picture

        short, longer = line(30, 24), line(30, 24, 40)
        self.assertEqual(len(word_starts(longer, 3)), 3)
        self.assertIsNone(word_starts(longer, 2))
        self.assertTrue(begins_with(longer, short, word_starts(short, 2)[1]))
        self.assertFalse(begins_with(longer, line(26, 24), 40))


if __name__ == "__main__":
    unittest.main()
