#!/usr/bin/env python3
"""konstruct board: local web page over every run in ~/.konstruct. It only writes to take a pull request out of draft.

board.py start | always | stop | serve   [--port N]

`always` keeps it running as a macOS login service; `stop` also turns that off.
"""
import argparse
import http.client
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import github

PAGE = Path(__file__).with_name("board.html")
PORT = int(os.environ.get("KONSTRUCT_PORT") or 4517)
MEDIA = {".webm": "video/webm", ".png": "image/png"}
LABEL = "tech.kodim.konstruct.board"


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


def pr_of(run):
    return next((s["pr"] for s in runs() if s["run"] == run and s.get("pr")), None)


def read_file(run, name):
    """Only a listed file of an existing run: anything else is None."""
    root = runs_dir()
    known = {f"{p.parent.parent.name}/{p.parent.name}": p.parent for p in root.glob("*/*/state.json")}
    folder = known.get(run)
    return (folder / name).read_bytes() if folder and name in files_of(folder) else None


def media(run, name):
    """A video or screenshot that QA left in an existing run: anything else is None."""
    folder = next((p.parent / "qa" for p in runs_dir().glob("*/*/state.json") if f"{p.parent.parent.name}/{p.parent.name}" == run), None)
    return next((p for p in folder.glob("*") if p.name == name and p.suffix in MEDIA), None) if folder else None


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body, kind="application/json; charset=utf-8", **headers):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; media-src 'self'")
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        """Another website resolving its own name to 127.0.0.1 must not reach the runs."""
        return (self.headers.get("Host") or "").rsplit(":", 1)[0] in ("localhost", "127.0.0.1")

    def do_POST(self):
        # Any website can send a POST here: only the board's own page may write.
        if not self.local() or self.headers.get("Origin") != f"http://{self.headers['Host']}":
            return self.reply(403, b"{}")
        url = urlparse(self.path)
        found = pr_of(parse_qs(url.query).get("run", [""])[0]) if url.path == "/api/ready" else None
        self.reply(200, json.dumps(github.ready(found)).encode()) if found else self.reply(404, b"{}")

    def do_GET(self):
        if not self.local():
            return self.reply(403, b"{}")
        url = urlparse(self.path)
        if url.path == "/":
            return self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if url.path == "/api/health":
            return self.reply(200, json.dumps({"app": "konstruct", "pid": os.getpid(), "file": __file__}).encode())
        if url.path == "/api/runs":
            return self.reply(200, json.dumps(board()).encode())
        if url.path == "/api/pr":
            found = pr_of(parse_qs(url.query).get("run", [""])[0])
            return self.reply(200, json.dumps(github.pull(found)).encode()) if found else self.reply(404, b"{}")
        if url.path == "/api/pending":
            prs = {s["run"]: s["pr"] for s in runs() if s.get("pr")}
            data = github.pending(list(prs.values())) if prs else {}
            return self.reply(200, json.dumps({run: data[u] for run, u in prs.items() if u in data}).encode())
        if url.path == "/api/file":
            q = parse_qs(url.query)
            body = read_file(q.get("run", [""])[0], q.get("name", [""])[0])
            return self.reply(200, body, "text/plain; charset=utf-8") if body is not None else self.reply(404, b"{}")
        if url.path == "/api/media":
            q = parse_qs(url.query)
            path = media(q.get("run", [""])[0], q.get("name", [""])[0])
            return self.play(path) if path else self.reply(404, b"{}")
        self.reply(404, b"{}")

    def play(self, path):
        """Browsers ask for a video in pieces: without them it cannot be moved forward."""
        body, kind = path.read_bytes(), MEDIA[path.suffix]
        m = re.fullmatch(r"bytes=(\d+)-(\d*)|bytes=-(\d+)", self.headers.get("Range") or "")
        if not m:
            return self.reply(200, body, kind, Accept_Ranges="bytes")
        first = int(m[1]) if m[1] else max(0, len(body) - int(m[3]))
        last = min(int(m[2] or len(body)), len(body) - 1)
        if first > last:
            return self.reply(416, b"", kind, Content_Range=f"bytes */{len(body)}")
        self.reply(206, body[first:last + 1], kind, Accept_Ranges="bytes", Content_Range=f"bytes {first}-{last}/{len(body)}")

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


def wait(port, up=True):
    for _ in range(50):
        if bool(health(port)) == up:
            return True
        time.sleep(0.1)
    return False


def agent():
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def is_service(port):
    return agent().exists() and str(port) in plistlib.loads(agent().read_bytes())["ProgramArguments"]


def copy_files():
    """The plugin's folder changes with every version; the service runs this copy. True if it changed."""
    folder, changed = home() / "board", False
    folder.mkdir(parents=True, exist_ok=True)
    for src in (Path(__file__), Path(github.__file__), PAGE):
        dst = folder / src.name
        if not dst.exists() or dst.read_bytes() != src.read_bytes():
            shutil.copyfile(src, dst)
            changed = True
    return changed


def kill(port):
    if alive := health(port):
        os.kill(alive["pid"], signal.SIGTERM)
        wait(port, up=False)
    return bool(alive)


def load_service():
    launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    for _ in range(20):  # bootout returns before launchd has really let go
        if (r := launchctl("bootstrap", f"gui/{os.getuid()}", str(agent()))).returncode == 0:
            return
        time.sleep(0.25)
    sys.exit(f"launchd refused the service: {r.stderr.strip()}")


def always(port):
    if sys.platform != "darwin":
        sys.exit("`always` works on macOS only; on Linux run `board.py serve` from a systemd user unit")
    copy_files()
    launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    kill(port)
    agent().parent.mkdir(parents=True, exist_ok=True)
    agent().write_bytes(plistlib.dumps({
        "Label": LABEL,
        # `which` gives the stable link; sys.executable has the version in its path.
        "ProgramArguments": [shutil.which("python3") or sys.executable, str(home() / "board/board.py"), "serve", "--port", str(port)],
        "EnvironmentVariables": {"KONSTRUCT_HOME": str(home())},
        "RunAtLoad": True, "KeepAlive": True, "ProcessType": "Background",
    }))
    load_service()


def start(port):
    alive = health(port)
    if is_service(port):
        if copy_files() or not alive:
            load_service()
        return
    if alive and alive.get("file") != __file__:  # left running by another version of the plugin
        kill(port)
        alive = None
    if not alive:
        subprocess.Popen([sys.executable, __file__, "serve", "--port", str(port)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop(port):
    was_service = is_service(port)
    if was_service:
        launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
        agent().unlink()
    print("stopped" if kill(port) or was_service else "not running")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["start", "always", "stop", "serve"])
    p.add_argument("--port", type=int, default=PORT)
    a = p.parse_args()
    if a.action == "serve":
        ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
    if a.action == "stop":
        return stop(a.port)
    (always if a.action == "always" else start)(a.port)
    if not wait(a.port):
        sys.exit(f"the board did not start: is port {a.port} taken? Try --port or KONSTRUCT_PORT")
    print(f"http://localhost:{a.port}")


if __name__ == "__main__":
    main()
