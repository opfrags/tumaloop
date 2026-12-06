# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
import threading
import time
import unittest
from unittest.mock import patch

from screen_stream import JPEGFrames, ScreenStream


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.paused = False
        self.hub = ScreenStream(lambda: "http://phone:8100", lambda: self.paused)

    def test_fragmented_frames_and_multiple_frames_per_read(self):
        parser = JPEGFrames()
        self.assertEqual(parser.feed(b"headers\xff"), [])
        self.assertEqual(parser.feed(b"\xd8one\xff"), [])
        self.assertEqual(parser.feed(b"\xd9\r\n\xff\xd8two\xff\xd9"),
                         [b"\xff\xd8one\xff\xd9", b"\xff\xd8two\xff\xd9"])

    def test_corrupt_input_is_bounded(self):
        parser = JPEGFrames()
        parser.feed(b"noise" * 700000)
        self.assertLessEqual(len(parser.buf), 1)
        with self.assertRaises(ValueError):
            parser.feed(b"\xff\xd8" + b"x" * 3000001)

    def test_slow_consumer_gets_latest_frame_and_does_not_repeat(self):
        self.hub._publish(b"old")
        self.hub._publish(b"new")
        sequence, _, frame = self.hub.next(0, wait=0)
        self.assertEqual((sequence, frame), (2, b"new"))
        self.assertIsNone(self.hub.next(sequence, wait=0))

    def test_pause_blocks_cached_and_new_frames(self):
        self.hub._publish(b"private")
        self.paused = True
        self.assertIsNone(self.hub.next(0, wait=0))
        self.assertIsNone(self.hub.get(0, wait=0))
        self.assertEqual(self.hub.status()["state"], "paused")
        self.hub._publish(b"must not publish")
        self.assertIsNone(self.hub.frame)
        self.assertEqual(self.hub.status()["frame_bytes"], 0)

    def test_stalled_feed_is_not_reported_live(self):
        self.hub._publish(b"old")
        self.hub.t = time.time() - 5
        self.assertIsNone(self.hub.next(0, wait=0))
        self.assertEqual(self.hub.status()["state"], "reconnecting")
        self.assertEqual(self.hub.status()["fps"], 0)

    def test_simultaneous_viewers_start_one_reader(self):
        callers = [threading.Thread(target=self.hub.touch) for _ in range(8)]
        with patch("screen_stream.threading.Thread") as constructor:
            constructor.return_value.is_alive.return_value = True
            for caller in callers:
                caller.start()
            for caller in callers:
                caller.join()
            constructor.return_value.start.assert_called_once()

    def test_recovers_from_broken_connection_without_viewers(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def raise_for_status(self):
                pass

            def iter_content(response, chunk_size):
                # The continuous reader runs with no waiting consumers or active-viewer lease.
                self.assertTrue(self.hub.continuous)
                self.assertEqual(self.hub.until, 0)
                self.hub.continuous = False
                yield b"\xff\xd8reconnected\xff\xd9"

        with patch("screen_stream.time.sleep"), patch.object(self.hub, "connect", side_effect=[OSError("offline"), Response()]):
            self.hub._run()
        self.assertEqual(self.hub.reconnects, 1)
        self.assertEqual(self.hub.next(0, wait=0)[2], b"\xff\xd8reconnected\xff\xd9")


if __name__ == "__main__":
    unittest.main()
