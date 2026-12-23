"""The commands and events between SkyVoice.exe and the engine, without voices or a screen."""
import io
import json
import unittest
from unittest import mock

from skyvoice import engine
from skyvoice.channel import Channel
from skyvoice.settings import Settings


class FakeVoice:
    def __init__(self, speaker, volume):
        self.speaker, self.volume, self.hebrew = speaker, volume, None
        self.said, self.stops = [], 0

    def say(self, text):
        self.said.append(text)

    def stop(self):
        self.stops += 1


def commands_from(*lines):
    """A channel that has read these lines to their end."""
    channel = Channel(io.StringIO("".join(line + "\n" for line in lines)), io.StringIO())
    received = []
    while not received or received[-1] != {"do": "quit"}:
        received.append(channel.commands.get(timeout=5))
    return received


class ChannelTest(unittest.TestCase):
    def test_ignores_lines_that_are_not_json(self):
        with self.assertLogs("skyvoice.channel", "WARNING"):
            self.assertEqual(commands_from("nonsense", '{"do": "stop"}'), [{"do": "stop"}, {"do": "quit"}])

    def test_quits_when_the_window_is_gone(self):
        self.assertEqual(commands_from(), [{"do": "quit"}])

    def test_sends_one_line_for_each_event(self):
        target = io.StringIO()
        Channel(io.StringIO(), target).send("progress", file="a", done=1, total=2)
        self.assertEqual([json.loads(line) for line in target.getvalue().splitlines()],
                         [{"event": "progress", "file": "a", "done": 1, "total": 2}])


class EngineTest(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch.object(engine, "Voice", FakeVoice), mock.patch.object(engine, "on_progress"),
                      mock.patch.object(Settings, "load", return_value=Settings()),
                      mock.patch.object(Settings, "save")):
            patch.start()
            self.addCleanup(patch.stop)
        self.target = io.StringIO()
        self.engine = engine.Engine(Channel(io.StringIO(), self.target))
        self.engine.channel.commands.get(timeout=5)  # the quit at the end of the empty input
        self.engine.watcher = mock.Mock(last_reply="One. Two.")

    def send(self, command):
        self.engine.channel.commands.put(command)
        self.engine._handle_commands()

    def state(self):
        return json.loads(self.target.getvalue().splitlines()[-1])

    def test_changes_voice_and_volume(self):
        self.send({"set": {"voice": "maya", "volume": 0.5}})
        self.assertEqual((self.engine.voice.speaker, self.engine.voice.volume), ("maya", 0.5))
        self.assertEqual((self.state()["voice"], self.state()["volume"]), ("maya", 0.5))

    def test_waiting_for_whole_phrases_holds_with_and_without_hebrew(self):
        self.send({"set": {"wholePhrases": True}})
        self.assertTrue(self.state()["wholePhrases"])
        self.engine.voice.hebrew = mock.Mock()
        self.send({"set": {"wholePhrases": False}})
        self.assertFalse(self.engine.voice.hebrew.whole_phrases)
        self.assertFalse(self.engine.settings.whole_phrases)

    def test_ignores_an_unknown_voice(self):
        before = self.engine.voice.speaker
        self.send({"set": {"voice": "nobody"}})
        self.assertEqual(self.engine.voice.speaker, before)

    def test_keeps_the_volume_within_its_range(self):
        self.send({"set": {"volume": 7}})
        self.assertEqual(self.state()["volume"], 1.0)

    def test_muting_stops_what_is_being_said(self):
        self.send({"set": {"muted": True}})
        self.assertEqual(self.engine.voice.stops, 1)
        self.engine.watcher.stop.assert_called_once_with()
        self.assertTrue(self.state()["muted"])

    def test_repeats_only_when_there_was_a_reply(self):
        self.send({"do": "repeat"})
        self.assertEqual(self.engine.voice.said, [])
        self.engine.last_reply = "Hello there."
        self.send({"do": "repeat"})
        self.assertEqual(self.engine.voice.said, ["Hello there."])

    def test_repeats_all_of_a_reply_that_came_in_two_parts(self):
        self.engine.muted = True
        self.engine._on_reply(2, "Two.", True)
        self.send({"do": "repeat"})
        self.assertEqual(self.engine.voice.said, ["One. Two."])


if __name__ == "__main__":
    unittest.main()
