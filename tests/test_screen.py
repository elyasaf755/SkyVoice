import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import win32gui

from skyvoice.screen import mirror, overlay
from skyvoice.screen.mirror import KEY
from skyvoice.replies import Tracker
from skyvoice.screen.reading import TextReader, drawings
from skyvoice.screen.watcher import Watcher

INVALID_WINDOW = 1400


class ClosingWindows(unittest.TestCase):
    def test_a_window_that_closes_while_it_is_looked_at(self):
        """It must not hide the window on another display."""
        gone, whole = win32gui.error(INVALID_WINDOW, "GetWindowRect", "Invalid window handle."), (0, 0, 1920, 1080)
        with mock.patch.multiple(
                overlay.win32gui, FindWindowEx=mock.Mock(side_effect=[11, 22, 11]), IsWindowVisible=lambda _: True,
                GetWindowRect=mock.Mock(side_effect=[gone, whole])), \
                mock.patch.object(overlay, "displays", return_value={whole}), \
                mock.patch.object(overlay, "_program", return_value=overlay.PROCESS):
            self.assertEqual(overlay.find_layers(), {22: whole})

    def test_a_mirror_whose_window_is_already_gone(self):
        copy = mirror.Mirror.__new__(mirror.Mirror)
        copy._capture, copy._host, copy._lock = None, 1, threading.Lock()
        gone = win32gui.error(INVALID_WINDOW, "DestroyWindow", "Invalid window handle.")
        with mock.patch.object(mirror.win32gui, "DestroyWindow", side_effect=gone):
            copy.close()
        self.assertIsNone(copy._host)


class Mirrors(unittest.TestCase):
    @unittest.skipIf("CI" in os.environ, "the machines of GitHub cannot capture windows")
    def test_a_closed_mirror_keeps_no_pictures(self):
        """The capture library never lets go of the mirror itself."""
        TextReader()  # the program has one before its first mirror, and the capture library needs that
        copy = mirror.Mirror((0, 0, 640, 480))
        until = time.monotonic() + 3
        while copy._previous is None and time.monotonic() < until:
            time.sleep(0.02)
        self.assertIsNotNone(copy._previous)
        copy.close()
        time.sleep(0.1)  # a last picture may still be on its way
        self.assertIsNone(copy._previous)
        self.assertIsNone(copy.take())

    def test_the_program_of_a_window(self):
        window = win32gui.CreateWindowEx(0, "STATIC", "", 0, 0, 0, 1, 1, 0, 0, 0, None)
        self.addCleanup(win32gui.DestroyWindow, window)
        self.assertEqual(overlay._program(window), Path(sys._base_executable).name.lower())


class Watching(unittest.TestCase):
    def test_an_unsure_frame_is_read_once_more(self):
        rect, frame, seen = (0, 0, 640, 480), np.zeros((480, 640, 3), np.uint8), []
        watcher = Watcher.__new__(Watcher)
        watcher._on_reply = lambda line, text, complete: seen.append(text)
        watcher.reader, watcher._tracker = mock.Mock(), Tracker()
        watcher._mirrors = {rect: mock.Mock(take=mock.Mock(side_effect=[frame, None, None]), source=1)}
        watcher._texts, watcher._unsure, watcher._silent = {}, {}, set()
        watcher._next_scan = watcher._next_upkeep = float("inf")
        texts = iter(["one two.", "one too."])

        def read(_):
            text = next(texts)
            watcher.reader.unsure = text == "one two."
            return text

        watcher.reader.read = read
        with mock.patch("skyvoice.screen.watcher.drawings", return_value=[None]):
            for _ in range(3):
                watcher.tick()
        self.assertEqual(watcher._texts[rect], ["one too."])


class Drawings(unittest.TestCase):
    def test_blank_layer_and_separate_bubbles(self):
        frame = np.full((1080, 1920, 3), KEY, np.uint8)
        self.assertEqual(drawings(frame), [])
        frame[80:125, 844:924] = 255
        frame[500:560, 300:700] = 30
        self.assertEqual(len(drawings(frame)), 2)


if __name__ == "__main__":
    unittest.main()
