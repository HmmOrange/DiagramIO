import unittest
from unittest.mock import Mock, patch

from rolling_update import deploy, roll


class RollTest(unittest.TestCase):
    def test_replace_one_at_a_time(self):
        events = []
        ready = iter(["c", "d"])
        current = roll(["a", "b"], lambda: next(ready), events.append, events.append)
        self.assertEqual([["a", "b"], ["b", "c"], "a", ["c", "d"], "b"], events)
        self.assertEqual(["c", "d"], current)

    def test_no_stop_on_failure(self):
        for add, route in [
            (Mock(side_effect=TimeoutError), Mock()),
            (Mock(return_value="c"), Mock(side_effect=[None, TimeoutError])),
            (Mock(return_value="a"), Mock()),
        ]:
            stop = Mock()
            with self.assertRaises((TimeoutError, RuntimeError)):
                roll(["a", "b"], add, route, stop)
            stop.assert_not_called()

    def test_require_two_distinct_replicas(self):
        for initial in ([], ["a"], ["a", "a"]):
            with self.assertRaises(ValueError):
                roll(initial, None, None, None)

    @patch("rolling_update.sp.run")
    @patch("rolling_update.sp.check_output")
    def test_unexpected_image_keeps_previous_replicas(self, output, run):
        addresses = {"old1": "healthy 10.0.0.1", "old2": "healthy 10.0.0.2", "new": "healthy 10.0.0.3"}
        members = iter(["old1\nold2", "old1\nold2", "old1\nold2\nnew"])

        def inspect(args, **kwargs):
            if "ps" in args:
                return next(members)
            if "cat" in args:
                return "server app:8080 resolve;"
            if "config" in args or "{{.Config.Image}}" in args:
                return "demo-app"
            if "image" in args:
                return "sha256:built"
            if "{{.Image}}" in args:
                return "sha256:unexpected"
            return addresses[args[-1]]

        output.side_effect = inspect
        with self.assertRaisesRegex(RuntimeError, "image just built"):
            deploy("demo")
        self.assertEqual(3, run.call_count)
        self.assertTrue(all("stop" not in call.args[0] for call in run.call_args_list))


if __name__ == "__main__":
    unittest.main()
