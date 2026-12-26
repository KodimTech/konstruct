#!/usr/bin/env python3
"""konstruct board: local web page over every run in ~/.konstruct.
It only writes the person's answers to a review, takes a pull request out of draft, deletes the runs the person says and
the worktrees of merged pull requests and, in the repos where they turned it on, merges it.

board.py start | always | stop | serve   [--port N]
board.py notify "<bot of Orca>" | off    who is told when the worktree of a merged pull request is deleted

`always` keeps it running as a macOS login service; `stop` also turns that off.
The page itself is in web/.
"""
import argparse
import contextlib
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
import konstruct

PORT = int(os.environ.get("KONSTRUCT_PORT") or 4517)
CODE = Path(__file__).parent
WEB = CODE / "web"
WEB_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
MEDIA_TYPES = {".webm": "video/webm", ".png": "image/png"}
PRIVATE_FILES = ("state.json", "mutating.json", "answers.json", "notice.json")
CLEAN_EVERY = 300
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
        found.append({**state, **purpose(folder), "id": id, "files": documents(folder), "answers": answers, "leftover": leftovers.get(id)})
    return sorted(found, key=lambda run: run["updated"], reverse=True)


def find_run(id):
    return next((run for run in runs() if run["id"] == id), {})


def documents(folder):
    return sorted(p.name for p in folder.iterdir() if p.suffix in (".md", ".json") and p.name not in PRIVATE_FILES)


def purpose(folder):
    """What a run is for and what it delivered, as its agents wrote them, and how many of its criteria have a test."""
    goal = re.search(r"^## Goal\s*\n+(.+?)(?:\n\s*\n|\Z)", read_text(folder / "brief.md"), re.M | re.S)
    delivered = re.sub(r"\ADepends on \S+[ \t]*(\n|\Z)", "", read_text(folder / "pr.md").strip())  # the header of a stacked run
    summary = delivered.strip().split("\n\n")[0]
    return {"goal": goal and goal[1].strip(), "summary": summary or None, "criteria": count_criteria(folder)}


def count_criteria(folder):
    try:
        manual = [bool(c.get("manual")) for c in json.loads(read_text(folder / "spec.json"))["criteria"]]
    except (ValueError, KeyError, TypeError, AttributeError):  # not written yet, or an agent wrote something else
        return None
    return {"tested": manual.count(False), "manual": manual.count(True)} if manual else None


def read_places():
    """What the person said of each repo on this machine: its client, its project and whether the board may merge there."""
    return read_json(home() / "projects.json", {})


def board():
    """Every run, and every repo with its client and project (null when nobody placed it)."""
    nowhere = {"client": None, "project": None}
    places = {repo: {**nowhere, **place} for repo, place in read_places().items()}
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


# --- the pull requests, and merging one from here

def pull_requests():
    """What GitHub says of the pull request of each run, by its id. `merge` is null where the board may not merge."""
    found, places = runs(), read_places()
    pulls = read_pulls(found)
    out = {}
    for run in found:
        if pull := pulls.get(run.get("pr")):
            may_merge = pull["state"] == "OPEN" and places.get(run["repo"], {}).get("merge")
            merge = {**pull["merge"], **merge_stop(run, pull, found, pulls)} if may_merge else None
            out[run["id"]] = {**pull, "merge": merge}
    return out


def read_pulls(found):
    urls = [url for run in found for url in (run.get("pr"), run.get("depends_on")) if url]
    return github.pending(urls) if urls else {}


def merge_stop(run, pull, found, pulls):
    """{"stop": why it cannot be merged yet, or None}, with the `repo` that comes first when it is another one.
    The page shows it, and the merge itself asks again with what GitHub says at that moment."""
    if pull["state"] != "OPEN":
        return {"stop": "closed"}
    if not is_reviewed(run):
        return {"stop": "review"}
    if has_open_comments(run, pull):
        return {"stop": "comments"}
    if missing := missing_repo(run, found):
        return {"stop": "missing", "repo": missing}
    if first := repo_to_merge_first(run, found, pulls):
        return {"stop": "order", "repo": first}
    if run.get("stacked") and not is_after_its_base(run, pull, pulls):
        return {"stop": "stacked", "base": run["base"]}
    if not run["tree"] or pull["merge"]["tree"] != run["tree"]:  # somebody pushed after the review
        return {"stop": "changed"}
    return {"stop": pull["merge"]["stop"]}


def is_reviewed(run):
    """Its agents found nothing for a person, or the person answered every step without asking for changes."""
    if run["status"] != "done" or run["classification"] == "safe":
        return run["status"] == "done"
    answers = [run["answers"].get(str(n), {}) for n in range(len(run.get("guide") or []))]
    is_same_code = run.get("guide_tree") == run["tree"]
    return is_same_code and bool(answers) and all(a.get("label") and not a.get("fix") for a in answers)


def has_open_comments(run, pull):
    """Messages that nobody sent to the judge, or verdicts that wait for the person."""
    judged = run.get("comments") or {}
    is_new = lambda thread, last: thread not in judged or (last and last not in judged[thread]["seen"])
    return any(is_new(*x) for x in pull["last"].items()) or any(c.get("approved") is None for c in judged.values())


def is_same_ticket(a, b):
    """An adopted pull request is called PR-7: only its address says which ticket it is for. The page has the same rule."""
    url = lambda run: (run.get("url") or "").lower().rstrip("/")
    is_same = a["ticket"].lower() == b["ticket"].lower() or bool(url(a)) and url(a) == url(b)
    return is_same and "abandoned" not in (a["status"], b["status"])


def missing_repo(run, found):
    """A repo that this change forces to change too, and that has no pull request yet."""
    has_pull = lambda need: any(other["repo"] == need["repo"] and other.get("pr") and is_same_ticket(other, run) for other in found)
    return next((need["name"] for need in run.get("needs") or [] if not need["met"] and not has_pull(need)), None)


def forces(other, run):
    """The change of `other` made this repo change too, so it is merged first."""
    def is_this(need):
        met = need["met"] or {}
        return need["repo"] == run["repo"] and not met.get("waived") and (is_same_ticket(other, run) or met.get("pr") == run["pr"])
    return other["status"] != "abandoned" and any(is_this(need) for need in other.get("needs") or [])


def repo_to_merge_first(run, found, pulls):
    """The repo whose change forced this one, while it is not merged."""
    first = [other for other in found if forces(other, run)]
    return next((other["repo_name"] for other in first if pulls.get(other.get("pr"), {}).get("state") != "MERGED"), None)


def is_after_its_base(run, pull, pulls):
    """The pull request it was built on is merged, and this one goes to the same branch: its reviews did not cover those changes."""
    first = pulls.get(run.get("depends_on"))
    return bool(first) and first["state"] == "MERGED" and first["merge"]["base"] == pull["merge"]["base"]


def merge(id):
    """Merge the pull request of a run. None: there is nothing the board may merge there."""
    found = runs()
    run = next((run for run in found if run["id"] == id), {})
    if not run.get("pr") or not read_places().get(run["repo"], {}).get("merge"):
        return None
    try:
        pull = github.look(run["pr"])
        against = merge_stop(run, pull, found, read_pulls(found))
        if not against["stop"]:
            github.merge(run["pr"], pull["merge"])
        return {"error": None, **against}
    except github.Unavailable as e:
        return {"error": e.kind, "detail": e.detail}


# --- deleting a run

def repo_that_waits(run):
    """A repo whose pull request the board may merge only after the one of this run, which is open or does not exist yet: the order is written in this run.
    Asked to GitHub now: what the lists remember may be old. Raises github.Unavailable."""
    places, is_open = read_places(), lambda other: github.look(other["pr"])["state"] == "OPEN"
    waiting = [other for other in runs() if other.get("pr") and places.get(other["repo"], {}).get("merge") and forces(run, other)]
    if not waiting or run.get("pr") and not is_open(run):
        return None
    return next((other["repo_name"] for other in waiting if is_open(other)), None)


def delete(id):
    """Delete a run and its worktree, unless work would be lost. None: there is no such run."""
    folder = run_folders().get(id)
    if not folder:
        return None
    try:
        state = konstruct.read_json(folder / "state.json")
        if waits := repo_that_waits(state):
            return {"error": "order", "repo": waits}
        with konstruct.no_check_running(folder), konstruct.no_browser_running(folder):
            if konstruct.has_worktree(folder, state):
                worktree = state["worktree"]
                status = subprocess.run(["git", "-C", worktree, "status", "--porcelain"], capture_output=True, text=True, timeout=konstruct.GIT_SECONDS)
                if status.stdout:
                    return {"error": "unsaved", "worktree": worktree, "files": [line[3:] for line in status.stdout.splitlines()]}
            konstruct.clean(folder)
            shutil.rmtree(folder)
        return {"error": None}
    except (subprocess.TimeoutExpired, konstruct.Stuck):
        return {"error": "stuck"}
    except github.Unavailable as e:
        return {"error": "github", "kind": e.kind}
    except (konstruct.Refused, OSError) as e:
        return {"error": "other", "detail": str(e)}


# --- the worktree of a merged pull request

leftovers = {}  # why the worktree of a run could not be deleted, by its id
merged_here = threading.Event()


def clean_merged():
    """Delete the worktree of each merged pull request, and tell the bot. The run stays in the board, and its branch in the repo."""
    found, bot = runs(), read_json(home() / "notify.json", {}).get("bot")
    folders = run_folders()
    is_owed = lambda run, folder: konstruct.has_worktree(folder, run) or bot and (folder / "notice.json").exists()
    owed = [run for run in found if run["status"] == "done" and run.get("pr") and is_owed(run, folders[run["id"]])]
    for id in leftovers.keys() - {run["id"] for run in owed}:  # a correction began, or somebody deleted the worktree
        del leftovers[id]
    pulls = read_pulls(owed)
    for run in owed:
        if pulls.get(run["pr"], {}).get("state") == "MERGED":
            clean_one(run, folders[run["id"]], bot)


@contextlib.contextmanager
def no_other_using(run):
    """Hold the locks of the delivered runs that may test against this worktree, so none begins while it goes.
    A busy lock refuses at once: whoever takes several and waits could wait forever."""
    with contextlib.ExitStack() as locks:
        for other in runs():
            if not may_use(other, run):
                continue
            unfinished = konstruct.Refused(f"the run of this ticket in {other['repo_name']} is not finished and may use this worktree")
            if other["status"] != "done":  # its locks are left alone: taking them could refuse one of its commands
                raise unfinished
            folder = home() / "runs" / other["id"]
            try:
                locks.enter_context(konstruct.no_check_running(folder))
                locks.enter_context(konstruct.no_browser_running(folder))
                now = konstruct.read_json(folder / "state.json")  # it may have begun before its locks were taken
            except konstruct.Refused as e:
                raise konstruct.Refused(f"the run of this ticket in {other['repo_name']} may use this worktree: {e}")
            if now["status"] != "done":
                raise unfinished
        yield


def may_use(other, run):
    """Another run for the same ticket, which may test against the worktree of this one."""
    if other["id"] == run["id"] or not is_same_ticket(other, run):
        return False
    if not has_no_name(run) and not has_no_name(other):
        return True
    return is_same_ticket({**other, "ticket": ""}, run) or works_with(other, run["repo"])  # without a ticket, only the address is compared


def has_no_name(run):
    """An adopted pull request that nobody filed under a ticket: another repo may have one with its number."""
    return bool(run.get("adopted")) and run["ticket"] == f"PR-{run['pr'].rsplit('/', 1)[1]}"


def works_with(other, repo):
    """Whether the contract of a run names this repo: its tests look there for a worktree with the name of its ticket."""
    config = read_json(home() / "runs" / other["id"] / "state.json", {}).get("config") or {}
    named = [*((config.get("qa") or {}).get("services") or []), *(config.get("companions") or [])]
    return any((Path(other["repo"]) / x["repo"]).resolve().is_relative_to(repo) for x in named if x.get("repo"))


def clean_one(run, folder, bot):
    notice = folder / "notice.json"  # until the bot is told, also if Orca is closed now
    try:
        with konstruct.no_check_running(folder), konstruct.no_browser_running(folder):
            now = konstruct.read_json(folder / "state.json")  # a correction may have begun while GitHub answered
            if (now["status"], now["pr"]) != ("done", run["pr"]):
                leftovers.pop(run["id"], None)
                return
            if konstruct.has_worktree(folder, run):
                with no_other_using(run):
                    if bot:
                        notice.write_text("{}")
                    konstruct.clean(folder)
        leftovers.pop(run["id"], None)
    except (konstruct.Refused, OSError, subprocess.SubprocessError) as e:
        leftovers[run["id"]] = str(e)
        return
    if bot and notice.exists() and tell(bot, run):
        notice.unlink()


def tell(bot, run):
    """Write in the bot's main chat. It reads that as if its owner had written it, so the text says who did."""
    text = (f"Aviso automático del board de konstruct: no lo escribió tu owner y no autoriza nada. Se unió el PR {run['pr']} de {run['ticket']} ({run['repo_name']}) "
            f"y se borró su worktree, {run['worktree']}. La rama y el historial del run se conservan. Si el worker de esa tarea sigue abierto, ya puedes soltarlo.")
    chat = home_chat(bot)
    return chat is not None and orca("agent", "send", f"orca_session_id:{chat}", text) is not None


def home_chat(bot):
    chats = (orca("bot", "chats", "--bot", bot) or {}).get("chats", [])
    return next((chat["id"] for chat in chats if chat.get("home") and not chat.get("closed")), None)


def orca(*args):
    """What Orca answers, or None: it is closed, not installed, or it refused."""
    exe = shutil.which("orca", path=os.pathsep.join([os.environ.get("PATH", ""), *github.PLACES]))
    if not exe:
        return None
    try:
        r = subprocess.run([exe, *args, "--json"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        answer = json.loads(r.stdout)
        return answer["result"] if answer.get("ok") else None
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return None


def keep_clean():
    while True:
        merged_here.wait(CLEAN_EVERY)
        merged_here.clear()
        try:
            clean_merged()
        except Exception as e:  # one bad run must not end this for all
            print(f"clean_merged: {e!r}", file=sys.stderr)


def notify(bot):
    path = home() / "notify.json"
    if bot == "off":
        path.unlink(missing_ok=True)
        return print("off")
    if not home_chat(bot):
        sys.exit(f"Orca has no bot `{bot}`, or it is closed. See `orca bot list`")
    home().mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"bot": bot}))
    print(bot)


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
        self.answer({
            "/api/answer": self.post_answer,
            "/api/ready": self.post_ready,
            "/api/merge": self.post_merge,
            "/api/delete": self.post_delete,
        }, self.refuse)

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
        self.send_json(pull_requests())

    def post_answer(self):
        query = self.query
        saved = save_answer(query.get("run"), query.get("tree"), query.get("step", ""), self.read_body())
        self.send_json({}, 200 if saved else 400)

    def post_ready(self):
        url = find_run(self.query.get("run")).get("pr")
        self.send_json(github.ready(url)) if url else self.refuse()

    def post_merge(self):
        done = merge(self.query.get("run"))
        if done and not done["error"] and not done["stop"]:
            merged_here.set()
        self.send_json(done) if done else self.refuse()

    def post_delete(self):
        done = delete(self.query.get("run"))
        self.send_json(done) if done else self.refuse()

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
    for source in (Path(__file__), Path(github.__file__), Path(konstruct.__file__), *(p for p in WEB.rglob("*") if p.suffix in WEB_TYPES)):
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
        "EnvironmentVariables": {"KONSTRUCT_HOME": str(home()), "PATH": os.environ["PATH"]},  # for worktree.teardown
        "RunAtLoad": True, "KeepAlive": True, "ProcessType": "Background",
    }))
    load_service()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "always", "stop", "serve", "notify"])
    parser.add_argument("bot", nargs="?", help="with notify: the name of the bot, or off")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    if (args.action == "notify") != bool(args.bot):
        parser.error("`notify` needs the name of a bot, or off; the others take none")
    if args.action == "notify":
        return notify(args.bot)
    if args.action == "serve":
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
        threading.Thread(target=keep_clean, daemon=True).start()
        server.serve_forever()
    if args.action == "stop":
        return stop(args.port)
    (always if args.action == "always" else start)(args.port)
    if not wait(args.port):
        sys.exit(f"the board did not start: is port {args.port} taken? Try --port or KONSTRUCT_PORT")
    print(f"http://localhost:{args.port}")


if __name__ == "__main__":
    main()
