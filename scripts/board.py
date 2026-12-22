#!/usr/bin/env python3
"""konstruct board: read-only local web page over every run in ~/.konstruct.

board.py start | stop | serve   [--port N]
"""
import argparse
import http.client
import json
import os
import signal
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

PAGE = Path(__file__).with_name("board.html")
PORT = int(os.environ.get("KONSTRUCT_PORT") or 4517)


def home():
    return Path(os.environ.get("KONSTRUCT_HOME") or Path.home() / ".konstruct")


def runs_dir():
    return home() / "runs"


def files_of(run):
    return sorted(p.name for p in run.iterdir()
                  if p.suffix in (".md", ".json") and p.name not in ("state.json", "mutating.json"))


def board():
    """Every run, and every repo with its client and project (null when nobody placed it)."""
    try:
        places = json.loads((home() / "projects.json").read_text())
    except (OSError, json.JSONDecodeError):
        places = {}
    found = runs()
    names = {**{r: Path(r).name for r in places}, **{s["repo"]: s["repo_name"] for s in found}}
    nowhere = {"client": None, "project": None}
    return {"repos": [{"repo": r, "name": n, **places.get(r, nowhere)} for r, n in names.items()],
            "runs": [{**s, **places.get(s["repo"], nowhere)} for s in found]}


def runs():
    out = []
    for path in runs_dir().glob("*/*/state.json"):
        try:
            s = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue  # one broken run must not hide the others
        s.pop("config", None)
        out.append({**s, "run": f"{path.parent.parent.name}/{path.parent.name}", "files": files_of(path.parent)})
    return sorted(out, key=lambda s: s["updated"], reverse=True)


def read_file(run, name):
    """Only a listed file of an existing run: anything else is None."""
    root = runs_dir()
    known = {f"{p.parent.parent.name}/{p.parent.name}": p.parent for p in root.glob("*/*/state.json")}
    folder = known.get(run)
    return (folder / name).read_bytes() if folder and name in files_of(folder) else None


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # Another website resolving its own name to 127.0.0.1 must not read the runs.
        if (self.headers.get("Host") or "").rsplit(":", 1)[0] not in ("localhost", "127.0.0.1"):
            return self.reply(403, b"{}")
        url = urlparse(self.path)
        if url.path == "/":
            return self.reply(200, PAGE.read_bytes(), "text/html")
        if url.path == "/api/health":
            return self.reply(200, json.dumps({"app": "konstruct", "pid": os.getpid(), "file": __file__}).encode())
        if url.path == "/api/runs":
            return self.reply(200, json.dumps(board()).encode())
        if url.path == "/api/file":
            q = parse_qs(url.query)
            body = read_file(q.get("run", [""])[0], q.get("name", [""])[0])
            return self.reply(200, body, "text/plain") if body is not None else self.reply(404, b"{}")
        self.reply(404, b"{}")

    def log_message(self, *_):
        pass


def health(port):
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        c.request("GET", "/api/health")
        data = json.loads(c.getresponse().read())
        return data if data.get("app") == "konstruct" else None
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["start", "stop", "serve"])
    p.add_argument("--port", type=int, default=PORT)
    a = p.parse_args()
    url = f"http://localhost:{a.port}"
    if a.action == "serve":
        ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
    alive = health(a.port)
    if a.action == "stop":
        if alive:
            os.kill(alive["pid"], signal.SIGTERM)
        print("stopped" if alive else "not running")
        return
    if alive and alive.get("file") != __file__:  # left running by another version of the plugin
        os.kill(alive["pid"], signal.SIGTERM)
        for _ in range(30):
            if not health(a.port):
                break
            time.sleep(0.1)
        alive = None
    if not alive:
        subprocess.Popen([sys.executable, __file__, "serve", "--port", str(a.port)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(30):
            time.sleep(0.1)
            if health(a.port):
                break
        else:
            sys.exit(f"the board did not start: is port {a.port} taken? Try --port or KONSTRUCT_PORT")
    print(url)


if __name__ == "__main__":
    main()
