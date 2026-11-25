"""Hermetic lifecycle checks; --client additionally guards the real verifier launches."""

from email.message import Message
from http.server import HTTPServer
from types import SimpleNamespace
import socket
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from benchmark import Handler, ScriptedPrimary, run
from fixture_server import FixtureServer
from fixtures import REFERENCE, TARGET


class ServerTest(unittest.TestCase):
    def setUp(self):
        # A fake transport and clock: no sockets, sleeps, slow traffic or hosting.
        self.now = 0
        with patch.object(HTTPServer, "__init__", return_value=None):
            self.server = FixtureServer(Handler, clock=lambda: self.now)
        self.server.session_end = 35
        self.server.primary = ScriptedPrimary("small", False, 350)
        self.conn = Mock()

    def test_absolute_budget_before_dispatch(self):
        body = b'{"input":[]}'
        headers = Message()
        headers["Content-Length"] = str(len(body))

        def read(n):
            self.assertEqual(n, len(body))
            self.now += self.server.request_seconds + 1
            return body

        handler = SimpleNamespace(path="/v1/responses", headers=headers, server=self.server,
                                  rfile=Mock(read=read))
        # Even if the watchdog hasn't been scheduled yet and a valid body
        # arrives complete, the absolute deadline is checked before dispatch.
        with patch.object(HTTPServer, "process_request", side_effect=lambda *_: Handler.do_POST(handler)):
            self.server.process_request(self.conn, None)
        self.assertEqual(0, self.server.primary.round)
        self.assertIn("expired", self.server.primary.error)

    def test_timer_cancels_active_transport_and_is_not_reused(self):
        self.now = 34  # Session budget is smaller than the per-request budget.
        with patch("fixture_server.threading.Timer") as timer:
            def handle(*args):
                timer.return_value.start.assert_called_once()
                delay, expire, (conn,) = timer.call_args.args
                self.assertEqual(1, delay)
                self.assertIs(conn, self.conn)
                expire(conn)
                with self.assertRaises(ValueError):
                    self.server.dispatch({"input": []})
            with patch.object(HTTPServer, "process_request", side_effect=handle):
                self.server.process_request(self.conn, None)
            timer.return_value.cancel.assert_called_once()
        self.conn.shutdown.assert_called_once_with(socket.SHUT_RDWR)
        self.server.active = Mock()
        self.server.interrupt(self.conn)
        self.server.active.shutdown.assert_not_called()
        self.assertEqual(0, self.server.primary.round)

    def test_teardown_interrupts_and_bounds_join(self):
        with patch("fixture_server.threading.Thread") as thread:
            thread.return_value.is_alive.return_value = True
            with self.assertRaisesRegex(RuntimeError, "teardown budget"):
                with self.server.running(self.server.primary):
                    self.server.active = self.conn
            self.conn.shutdown.assert_called_once_with(socket.SHUT_RDWR)
            thread.return_value.join.assert_called_once_with(self.server.teardown_seconds)


def client_regression():
    # Observe the *executed* argv at the subprocess boundary; fail before a
    # regression could launch the old bare interpreter. Use no alternate code
    # in the fixture, only the real client's ordinary fixed generation scenario.
    execute = subprocess.run
    for enabled in (False, True):
        launches = []

        def guard(argv, **options):
            if "unittest" in argv:
                assert argv[:2] == ["/usr/bin/sandbox-exec", "-p"], "unconfined verifier"
                assert "(deny network*)" in argv[2] and "(allow network" not in argv[2]
                assert "(deny file-write*)" in argv[2] and "(allow file-write" not in argv[2]
                assert argv[-5:] == ["-BEsS", "-m", "unittest", "-v", TARGET]
                assert sorted(p.name for p in options["cwd"].iterdir()) == sorted([REFERENCE, TARGET])
                assert options["stdin"] == subprocess.DEVNULL and options["timeout"] <= 5
                launches.append(True)
            return execute(argv, **options)

        with patch.object(subprocess, "run", guard):
            run("generate", enabled, 350)
        assert launches == [True], "expected exactly one actual confined verifier"
        print(f"confined post-run unittest: routing enabled={enabled}: PASS")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("verification requires assertions")
    if sys.argv[1:] == ["--client"]:
        client_regression()
    else:
        unittest.main()
