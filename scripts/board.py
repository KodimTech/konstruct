#!/usr/bin/env python3
"""konstruct board: local web page over every run in ~/.konstruct.
It only writes the person's answers to a review, and takes a pull request out of draft.

board.py start | always | stop | serve   [--port N]

`always` keeps it running as a macOS login service; `stop` also turns that off.
The page itself is in web/.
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
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlparse

import github

PORT = int(os.environ.get("KONSTRUCT_PORT") or 4517)
CODE = Path(__file__).parent
WEB = CODE / "web"
WEB_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
MEDIA_TYPES = {".webm": "video/webm", ".png": "image/png"}
PRIVATE_FILES = ("state.json", "mutating.json", "answers.json")
SECURITY_POLICY = ("default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; "
                   "img-src 'self' data:; media-src 'self'")


# --- the runs, as konstruct.py leaves them in ~/.konstruct

def home():
    return Path(os.environ.get("KONSTRUCT_HOME") or Path.home() / ".konstruct")


def run_folders():
    """Every run by its id: <repo>/<ticket>."""
    return {f"{p.parent.parent.name}/{p.parent.name}": p.parent for p in (home() / "runs").glob("*/*/state.json")}


def read_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def read_text(path):
    try:
        return path.read_text()
    except OSError:
        return ""


def runs():
    """The state of every run with what its folder adds, the last one updated first."""
    found = []
    for id, folder in run_folders().items():
        state = read_json(folder / "state.json", None)
        if state is None:
            continue  # one broken run must not hide the others
        state.pop("config", None)
        answers = read_answers(folder).get(state.get("guide_tree"), {})
        found.append({**state, **purpose(folder), "id": id, "files": documents(folder), "answers": answers})
    return sorted(found, key=lambda run: run["updated"], reverse=True)


def find_run(id):
    return next((run for run in runs() if run["id"] == id), {})


def documents(folder):
    return sorted(p.name for p in folder.iterdir() if p.suffix in (".md", ".json") and p.name not in PRIVATE_FILES)


def purpose(folder):
    """What a run is for and what it delivered, as its agents wrote them, and how many of its criteria have a test."""
    goal = re.search(r"^## Goal\s*\n+(.+?)(?:\n\s*\n|\Z)", read_text(folder / "brief.md"), re.M | re.S)
    summary = read_text(folder / "pr.md").strip().split("\n\n")[0]
    return {"goal": goal and goal[1].strip(), "summary": summary or None, "criteria": count_criteria(folder)}


def count_criteria(folder):
    try:
        manual = [bool(c.get("manual")) for c in json.loads(read_text(folder / "spec.json"))["criteria"]]
    except (ValueError, KeyError, TypeError, AttributeError):  # not written yet, or an agent wrote something else
        return None
    return {"tested": manual.count(False), "manual": manual.count(True)} if manual else None


def board():
    """Every run, and every repo with its client and project (null when nobody placed it)."""
    places = read_json(home() / "projects.json", {})
    nowhere = {"client": None, "project": None}
    found = runs()
    names = {repo: Path(repo).name for repo in places} | {run["repo"]: run["repo_name"] for run in found}
    return {"repos": [{"repo": repo, "name": name, **places.get(repo, nowhere)} for repo, name in names.items()],
            "runs": [{**run, **places.get(run["repo"], nowhere)} for run in found]}


def find_document(id, name):
    """Only a listed file of an existing run: anything else is None."""
    folder = run_folders().get(id)
    return folder / name if folder and name in documents(folder) else None


def find_media(id, name):
    """A video or screenshot that QA left in an existing run: anything else is None."""
    folder = run_folders().get(id)
    found = (folder / "qa").glob("*") if folder else []
    return next((p for p in found if p.name == name and p.suffix in MEDIA_TYPES), None)


# --- the person's answers to a review, by version of the code and step

ANSWER_FIELDS = {"label": str, "fix": bool, "note": str}
answers_lock = threading.Lock()


def read_answers(folder):
    return read_json(folder / "answers.json", {})


def is_answer(given):
    return isinstance(given, dict) and all(
        name in ANSWER_FIELDS and isinstance(value, ANSWER_FIELDS[name]) for name, value in given.items())


def save_answer(id, tree, step, given):
    """Keep one answer with its run, so every browser shows the same. False: that review has no such step."""
    run = find_run(id)
    if not tree or run.get("guide_tree") != tree or not is_answer(given):
        return False
    if not step.isdecimal() or int(step) >= len(run.get("guide") or []):
        return False
    folder = run_folders()[id]
    with answers_lock:
        answers = read_answers(folder)
        answers.setdefault(tree, {})[str(int(step))] = given
        draft = folder / "answers.json.tmp"
        draft.write_text(json.dumps(answers, indent=2))
        os.replace(draft, folder / "answers.json")
    return True


# --- the server

def find_web_file(path):
    """Only a file of the page: anything else is None."""
    name = "index.html" if path == "/" else path.removeprefix("/")
    return next((p for p in WEB.rglob("*") if p.suffix in WEB_TYPES and p.relative_to(WEB).as_posix() == name), None)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.answer({
            "/api/health": self.get_health,
            "/api/runs": self.get_runs,
            "/api/file": self.get_document,
            "/api/media": self.get_media,
            "/api/pr": self.get_pull,
            "/api/pending": self.get_pending,
        }, self.get_web_file)

    def do_POST(self):
        if not self.is_from_the_page():
            return self.refuse(403)
        self.answer({"/api/answer": self.post_answer, "/api/ready": self.post_ready}, self.refuse)

    def answer(self, routes, otherwise):
        if not self.is_local():
            return self.refuse(403)
        url = urlparse(self.path)
        self.url_path, self.query = url.path, dict(parse_qsl(url.query))
        routes.get(url.path, otherwise)()

    # Who asks

    def is_local(self):
        """Another website resolving its own name to 127.0.0.1 must not reach the runs."""
        return (self.headers.get("Host") or "").rsplit(":", 1)[0] in ("localhost", "127.0.0.1")

    def is_from_the_page(self):
        """Any website can send a POST here: only the board's own page may write.
        Behind a tunnel Origin has its public name, so the browser's own Sec-Fetch-Site, which no page can set, also counts."""
        return (self.headers.get("Sec-Fetch-Site") == "same-origin"
                or self.headers.get("Origin") == f"http://{self.headers['Host']}")

    # What it asks for

    def get_web_file(self):
        self.send_path(find_web_file(self.url_path), WEB_TYPES)

    def get_health(self):
        self.send_json({"app": "konstruct", "pid": os.getpid(), "file": __file__})

    def get_runs(self):
        self.send_json(board())

    def get_document(self):
        path = find_document(self.query.get("run"), self.query.get("name"))
        self.send_path(path, {".md": "text/plain; charset=utf-8", ".json": "text/plain; charset=utf-8"})

    def get_media(self):
        path = find_media(self.query.get("run"), self.query.get("name"))
        self.send_video(path.read_bytes(), MEDIA_TYPES[path.suffix]) if path else self.refuse()

    def get_pull(self):
        url = find_run(self.query.get("run")).get("pr")
        self.send_json(github.pull(url)) if url else self.refuse()

    def get_pending(self):
        urls = {run["id"]: run["pr"] for run in runs() if run.get("pr")}
        pending = github.pending(list(urls.values())) if urls else {}
        self.send_json({id: pending[url] for id, url in urls.items() if url in pending})

    def post_answer(self):
        query = self.query
        saved = save_answer(query.get("run"), query.get("tree"), query.get("step", ""), self.read_body())
        self.send_json({}, 200 if saved else 400)

    def post_ready(self):
        url = find_run(self.query.get("run")).get("pr")
        self.send_json(github.ready(url)) if url else self.refuse()

    def read_body(self):
        """The JSON of the request, or None."""
        try:
            size = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(size)) if 0 < size <= 65536 else None
        except ValueError:
            return None

    # What it gets

    def refuse(self, code=404):
        self.send_json({}, code)

    def send_json(self, data, code=200):
        self.send(code, json.dumps(data).encode(), "application/json; charset=utf-8")

    def send_path(self, path, types):
        self.send(200, path.read_bytes(), types[path.suffix]) if path else self.refuse()

    def send_video(self, body, kind):
        """Browsers ask for a video in pieces: without them it cannot be moved forward."""
        asked = re.fullmatch(r"bytes=(\d+)-(\d*)|bytes=-(\d+)", self.headers.get("Range") or "")
        if not asked:
            return self.send(200, body, kind, {"Accept-Ranges": "bytes"})
        size = len(body)
        first = int(asked[1]) if asked[1] else max(0, size - int(asked[3]))
        last = min(int(asked[2] or size), size - 1)
        if first > last:
            return self.send(416, b"", kind, {"Content-Range": f"bytes */{size}"})
        self.send(206, body[first:last + 1], kind,
                  {"Accept-Ranges": "bytes", "Content-Range": f"bytes {first}-{last}/{size}"})

    def send(self, code, body, kind, headers={}):
        self.send_response(code)
        for name, value in {
            "Content-Type": kind,
            "Content-Length": str(len(body)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": SECURITY_POLICY,
            **headers,
        }.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


# --- starting and stopping it

def health(port):
    """What the board that runs in this port says of itself. None if there is none."""
    try:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        connection.request("GET", "/api/health")
        data = json.loads(connection.getresponse().read())
        return data if data.get("app") == "konstruct" else None
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return None


def wait(port, up=True):
    for _ in range(50):
        if bool(health(port)) == up:
            return True
        time.sleep(0.1)
    return False


def kill(port):
    if alive := health(port):
        os.kill(alive["pid"], signal.SIGTERM)
        wait(port, up=False)
    return bool(alive)


def start(port):
    alive = health(port)
    if is_service(port):
        if copy_code() or not alive:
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
        unload_service()
        plist_path().unlink()
    print("stopped" if kill(port) or was_service else "not running")


# --- the macOS login service

LABEL = "tech.kodim.konstruct.board"


def plist_path():
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def is_service(port):
    return plist_path().exists() and str(port) in plistlib.loads(plist_path().read_bytes())["ProgramArguments"]


def copy_code():
    """The plugin's folder changes with every version; the service runs this copy. True if it changed."""
    changed = False
    for source in (Path(__file__), Path(github.__file__), *(p for p in WEB.rglob("*") if p.suffix in WEB_TYPES)):
        copy = home() / "board" / source.relative_to(CODE)
        if not copy.exists() or copy.read_bytes() != source.read_bytes():
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, copy)
            changed = True
    return changed


def unload_service():
    launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")


def load_service():
    unload_service()
    for _ in range(20):  # bootout returns before launchd has really let go
        loaded = launchctl("bootstrap", f"gui/{os.getuid()}", str(plist_path()))
        if loaded.returncode == 0:
            return
        time.sleep(0.25)
    sys.exit(f"launchd refused the service: {loaded.stderr.strip()}")


def always(port):
    if sys.platform != "darwin":
        sys.exit("`always` works on macOS only; on Linux run `board.py serve` from a systemd user unit")
    copy_code()
    unload_service()
    kill(port)
    python = shutil.which("python3") or sys.executable  # `which` gives the stable link; sys.executable has the version in its path
    plist_path().parent.mkdir(parents=True, exist_ok=True)
    plist_path().write_bytes(plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [python, str(home() / "board/board.py"), "serve", "--port", str(port)],
        "EnvironmentVariables": {"KONSTRUCT_HOME": str(home())},
        "RunAtLoad": True, "KeepAlive": True, "ProcessType": "Background",
    }))
    load_service()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "always", "stop", "serve"])
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    if args.action == "serve":
        ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    if args.action == "stop":
        return stop(args.port)
    (always if args.action == "always" else start)(args.port)
    if not wait(args.port):
        sys.exit(f"the board did not start: is port {args.port} taken? Try --port or KONSTRUCT_PORT")
    print(f"http://localhost:{args.port}")


if __name__ == "__main__":
    main()
