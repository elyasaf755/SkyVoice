import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skyvoice.settings import Settings


class SavingAndLoading(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "settings.json"

    def test_saved_settings_are_loaded(self):
        Settings("elise", 0.5, True, True).save(self.path)
        self.assertEqual(Settings.load(self.path), Settings("elise", 0.5, True, True))

    def test_each_unusable_value_gets_its_default(self):
        self.path.write_text('{"voice": "maya", "volume": "loud", "hebrew": 1, "whole_phrases": "yes"}', encoding="utf-8")
        self.assertEqual(Settings.load(self.path), Settings("maya"))
        self.path.write_text('{"voice": "maya", "volume": 7}', encoding="utf-8")
        self.assertEqual(Settings.load(self.path), Settings("maya"))

    def test_missing_or_unusable_settings_get_defaults(self):
        self.assertEqual(Settings.load(self.path), Settings())
        for text in ("{", '{"voice": "nobody", "unknown": 1}'):
            self.path.write_text(text, encoding="utf-8")
            self.assertEqual(Settings.load(self.path), Settings())

    def test_a_file_that_cannot_be_written_ends_nothing(self):
        Settings("maya").save(self.path)
        os.chmod(self.path, stat.S_IREAD)
        self.addCleanup(os.chmod, self.path, stat.S_IWRITE)
        with self.assertLogs("skyvoice.settings", "WARNING"):
            Settings("elise").save(self.path)
        self.assertEqual(Settings.load(self.path), Settings("maya"))
        self.assertEqual(os.listdir(self.path.parent), ["settings.json"])

    def test_a_file_that_is_being_read_is_saved_a_moment_later(self):
        Settings("maya").save(self.path)
        reader = open(self.path)
        with mock.patch("skyvoice.settings.time.sleep", side_effect=lambda _: reader.close()) as wait:
            Settings("elise").save(self.path)
        wait.assert_called_once()
        self.assertEqual(Settings.load(self.path), Settings("elise"))

    def test_a_full_disk_keeps_the_saved_settings(self):
        Settings("maya").save(self.path)
        with mock.patch.object(Path, "write_text", side_effect=OSError(28, "No space left on device")), \
                self.assertLogs("skyvoice.settings", "WARNING"):
            Settings("elise").save(self.path)
        self.assertEqual(Settings.load(self.path), Settings("maya"))

    def test_a_file_that_cannot_be_read_gets_defaults(self):
        with mock.patch.object(Path, "read_text", side_effect=PermissionError):
            self.assertEqual(Settings.load(self.path), Settings())


if __name__ == "__main__":
    unittest.main()
