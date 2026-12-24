"""The board, running for one test."""
import http.client
import json
import socket
import subprocess
import sys

from support.base import ROOT, Base

BOARD = ROOT / "scripts/board.py"
WEB = ROOT / "scripts/web"


class BoardBase(Base):
    def setUp(self):
        super().setUp()
        self.port = self.reserve_port()

    def reserve_port(self):
        """The tests run side by side: each holds its port over UDP until it ends, and its board listens there over TCP."""
        for port in range(45000, 49000):
            held = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                held.bind(("127.0.0.1", port))
            except OSError:  # another test has it
                held.close()
                continue
            self.addCleanup(held.close)
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)):  # nobody else listens there
                    return str(port)
        self.fail("no free port for the board")

    def board(self, action):
        r = subprocess.run([sys.executable, str(BOARD), action, "--port", self.port], env=self.env, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return r.stdout.strip()

    def serve(self):
        self.addCleanup(self.board, "stop")
        self.board("start")

    def ask(self, path, method="GET", body=None, **headers):
        """The status and the raw answer. In the names of the headers, _ is -."""
        c = http.client.HTTPConnection("127.0.0.1", int(self.port), timeout=10)
        c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, r.read()

    def ask_json(self, *args, **kw):
        status, answer = self.ask(*args, **kw)
        return status, json.loads(answer)

    def shown(self):
        """The only run, as the board tells it to the page."""
        return self.ask_json("/api/runs")[1]["runs"][0]

    @property
    def ours(self):
        """What the board's own page sends when it asks for a change."""
        return {"Origin": f"http://127.0.0.1:{self.port}"}
