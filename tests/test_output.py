import unittest
from unittest import mock

import numpy as np

from skyvoice.speech import output
from skyvoice.speech.output import Speakers


class FollowingTheDefaultDevice(unittest.TestCase):
    def setUp(self):
        self.default = "monitor"
        for target in (mock.patch.object(output, "default_device", lambda: self.default),
                       mock.patch.object(output, "sd", mock.MagicMock(PortAudioError=OSError))):
            target.start()
            self.addCleanup(target.stop)
        output.sd.OutputStream.side_effect = lambda **_: mock.Mock(device=self.default)
        self.speakers = Speakers()
        self.speakers.open()

    def device(self):
        self.speakers.write(np.zeros(10, np.float32))
        return self.speakers._stream.device

    def test_the_same_device_stays_open(self):
        stream = self.speakers._stream
        self.speakers.ensure_open()
        self.speakers.follow_default()
        self.assertIs(self.speakers._stream, stream)

    def test_speech_moves_to_a_new_default_device(self):
        old = self.speakers._stream
        self.default = "headphones"
        self.speakers.follow_default()
        old.close.assert_called_once()
        self.assertEqual(self.device(), "headphones")

    def test_a_closed_device_is_not_opened_by_following(self):
        self.speakers.close()
        self.default = "headphones"
        self.speakers.follow_default()
        self.assertFalse(self.speakers.is_open)


class ThisPc(unittest.TestCase):
    def test_the_default_device_has_an_id(self):
        self.assertIsInstance(output.default_device(), str)


if __name__ == "__main__":
    unittest.main()
