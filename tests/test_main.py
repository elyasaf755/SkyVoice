import unittest
from unittest import mock

from skyvoice import __main__ as main
from skyvoice.hebrew import models
from skyvoice.speech import english


class DownloadingForSetup(unittest.TestCase):
    def test_each_chosen_feature_is_fetched_and_prepared(self):
        channel, missing = mock.Mock(), mock.Mock(size=5, exists=lambda: False)
        with mock.patch.object(main, "fetch") as fetch, \
                mock.patch.object(english, "kokoro_files", return_value=[missing]), \
                mock.patch.object(models, "files", return_value=[missing]), \
                mock.patch.object(models, "pronouncer") as pronouncer:
            main.download(["hebrew", "kokoro"], channel)
        self.assertEqual(fetch.mock_calls, [mock.call("hebrew", [missing]), mock.call("kokoro", [missing])])
        pronouncer.assert_called_once_with()
        self.assertEqual(channel.send.mock_calls, [mock.call("preparing", feature="hebrew"), mock.call("done")])


class Starting(unittest.TestCase):
    def failure(self, error):
        """What the window is told when the engine cannot start."""
        channel = mock.Mock()
        with mock.patch("sys.argv", ["skyvoice", "--engine"]), mock.patch.object(main, "Channel", return_value=channel), \
                mock.patch.object(main, "run_engine", side_effect=error), mock.patch.object(main, "start_logging"), \
                mock.patch.object(main, "keep_to_data_folder"), mock.patch.object(main.system, "see_real_pixels"), \
                mock.patch.object(main.system, "take_standard_streams", return_value=(None, None)), \
                self.assertLogs("skyvoice"), self.assertRaises(SystemExit):
            main.main()
        (call,) = channel.send.mock_calls
        self.assertEqual(call.args, ("failed",))
        return call.kwargs["message"]

    def test_a_missing_part_of_windows_is_explained(self):
        self.assertEqual(self.failure(main.system.MissingPart("Add English.")), "Add English.")

    def test_other_problems_point_to_the_connection_and_the_log(self):
        message = self.failure(OSError("private"))
        self.assertIn("skyvoice.log (OSError)", message)
        self.assertNotIn("private", message)


if __name__ == "__main__":
    unittest.main()
