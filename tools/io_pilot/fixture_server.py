"""One local, sequential fixture session. No retries or general HTTP hosting."""

from contextlib import contextmanager
from http.server import HTTPServer
import socket
import threading
import time


class FixtureServer(HTTPServer):
    timeout = 0.05  # handle_request's idle accept poll
    request_seconds = 3
    session_seconds = 35
    teardown_seconds = 1

    def __init__(self, handler, clock=time.monotonic):
        super().__init__(("127.0.0.1", 0), handler)
        self.clock = clock
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.active = None

    def server_activate(self):
        super().server_activate()
        self.socket.settimeout(self.timeout)

    def interrupt(self, connection):
        # A timer from a completed request must not interrupt a later request.
        with self.lock:
            if self.active is not connection or connection is None:
                return
            self.stopping.set()
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # Already closed.

    def process_request(self, connection, address):
        with self.lock:
            if self.stopping.is_set():
                self.shutdown_request(connection)
                return
            self.active = connection
            now = self.clock()
            self.request_end = min(self.session_end, now + self.request_seconds)
            timer = threading.Timer(max(0, self.request_end - now), self.interrupt, (connection,))
        # Arm before the stdlib reads the request line/headers. Absolute expiry
        # interrupts the underlying socket even if a buffered read keeps progressing.
        timer.daemon = True
        timer.start()
        try:
            super().process_request(connection, address)
        finally:
            with self.lock:
                self.active = None
            timer.cancel()

    def dispatch(self, payload):
        with self.lock:
            if (self.stopping.is_set() or self.clock() >= self.request_end or
                    self.primary.error or self.primary.final):
                raise ValueError("expired, cancelled or completed fixture session")
        # Only the single serving thread dispatches. Do not hold cancellation's
        # lock while running application code for an already-admitted request.
        return self.primary.reply(payload)

    def serve(self):
        while not self.stopping.is_set() and self.clock() < self.session_end:
            self.handle_request()

    @contextmanager
    def running(self, primary):
        self.primary = primary
        self.session_end = self.clock() + self.session_seconds
        thread = threading.Thread(target=self.serve, daemon=True)
        thread.start()
        try:
            yield
        finally:
            self.stopping.set()
            self.interrupt(self.active)
            thread.join(self.teardown_seconds)
            if thread.is_alive():
                raise RuntimeError("fixture server did not stop within teardown budget")
