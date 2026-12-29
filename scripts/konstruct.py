#!/usr/bin/env python3
"""konstruct run state and gates.

State and artifacts of every run live in ~/.konstruct/runs/<repo>/<ticket>/ (or
$KONSTRUCT_HOME), never in the repository. Agents produce work; this script
decides whether a stage may advance. Python 3.10+, macOS or Linux.
"""
import argparse
import base64
import concurrent.futures
import contextlib
import fcntl
import fnmatch
import hashlib
import http.client
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import github

STAGES = {  # stage: (stages that must be done first, artifact it must write)
    "intake": ([], "brief.md"),
    "spec": (["intake"], "spec.md"),
    "build": (["spec"], "build.md"),
    "security": (["build"], "security.md"),
    "review": (["build"], "review.md"),
    "qa": (["build"], "qa.md"),  # only in runs of a repo with `qa.enabled`
    "approve": (["security", "review", "verify", "qa"], "pr.md"),  # `verify`: only in runs of an older version
}
ALLOW = {  # permission: the one it depends on
    "push": None, "pr": "push", "pr_ready": "pr", "thread_replies": "pr", "thread_resolve": "pr",
    "tracker_status": None, "tracker_comment": None, "issue_create": None,
}
VERDICTS = {  # what the judge says of a PR comment: the fields it must bring
    "applies": ("evidence", "fix"), "other_fix": ("evidence", "fix", "reply"), "rejected": ("evidence", "reply"),
    "done": ("evidence", "reply"), "preference": ("evidence", "reply"), "scope": ("fix", "reply"), "nothing": (),
    "later": ("evidence", "fix", "reply"),  # it is right, and not worth another round of this pull request
}
FIXES = ("applies", "other_fix")  # verdicts that change the code without asking first: the user sees them before the push
UNASKED = "unasked"  # what a decision says when nobody made it: every comment was Copilot's and the repo lets those out
LESSON_FILES = ("conventions.md", "testing.md")  # what every agent reads before it writes or reviews
MARK = github.MARK
LOCAL_ONLY = (".konstruct", ".kickoff")  # folders a team may not want in its repository
CONTRACT = ".konstruct/config.json"
GIT_SECONDS = 20  # to look before cleaning: a disk that is gone may never answer, nor a folder macOS guards until somebody accepts its question
REMOVE_SECONDS = 300  # a big worktree takes a while
TEARDOWN_SECONDS = 300  # of a merged pull request: whoever begins other work waits for it
TEARDOWN_ENV = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "KONSTRUCT_HOME", "SSH_AUTH_SOCK")  # all that a teardown gets: the DATABASE_URL of this session may be of another project
READY_SECONDS = 300  # a cold boot: the first bundle of a big front takes minutes
RUNNER = Path(__file__).with_name("qa.config.js")
PLAYWRIGHT = "1.64.1"
TESTS_RAN = re.compile(  # the summary of a runner that ran at least one test; jest and vitest also count files, which may not even load, and jest a total with the skipped ones
    r"(?m)^(?!\s*Test (?:Suites|Files)\b).*\b[1-9]\d* (?:passed|failed|examples?|runs|tests?)\b")
NONE_RAN = re.compile(  # a runner saying it ran no test: they exit 0 when the name filter matches nothing. Anywhere in the line: a monorepo puts the package first
    r"\b0 examples, 0 failures|\b0 runs, 0 assertions|\bRan 0 tests in|\[no tests to run\]|\[no test files\]|\b0 passing \("
    r"|\bTests:?\s+(?:no tests\b|0 total|(?:\d+ (?:skipped|todo)(?:, | \| | ))+(?:\d+ total|\(\d+\)))"  # jest and vitest
    r"|\bNo test(?:s| files) found, exiting with code 0")  # jest and vitest with --passWithNoTests
SOME_RAN = re.compile(  # the summary of another runner of the same command that did run some. Only a summary: jest, rspec and npm also print the name filter, which may say "3 failed"
    r"\bok +\t(?!.*\[no tests to run\])|\b[1-9]\d* passing \(|\b[1-9]\d* examples?, \d+ failures?\b|\bRan [1-9]\d* tests? in\b"  # go, mocha, rspec, unittest
    r"|\b[1-9]\d* (?:runs|tests), \d+ (?:assertions|failures)\b|\b[1-9]\d* passed\b.* in \d[\d.]*s\b"  # minitest and others like it, pytest
    r"|\bTests:?\s+(?:\d+ \w+(?:, | \| ))*[1-9]\d* (?:passed|failed)\b")  # jest and vitest
NO_TESTS = "the runner says it ran no test: fix what `run` selects"
LIVE = set()  # process groups of the commands under way, to stop them all with the check
STOPPED = threading.Event()  # from then on no command starts
LAUNCH = threading.Lock()  # a command starts and joins LIVE, or finds STOPPED: nothing in between
LANGUAGES = {"chat", "artifacts", "pr", "commit", "code", "tracker"}


class Refused(Exception):
    pass


class Stuck(Refused):
    """Git does not answer."""


class Down(Refused):
    """A service of the app does not come up."""


def home():
    return Path(os.environ.get("KONSTRUCT_HOME") or Path.home() / ".konstruct")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git(cwd, *args, env=None, timeout=None, encoding=None, errors=None):
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env, timeout=timeout,
                           encoding=encoding, errors=errors)
    except subprocess.TimeoutExpired:
        raise Stuck(f"git {' '.join(args)}: no answer from {cwd} in {timeout} s")
    if r.returncode:
        raise Refused(f"git {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip()


def slug(text):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-.") or "task"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        raise Refused(f"missing {path}")
    except json.JSONDecodeError as e:
        raise Refused(f"{path} is not valid JSON: {e}")


def write_json(path, data):
    tmp = Path(f"{path}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)  # others read while we write


def drop_old_stages(s):
    """A run of an older version may have a `verify` stage: with a verdict it stays until a `repair`; without one, nobody can finish it now."""
    s["stages"] = {n: x for n, x in s["stages"].items() if n in STAGES or x["status"] in ("done", "changes")}


@contextlib.contextmanager
def state_of(run):
    """Load the state under a lock and save it if the block does not raise."""
    run = Path(run)
    if not (run / "state.json").is_file():
        raise Refused(f"no run at {run}")
    with open(run / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        s = read_json(run / "state.json")
        drop_old_stages(s)
        yield s
        drop_old_stages(s)  # `repair` may have left a finished one pending
        stages = s["stages"].values()
        s["status"] = (
            "done" if s["stages"]["approve"]["status"] == s["stages"]["intake"]["status"] == "done"
            else "blocked" if any(x["status"] == "blocked" for x in stages)
            else "running"
        )
        s["updated"] = now()
        write_json(run / "state.json", s)


def event(s, stage, kind, text=""):
    s["events"].append({"at": now(), "stage": stage, "kind": kind, "round": s["round"], "text": text})


# --- config -----------------------------------------------------------------

def load_config(repo):
    path = Path(repo) / ".konstruct" / "config.json"
    if not path.is_file():
        raise Refused(f"no {path}: run /konstruct:init first")
    c = read_json(path)
    bad = []
    for key in ("repo", "language", "allow", "commands", "tracker", "human_review", "limits", "worktree"):
        if key not in c:
            bad.append(f"missing key `{key}`")
    if not bad:
        allow = c["allow"] if isinstance(c["allow"], dict) else {}
        if unanswered := [p for p in ALLOW if not isinstance(allow.get(p), bool)]:
            bad.append(f"allow: {', '.join(unanswered)} must be true or false; run /konstruct:init to answer")
        if unknown := sorted(set(allow) - set(ALLOW)):
            bad.append(f"allow: unknown {unknown}; valid: {list(ALLOW)}")
        bad += [f"allow: `{p}` needs `{need}`" for p, need in ALLOW.items() if need and allow.get(p) and not allow.get(need)]
        if allow.get("push") and not c["repo"].get("remote"):
            bad.append("allow: `push` needs `repo.remote`")
        if missing := LANGUAGES - set(c["language"]):
            bad.append(f"language: missing {sorted(missing)}")
        for name in c["commands"].get("gate", []):
            if not c["commands"].get(name):
                bad.append(f"commands.gate names `{name}`, which has no command")
        if not c["repo"].get("default_branch"):
            bad.append("repo.default_branch is empty")
        for key in ("repair_rounds", "command_timeout"):
            if not isinstance(c["limits"].get(key), int) or c["limits"][key] < 0:
                bad.append(f"limits.{key} must be a non-negative integer")
        if not isinstance(c["limits"].get("parallel", 1), int) or c["limits"].get("parallel", 1) < 1:
            bad.append("limits.parallel must be a positive integer")
        if not isinstance(c["human_review"].get("paths"), list):
            bad.append("human_review.paths must be a list")
        if not isinstance(c["human_review"].get("max_lines"), int):
            bad.append("human_review.max_lines must be an integer")
        if (c.get("rules") or {}).get("copilot_fixes", "ask") not in ("ask", "allowed"):  # contracts written before it existed have none
            bad.append("rules.copilot_fixes must be `ask` or `allowed`")
        if not all(x in LOCAL_ONLY for x in c["repo"].get("local_only") or []):
            bad.append(f"repo.local_only: valid folders are {list(LOCAL_ONLY)}")
        qa = c.get("qa") or {}  # contracts written before it existed have none
        services = qa.get("services") or []
        if qa.get("enabled") and not services:
            bad.append("qa.enabled needs qa.services")
        for x in services:
            if not all(isinstance(x.get(k), str) and x[k] for k in ("name", "run", "url")):
                bad.append("qa.services: each one needs name, run and url")
            elif not re.match(r"http://(localhost|127\.0\.0\.1):(\d+|\{[\w-]+\})(/|$)", x["url"]):
                bad.append(f"qa.services `{x['name']}`: url must be local and with its port, like http://localhost:3000 or http://localhost:{{{x['name']}}}")
        if len({x.get("name") for x in services}) < len(services):
            bad.append("qa.services: names must be unique")
        for x in c.get("companions") or []:
            if not isinstance(x.get("repo"), str) or not (x.get("when") or x.get("provides")):
                bad.append("companions: each one needs `repo`, and `when` or `provides`")
            if not isinstance(x.get("when") or [], list):
                bad.append("companions: `when` must be a list of paths")
            if x.get("env") and not (x.get("provides") and re.fullmatch(r"[A-Z][A-Z0-9_]*", x["env"])):
                bad.append("companions: `env` is the name of a variable and needs `provides`")
    if bad:
        raise Refused(f"{path}: " + "; ".join(bad))
    return c


# --- git --------------------------------------------------------------------

def main_checkout(path, timeout=None):
    return Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir", timeout=timeout)).parent


def tree(wt):
    """Hash of everything a commit would contain now, without touching the real index."""
    index = Path(git(wt, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "index"
        if index.exists():
            shutil.copy2(index, tmp)
        env = {**os.environ, "GIT_INDEX_FILE": str(tmp)}
        git(wt, "add", "-A", env=env)
        return git(wt, "write-tree", env=env)


def blob_at(wt, commit, rel, timeout=None):
    """(mode, text) of a file in a commit or a tree, exact to the byte, or None."""
    row = git(wt, "ls-tree", commit, "--", rel, timeout=timeout).split()
    if row[1:2] != ["blob"]:
        return None
    try:
        read = subprocess.run(["git", "-C", str(wt), "cat-file", "blob", row[2]], capture_output=True, check=True, timeout=timeout)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        raise Refused(f"{rel} of {commit} cannot be read in {wt}: {e}")
    return row[0], read.stdout.decode("utf-8", "surrogateescape")


def tree_with(wt, base, texts):
    """The hash of the tree `base` with the text of these files changed, {path: text}, and nothing else: they keep their mode."""
    with tempfile.TemporaryDirectory() as d:
        env, file = {**os.environ, "GIT_INDEX_FILE": f"{d}/index"}, Path(d) / "file"
        git(wt, "read-tree", base, env=env)
        for rel, text in texts.items():
            file.write_text(text, "utf-8", "surrogateescape")
            blob = git(wt, "hash-object", "-w", "--no-filters", str(file))
            git(wt, "update-index", "--cacheinfo", f"{blob_at(wt, base, rel)[0]},{blob},{rel}", env=env)
        return git(wt, "write-tree", env=env)


def inside(wt, rel):
    path = (Path(wt) / rel).resolve()
    if not path.is_relative_to(Path(wt).resolve()):
        raise Refused(f"{rel} is outside the worktree")
    return path


def copy_ignored(repo, wt, patterns):
    """Copy local files a worktree lacks. Only ignored ones: they must never reach a commit."""
    copied = []
    for pattern in patterns:
        try:
            found = [(src, src.relative_to(repo)) for src in sorted(repo.glob(pattern))]
        except (ValueError, NotImplementedError) as e:
            raise Refused(f"worktree.copy `{pattern}`: {e}")
        for src, rel in found:
            ignored = subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", str(rel)]).returncode == 0
            if src.is_file() and ignored and not (wt / rel).exists():
                (wt / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, wt / rel)
                copied.append(str(rel))
    return copied


def exclude(repo, file):
    """Keep the folder of `file` out of git on this machine only: a .gitignore would tell the whole team."""
    if subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", "--no-index", file]).returncode:
        path = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
        path.parent.mkdir(exist_ok=True)
        with open(path, "a") as f:
            f.write(f"\n/{file.split('/')[0]}/\n")


def latest(repo, remote, branch):
    """The last commit of a remote branch, fetched."""
    ref = f"refs/konstruct/{os.getpid()}"  # not FETCH_HEAD: another session or an editor may fetch before it is read
    git(repo, "fetch", remote, f"+{branch}:{ref}")
    commit = git(repo, "rev-parse", ref)
    git(repo, "update-ref", "-d", ref)
    return commit


def new_worktree(repo, config, name, branch=None):
    """A worktree at the latest base, or at the latest of another remote branch: (its path, the commit)."""
    branch, remote = f"refs/heads/{branch}" if branch else config["repo"]["default_branch"], config["repo"].get("remote")
    base_sha = latest(repo, remote, branch) if remote else git(repo, "rev-parse", branch)
    root = Path(config["worktree"].get("root") or "../worktrees/{repo}".format(repo=repo.name))
    wt = (repo / root / name).resolve()
    if wt.exists():
        raise Refused(f"{wt} already exists and belongs to no run")
    wt.parent.mkdir(parents=True, exist_ok=True)
    git(repo, "worktree", "add", "--detach", str(wt), base_sha)
    return wt, base_sha


# --- the other repos of the same product --------------------------------------

def run_of(repo, ticket):
    """The latest run of a ticket in another repo, or None."""
    found = [read_json(p) for p in (home() / "runs").glob("*/*/state.json")]
    found = [r for r in found if r["repo"] == str(repo) and slug(r["ticket"]).lower() == slug(ticket).lower() and r["status"] != "abandoned"]
    return max(found, key=lambda r: r["updated"], default=None)


def at(path):
    return git(path, "branch", "--show-current") or git(path, "rev-parse", "--short", "HEAD")


def sibling(repo, rel, ticket):
    """Where another repo's code is for this ticket: its own worktree there, or the main checkout."""
    path = (Path(repo) / rel).resolve()
    if not path.is_dir():
        return {"repo": str(path), "name": path.name, "path": None, "own": False, "run": None}
    main = main_checkout(path)
    run = ticket and run_of(main, ticket)
    own = bool(run) and (Path(run["worktree"]) / ".git").exists()  # without it, another session is deleting the worktree
    return {"repo": str(main), "name": main.name, "path": run["worktree"] if own else str(main), "own": own, "run": run}


def companions(repo, config, ticket):
    out = []
    for x in config.get("companions") or []:
        there = sibling(repo, x["repo"], ticket)
        run, path = there.pop("run"), there["path"]
        out.append({**x, **there, "at": path and at(path), "contract": str(Path(path) / x["provides"]) if path and x.get("provides") else None,
                    "run": run and {k: run[k] for k in ("branch", "status", "pr", "worktree")}})
    return out


def use_contracts(s):
    """The repo's own commands read the contract of this ticket, not whatever is next to the checkout. Returns the hash of each one."""
    used = {}
    for c in companions(s["repo"], s["config"], s["ticket"]):
        if c.get("env") and c["contract"]:
            os.environ[c["env"]] = c["contract"]
            used[c["env"]] = sha(c["contract"]) if Path(c["contract"]).is_file() else None
    return used


def matching(path, patterns):
    # fnmatch's * also crosses "/", and the leading slash lets **/x match at the root
    return next((p for p in patterns if fnmatch.fnmatchcase("/" + path.lower(), p.lower()) or fnmatch.fnmatchcase(path.lower(), p.lower())), None)


def needs_of(s):
    """The other repos that must change because of what this one changed. What the user settled stays."""
    changed = [f for f in git(s["worktree"], "diff", "--no-renames", "--name-only", "-z", s["base_sha"], s["tree"]).split("\0") if f]
    settled = {n["repo"]: n["met"] for n in s.get("needs") or []}
    return [{"repo": c["repo"], "name": c["name"], "branch": s["branch"] if c.get("same_branch") else None, "note": c.get("note"),
             "files": files[:5], "met": settled.get(c["repo"])}
            for c in companions(s["repo"], s["config"], s["ticket"]) if (files := [f for f in changed if matching(f, c.get("when") or [])])]


def unmet(s):
    return [n for n in s.get("needs") or [] if not n["met"] and not (run_of(n["repo"], s["ticket"]) or {}).get("pr")]


def cmd_companion(a):
    """Settle a repo that must change too: the PR somebody opened by hand, or the user says it is not needed."""
    if bool(a.pr) == bool(a.user_decision):
        raise Refused("one of --pr <url> or --user-decision @<file>")
    if a.pr and not a.pr.startswith("https://"):
        raise Refused("--pr needs a URL")
    with state_of(a.run) as s:
        need = next((n for n in s.get("needs") or [] if n["name"] == a.name), None)
        if not need:
            raise Refused(f"this run needs nothing from {a.name}")
        need["met"] = {"pr": a.pr} if a.pr else {"waived": a.user_decision}
        event(s, "approve", "decision", f"{a.name}: {a.pr or a.user_decision}")
        return {"needs": s["needs"]}


def upgrade_graphify():
    """Keep graphify at its latest release. A failure (offline, other installer) never stops the work."""
    if not shutil.which("graphify"):
        raise Refused("graphify is not installed: run /konstruct:init, or `uv tool install graphifyy`")
    why = "installed with neither uv nor pipx"
    for tool in (["uv", "tool"], ["pipx"]):
        if shutil.which(tool[0]):
            try:
                r = subprocess.run([*tool, "upgrade", "graphifyy"], capture_output=True, text=True, timeout=180)
            except subprocess.TimeoutExpired:
                why = "the upgrade ran out of time"
                continue
            if r.returncode == 0:
                why = None
                break
            why = (r.stderr or r.stdout).strip()[-300:]
    r = subprocess.run(["graphify", "--version"], capture_output=True, text=True)
    if r.returncode:
        raise Refused(f"graphify does not run: {(r.stderr or r.stdout).strip()[-300:]}")
    return {"version": r.stdout.split()[-1] if r.stdout.split() else None, "not_upgraded": why}


def build_graph(root, out, timeout, *flags):
    """Graph of the code in `root`, written to `out`. Rebuilding one only reads what changed."""
    graph = Path(root) / out / "graph.json"  # an absolute `out` wins
    try:
        r = subprocess.run(["graphify", "update", ".", *flags], cwd=root, capture_output=True, text=True,
                           timeout=timeout, env={**os.environ, "GRAPHIFY_OUT": str(out)})
    except FileNotFoundError:
        raise Refused("graphify is not installed: run /konstruct:init, or `uv tool install graphifyy`")
    except subprocess.TimeoutExpired:
        raise Refused("`graphify update .` ran out of time (limits.command_timeout)")
    if r.returncode or not graph.is_file():
        raise Refused(f"`graphify update .` built no graph: {(r.stderr or r.stdout).strip()[-600:]}")
    return str(graph)


def run_graph(run, s):
    """The run's own graph. Outside the worktree, so it can never reach the commit."""
    return build_graph(s["worktree"], Path(run).resolve() / "graph", s["config"]["limits"]["command_timeout"], "--no-cluster")


def graph_of_resumed(run, s):
    """Its graph, or None without a worktree: it was delivered and cleaned, maybe by another session while the graph was built."""
    is_there, graph = Path(s["worktree"]).is_dir, None
    try:
        if is_there():
            graph = run_graph(run, s)
    except Refused:
        if is_there():
            raise
    return graph if is_there() else None


def repo_graph(repo, config):
    """Graph of the main checkout, for init and the user's own sessions. Runs build their own."""
    graph = repo / "graphify-out" / "graph.json"
    shared = git(repo, "ls-files", "graphify-out")  # some teams commit it
    if not shared:
        exclude(repo, "graphify-out/graph.json")
    return str(graph) if graph.is_file() else build_graph(repo, "graphify-out", config["limits"]["command_timeout"])


def abandon(run, s):
    """An unfinished run that loses its worktree is history, not work in progress."""
    if s["status"] != "done":
        write_json(run / "state.json", {**s, "status": "abandoned", "updated": now()})


def stages_for(config, adopted=False):
    """An adopted PR was delivered by others: only intake is left, and the rest waits for something to fix."""
    return {n: {"status": "done", "skipped": True} if adopted and n != "intake" else {"status": "pending"}
            for n in STAGES if n != "qa" or (config.get("qa") or {}).get("enabled")}


def hosted(repo, config):
    """(host, owner, repo) of the remote, or None."""
    remote = config["repo"].get("remote")
    return remote and (github.address(git(repo, "config", "--get", f"remote.{remote}.url")) or github.address(git(repo, "remote", "get-url", remote)))


def adoptable(repo, config, url):
    """The pull request somebody else opened, if a run can push to it."""
    here = hosted(repo, config)
    if not config["allow"]["push"]:
        raise Refused("adopting a pull request needs `push`: its fixes go to its own branch")
    try:
        if not here or not github.belongs(url, here):
            raise Refused(f"{url} is not of this repo")
        pr = github.origin(url)
    except github.Unavailable as e:
        raise Refused(f"cannot read {url} ({e.kind}): {e.detail}")
    if pr["state"] != "OPEN":
        raise Refused(f"{url} is {pr['state'].lower()}")
    if pr["fork"] or not pr["can_push"]:
        raise Refused(f"{url} comes from a fork" if pr["fork"] else f"your GitHub account cannot push to {url}")
    return pr


def need_pr_of_base(s, url):
    """The pull request a stacked run waits for must be the one of its base: it is merged first."""
    here = hosted(s["repo"], s["config"])
    try:
        if not here or not github.belongs(url, here):
            raise Refused(f"pr.md: {url} is not of this repo")
        pr = github.origin(url)
    except github.Unavailable as e:
        raise Refused(f"cannot read {url} ({e.kind}): {e.detail}")
    if pr["fork"] or pr["branch"] != s["base"]:
        raise Refused(f"pr.md: {url} is not the pull request of `{s['base']}`, the branch this run starts from")


def others_pr(repo, config, a):
    """Stops a new run when the ticket has an open PR that no run here delivered. Returns why it could not look, or None."""
    if a.another_pr or not (here := hosted(repo, config)):
        return None
    try:
        found = github.about(here, a.ticket, a.url)
    except github.Unavailable as e:
        return f"{e.kind}: {e.detail}"
    if found:
        raise Refused(f"{a.ticket} already has an open pull request that this run did not deliver: " + "; ".join(f"{p['url']} ({p['title']})" for p in found)
                      + ". Ask the user: `/konstruct:fix <url>` attends its comments, --another-pr does the ticket again from the base in a new one")


def for_fix(s):
    """Whether the run is in the hands of `fix`: delivered, somebody else's PR, or a correction, which is not `done` until it is delivered."""
    return s["status"] == "done" or bool(s.get("adopted")) or s["reopened"] > 0


def cmd_start(a):
    repo = main_checkout(a.repo)
    config = load_config(repo)
    repo_id = f"{slug(repo.name)}-{hashlib.sha256(str(repo).encode()).hexdigest()[:6]}"
    if a.pr:
        url, a.pr = a.pr, github.canonical(a.pr)
        if not a.pr:
            raise Refused(f"{url} is not a pull request")
        # The same PR again, whatever ticket it was filed under. Restarted runs have another folder name.
        known = [s for p in (home() / "runs" / repo_id).glob("*/state.json") if ((s := read_json(p)).get("pr") or "").lower() == a.pr.lower() and p.parent.name == slug(s["ticket"])]
        a.ticket = known[0]["ticket"] if known else a.ticket or f"PR-{a.pr.rsplit('/', 1)[1]}"
    elif not a.ticket:
        raise Refused("--ticket or --pr is required")
    elif url := github.canonical(a.ticket) or github.canonical(a.url):
        raise Refused(f"that is a pull request, not a ticket: `/konstruct:fix {url}` attends it, and to start it there use --pr")
    if a.pr and a.base is not None:
        raise Refused("--base is for a ticket: a pull request already has its own")
    run = home() / "runs" / repo_id / slug(a.ticket)
    if a.fix and not a.pr:
        if a.restart:
            raise Refused("--restart would start the ticket over: with --fix it goes only with --pr")
        if not (run / "state.json").exists():
            raise Refused(f"no run here for {a.ticket}: a pull request delivered elsewhere is attended by its URL, with --pr")
        if not for_fix(read_json(run / "state.json")):
            raise Refused(f"{a.ticket} was never delivered: `/konstruct:run {a.ticket}` goes on with it")
    if (run / "state.json").exists():
        s = read_json(run / "state.json")
        if a.pr and (s["pr"] or "").lower() != a.pr.lower():
            raise Refused(f"{a.ticket} already has a run here, with {s['pr'] or 'no pull request yet'}: adopt this one without --ticket")
        if not a.restart:
            if not (a.fix or a.pr) and for_fix(s):
                why = "was already delivered" if s["status"] == "done" else "has a pull request that is being corrected"
                raise Refused(f"{a.ticket} {why}: `/konstruct:fix {a.ticket}` attends it")
            if a.base not in (None, s["base"]):
                raise Refused(f"{a.ticket} already has a run here that starts from `{s['base']}`, not from `{a.base}`: go on with it without --base, or `clean` it and use --restart with --base")
            if s["status"] != "done" and not Path(s["worktree"]).is_dir():
                # --fix never restarts a ticket, so a correction begins again from its pull request.
                again = f"--pr '{s['pr']}' --restart" if for_fix(s) and s["pr"] else "--restart"
                raise Refused(f"worktree {s['worktree']} is gone; use {again} to begin again")
            setup = None
            if s["stages"]["intake"]["status"] == "pending" and Path(s["worktree"]).is_dir():
                # Nothing began: the setup failed or never ran. The contract may have been fixed since.
                with state_of(run) as s:
                    s["config"], s["stages"], setup = config, stages_for(config, s.get("adopted")), config["worktree"].get("setup")
                copy_ignored(repo, Path(s["worktree"]), config["worktree"].get("copy", []))
            elif (s.get("conflicts") or {}).get("sha") and s["stages"]["spec"]["status"] != "done":
                setup = config["worktree"].get("setup")  # `repair` merged the base and gave it once: nobody knows whether it ran
            drop_old_stages(s)
            run = run.with_name(slug(s["ticket"]))  # its real name: macOS also opens SHOP-1 as shop-1
            with contextlib.suppress(Refused), no_check_running(run):  # it puts back what an older version left broken
                pass
            cleaned = clean_merged(run)  # maybe also the worktree of this run
            return {"mode": "resume", "run": str(run), "graph": graph_of_resumed(run, s), "setup": setup, **cleaned, "companions": companions(repo, s["config"], a.ticket), "state": s}
        if Path(s["worktree"]).exists():
            raise Refused("the previous worktree still exists; `clean` it before --restart")
    if a.base is not None:
        remote, ref = config["repo"].get("remote"), f"refs/heads/{a.base}"
        if not remote:
            raise Refused("--base needs `repo.remote`: the pull request goes against a branch there")
        if ref not in git(repo, "ls-remote", remote, ref).split():
            raise Refused(f"`{a.base}` is not a branch of {remote}")
    pr, not_checked = (adoptable(repo, config, a.pr), None) if a.pr else (None, others_pr(repo, config, a))
    if (run / "state.json").exists():
        abandon(run, s)
        run.rename(run.with_name(f"{run.name}.{int(time.time())}"))

    wt, base_sha = new_worktree(repo, config, slug(a.ticket), pr["branch"] if pr else a.base)
    try:
        copied = copy_ignored(repo, wt, config["worktree"].get("copy", []))
        run.mkdir(parents=True, exist_ok=True)
        graph = run_graph(run, {"worktree": str(wt), "config": config})
    except BaseException:  # created above, so nothing of the user's is in it
        git(repo, "worktree", "remove", "--force", str(wt))
        raise

    s = {
        "ticket": a.ticket, "url": a.url, "title": a.ticket, "repo": str(repo), "repo_name": repo.name,
        "worktree": str(wt), "branch": None, "base": a.base or config["repo"]["default_branch"], "base_sha": base_sha,
        # Snapshot: a run cannot loosen its own gates by editing the config.
        "config": config, "round": 0, "reopened": 0, "status": "running", "created": now(), "updated": now(),
        "stages": stages_for(config), "events": [],
        "locked": {}, "spec": None, "tree": None, "accepted": [], "pr": None, "classification": None, "reasons": [],
    }
    if pr:  # base_sha is its last commit: the line reviews what konstruct changes, not the rest
        s.update(adopted=True, url=a.url or a.pr, pr=a.pr, title=pr["title"], branch=pr["branch"], base=pr["base"], stages=stages_for(config, True))
    elif s["base"] != config["repo"]["default_branch"]:
        s["stacked"] = True  # on another pull request, which must be merged first
    event(s, "intake", "created", f"from {s['branch'] or s['base']} {base_sha[:9]}")
    write_json(run / "state.json", s)
    return {"mode": "new", "run": str(run), "graph": graph, "copied": copied, "setup": config["worktree"].get("setup"), "prs_not_checked": not_checked,
            **clean_merged(run),  # after saving this run: the worktrees that it needs stay
            "companions": companions(repo, config, a.ticket), "state": s}


def cmd_branch(a):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", a.name):
        raise Refused("branch name: only letters, digits, and . _ / -")
    title = re.search(r"^# +(.+)$", (Path(a.run) / "brief.md").read_text(), re.M)
    if not title:
        raise Refused("brief.md has no `# title`")
    with state_of(a.run) as s:
        if s["branch"]:
            raise Refused(f"already on {s['branch']}")
        if a.name == s["base"]:  # the push would go to somebody else's pull request
            raise Refused(f"`{a.name}` is the base of this run: use another name")
        for c in companions(s["repo"], s["config"], s["ticket"]):
            if c.get("same_branch") and (c["run"] or {}).get("branch") not in (None, a.name):
                raise Refused(f"{c['name']} already works on this ticket in branch {c['run']['branch']}, and both must have the same name")
        git(s["worktree"], "switch", "-c", a.name)
        s["branch"], s["title"] = a.name, title[1].strip()
        event(s, "intake", "branch", a.name)
    return {"branch": a.name}


# --- checks -----------------------------------------------------------------

def spec_of(run, s):
    """spec.json, validated against the brief and the worktree."""
    criteria = read_json(Path(run) / "spec.json").get("criteria") or []
    bad, ids = [], [c.get("id") for c in criteria]
    if len(set(ids)) != len(ids) or not all(ids):
        bad.append("criterion ids must be present and unique")
    brief = (Path(run) / "brief.md").read_text()
    if missing := sorted(set(re.findall(r"\bAC\d+\b", brief)) - set(ids)):
        bad.append(f"criteria of the brief not covered: {', '.join(missing)}")
    if not criteria:
        bad.append("no criteria")
    for c in criteria:
        if "qa" in s["stages"] and not isinstance(c.get("browser"), bool):
            bad.append(f"{c.get('id')}: needs `browser`, true if a person would see its result on a screen")
        if c.get("manual"):
            continue
        if not c.get("run") or not c.get("tests"):
            bad.append(f"{c.get('id')}: needs `run` and `tests`, or `manual` with the reason")
        if not c.get("red_match") and not c.get("guard"):
            bad.append(f"{c.get('id')}: needs `red_match` (expected failure text) or `guard` (why it already passes)")
        for t in c.get("tests", []):
            if not inside(s["worktree"], t).is_file():
                bad.append(f"{c.get('id')}: {t} does not exist")
    if bad:
        raise Refused("spec.json: " + "; ".join(bad))
    return criteria


def execute(command, wt, timeout, env=None):
    """Run a shell command in its own process group; (exit code, output). 124 = timeout. Without `env` it gets the variables of this session."""
    with tempfile.TemporaryFile() as out:
        with LAUNCH:
            if STOPPED.is_set():
                raise Refused("the check was stopped")
            p = subprocess.Popen(command, shell=True, cwd=wt, stdout=out, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True, env=env)
            LIVE.add(p.pid)
        try:
            code = p.wait(timeout=timeout or None)
        except subprocess.TimeoutExpired:
            code = 124
        finally:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            LIVE.discard(p.pid)
        out.seek(0)
        return code, out.read().decode(errors="replace")


# --- the app ----------------------------------------------------------------

def answer(url):
    """HTTP status of a local URL, or None. A redirect is an answer: following it could leave this machine."""
    u = urlsplit(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    try:
        c.request("GET", u.path or "/")
        return c.getresponse().status
    except (OSError, http.client.HTTPException):
        return None
    finally:
        c.close()


def taken(url):
    try:
        socket.create_connection((urlsplit(url).hostname, urlsplit(url).port), timeout=2).close()
        return True
    except OSError:
        return False


def alive(p):
    p.poll()  # a zombie would keep its group
    try:
        os.killpg(p.pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


@contextlib.contextmanager
def one_at_a_time(fixed):
    """Apps on fixed ports take turns, whatever their repo."""
    if not fixed:
        yield
        return
    home().mkdir(parents=True, exist_ok=True)
    with open(home() / ".serving.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@contextlib.contextmanager
def serving(services, repo, wt, ticket=None):
    """The app's services, started in order and answering; yields where. Stops only what it started."""
    held = [socket.create_server(("127.0.0.1", 0)) for _ in services]  # held together, so no two are the same
    ports = {x["name"]: str(h.getsockname()[1]) for x, h in zip(services, held)}
    for h in held:
        h.close()

    def fill(value):
        for name, port in ports.items():
            value = value.replace("{" + name + "}", port)
        return value

    up, started = [], []
    with one_at_a_time(any(fill(x["url"]) == x["url"] for x in services)), tempfile.TemporaryDirectory() as logs:
        try:
            for x in services:
                url, command, p, log = fill(x["url"]), fill(x["run"]), None, Path(logs) / str(len(up))
                there = sibling(repo, x["repo"], ticket) if x.get("repo") else {"path": str(wt), "own": True, "name": Path(repo).name}
                if not there["path"]:
                    raise Refused(f"`{x['name']}`: {there['repo']} does not exist")
                log.touch()
                if not taken(url):
                    with open(log, "w") as out:
                        p = subprocess.Popen(command, shell=True, cwd=there["path"], stdout=out, stderr=subprocess.STDOUT,
                                             stdin=subprocess.DEVNULL, start_new_session=True)
                    started.append(p)
                elif there["own"]:
                    raise Refused(f"`{x['name']}`: something else already uses {url}, and it is not {there['path']}. Stop it first")
                deadline = time.monotonic() + READY_SECONDS
                while (status := answer(url)) is None or status >= 500:
                    ended = p and p.poll() is not None
                    if not p or ended or time.monotonic() > deadline:
                        raise Down(f"`{x['name']}`: {url} answers {status or 'nothing'}"
                                   + (f"; `{command}` ended with {p.returncode}" if ended else "")
                                   + "\n" + log.read_text(errors="replace")[-3000:])
                    time.sleep(0.5)
                up.append({"name": x["name"], "url": url, "status": status, "already_running": p is None, "repo": there["name"], "at": at(there["path"])})
            yield up
        finally:
            for sig, seconds in ((signal.SIGTERM, 10), (signal.SIGKILL, 2)):  # first let them clean up
                for p in started:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(p.pid, sig)
                deadline = time.monotonic() + seconds
                while any(alive(p) for p in started) and time.monotonic() < deadline:
                    time.sleep(0.1)


# --- the browser ------------------------------------------------------------

def browser_install():
    place = shlex.quote(str(playwright_home()))
    return (f"npm install --prefix {place} @playwright/test@{PLAYWRIGHT} && "
            f"{place}/node_modules/.bin/playwright install --only-shell chromium")


def playwright_home():
    return home() / f"playwright-{PLAYWRIGHT}"


def playwright(out, timeout, *args, url=""):
    """The report of Playwright's CLI about checks.js."""
    cli, report = playwright_home() / "node_modules/.bin/playwright", out / "report.json"
    if not cli.is_file():
        raise Refused(f"the browser is not installed: `{browser_install()}`")
    report.unlink(missing_ok=True)
    code, text = execute(shlex.join([
        "env", "FORCE_COLOR=0", f"NODE_PATH={RUNNER.parent}:{playwright_home() / 'node_modules'}", f"QA_OUT={out}", f"QA_URL={url}",
        str(cli), "test", "--config", str(RUNNER), "--pass-with-no-tests", *args]), out, timeout)
    found = read_json(report) if report.is_file() else {"suites": [], "errors": []}
    if "Executable doesn't exist" in json.dumps(found):
        raise Refused(f"the browser is not installed: `{browser_install()}`")
    if found["errors"] or not report.is_file():
        raise Refused(f"the browser checks did not finish (exit {code})\n" + ("\n".join(e.get("message", "") for e in found["errors"]) or text)[-3000:])
    report.unlink()
    return list(tests_in(found["suites"]))


def tests_of(out, timeout):
    """The tests of checks.js as Playwright itself reads them, without running any: their criterion, their tags and where they are."""
    return [{"id": x["title"].split(":")[0], "tags": {*x["tags"]} & {"alone", "together"}, "at": f"checks.js:{x['line']}:{x['column']}"}
            for x in playwright(out, timeout, "--list")]


def browse(out, url, tests, timeout):
    """Run these tests; a result for each, with its video and screenshot in `out`."""
    for old in [*out.glob("*.webm"), *out.glob("*.png"), *out.glob("*.md")]:
        if old.stem.split("-")[0] in [t["id"] for t in tests]:
            old.unlink()
    results = {}

    def go(some, *args):
        found = playwright(out, timeout, *args, *(t["at"] for t in some), url=url) if some else []
        results.update((r["id"], r) for r in (result_of(x, out) for x in found if x["title"].split(":")[0] in [t["id"] for t in some]))

    together = [t for t in tests if t["tags"] == {"together"}]
    go(together)
    # What failed next to others gets a second chance by itself: they may have changed its data.
    again = [t for t in together if not results.get(t["id"], {}).get("ok")] if len(together) > 1 else []
    for t in again:
        results.pop(t["id"], None)
        (out / f"{t['id']}.md").unlink(missing_ok=True)
    go([t for t in tests if t not in together or t in again], "--workers", "1")
    shutil.rmtree(out / "raw", ignore_errors=True)
    nothing = {"criterion": "", "ok": False, "why": "its test did not run", "url": None, "seconds": 0, "video": None, "screenshot": None}
    done = [results.get(t["id"]) or {"id": t["id"], **nothing} for t in tests]
    return [{**r, "only_alone": r["ok"] and t in again} for t, r in zip(tests, done)]


def tests_in(suites):
    for x in suites:
        yield from x.get("specs", [])
        yield from tests_in(x.get("suites", []))


def result_of(spec, out):
    """What Playwright's report says of a test, with its evidence moved to `out` under the criterion's name."""
    name, _, criterion = spec["title"].partition(":")
    tries = spec["tests"][0]["results"]
    last = tries[-1] if tries else {"status": "skipped", "duration": 0, "attachments": [], "annotations": []}
    url = next((x["description"] for x in last["annotations"] if x["type"] == "url"), None)  # only the test of qa.js leaves it
    why = None
    if any(t["status"] != "passed" for t in tries) or not tries:
        bad = next((t for t in tries if t.get("error")), last)
        message = (bad.get("error") or {}).get("message") or f"its test ended as {last['status']}"
        message = re.sub(r"\x1b\[[\d;]*m", "", message)  # the workers color it whatever FORCE_COLOR says
        why = " ".join(message.split())[:800]  # one line with the call log, which names the locator
    elif not url:
        why = "the check proves nothing: import test and expect from 'qa'"
    evidence = {}
    for kind, ending in (("video", ".webm"), ("screenshot", ".png"), ("error-context", ".md")):
        if paths := [x["path"] for x in last["attachments"] if x["name"] == kind and x.get("path") and Path(x["path"]).is_file()]:
            evidence[kind] = Path(min(paths, key=len)).replace(out / (name + ending)).name  # other tabs are video-1, video-2…
    return {"id": name, "criterion": criterion.strip(), "ok": why is None, "why": why, "url": url, "seconds": round(last["duration"] / 1000),
            "video": evidence.get("video"), "screenshot": evidence.get("screenshot")}


def in_browser(run):
    return [c["id"] for c in read_json(Path(run) / "spec.json")["criteria"] if c.get("browser")]


def checks_of(out, ids, timeout):
    """(the tests of these criteria, {criterion: why a browser cannot prove it})."""
    manual = read_json(out / "manual.json") if (out / "manual.json").is_file() else {}
    if not isinstance(manual, dict):
        raise Refused("manual.json: an object with the reason of each criterion")
    tests = [t for t in tests_of(out, timeout) if t["id"] in ids] if (out / "checks.js").is_file() else []
    named = [t["id"] for t in tests]
    if missing := [i for i in ids if i not in named and not manual.get(i)]:
        raise Refused(f"no test in checks.js, titled as in `AC1: …`, nor reason in manual.json for {', '.join(missing)}")
    if twice := sorted({i for i in named if named.count(i) > 1}):
        raise Refused(f"checks.js: {', '.join(twice)} has more than one test")
    if untagged := [t["id"] for t in tests if len(t["tags"]) != 1]:
        raise Refused(f"checks.js: tag {', '.join(untagged)}, as in test('AC1: …', {{ tag: '@together' }}, …), with '@alone' if it changes something that another test reads (the user's account or settings, a list that another one counts), or with '@together' if not")
    if extra := [i for i in manual if i not in ids or i in named]:
        raise Refused(f"manual.json has criteria that are not of the browser, or that also have a test: {', '.join(extra)}")
    return sorted(tests, key=lambda t: ids.index(t["id"])), manual


def other_repos(s):
    """The code of the app's services that live in another repo."""
    paths = {x["repo"]: sibling(s["repo"], x["repo"], s["ticket"])["path"] for x in s["config"]["qa"]["services"] if x.get("repo")}
    return {repo: path and tree(path) for repo, path in paths.items()}


def results_kept(run, ids, only, code):
    """The last results of the criteria outside `only`: they hold while the code and the criteria are the same."""
    if extra := [i for i in only if i not in ids]:
        raise Refused(f"--only: no test for {', '.join(extra)}")
    last = read_json(run / "check-qa.json") if (run / "check-qa.json").is_file() else {}
    kept = [r for r in last.get("results", []) if r["id"] in ids and r["id"] not in only]
    if ({k: last.get(k) for k in code} != code
            or last["tree_changed"]  # proven before the app changed the code
            or {*only, *(r["id"] for r in kept)} != set(ids)):
        raise Refused("--only needs a check of all the criteria over this same code: run it without --only")
    return kept


@contextlib.contextmanager
def no_browser_running(run):
    with open(Path(run) / ".qa.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("the browser checks of this run are still running; wait for them")
        yield


def check_qa(a):
    """Not under the run's check lock: it takes minutes and the two reviews close their stages meanwhile."""
    run = Path(a.run).resolve()
    s = read_json(run / "state.json")
    if s["stages"].get("qa", {}).get("status") != "running":
        raise Refused("start the qa stage first")
    out, wt, timeout = run / "qa", s["worktree"], s["config"]["limits"]["command_timeout"]
    use_contracts(s)
    with no_browser_running(run):
        # Read once and before anything else: the results are of this code, whatever changes from here on.
        code = {"tree": tree(wt), "others": other_repos(s), "spec": sha(run / "spec.json"), "round": s["round"]}
        tests, manual = checks_of(out, in_browser(run), timeout)
        ids = [t["id"] for t in tests]
        kept = results_kept(run, ids, a.only, code) if a.only else []
        up, results, down = [], [], None
        if ids:
            try:
                with serving(s["config"]["qa"]["services"], s["repo"], wt, s["ticket"]) as up:
                    results = kept + browse(out, up[-1]["url"], [t for t in tests if not a.only or t["id"] in a.only], timeout)
                results.sort(key=lambda r: ids.index(r["id"]))
            except Down as e:
                down = str(e)
        after, others = tree(wt), other_repos(s)
        changed = [*(["this repo"] if after != code["tree"] else []), *(repo for repo in others if others[repo] != code["others"][repo])]
        ok = not down and all(r["ok"] for r in results) and not changed
        write_json(run / "check-qa.json", {
            "ok": ok, "at": now(), **code, "tree": after, "tree_changed": bool(changed),
            "down": down, "services": up, "results": results, "manual": [{"id": i, "why": w} for i, w in manual.items()]})
    passed = sum(r["ok"] for r in results)
    with state_of(run) as st:
        event(st, "qa", "check:qa", f"{passed}/{len(ids)} {'ok' if ok else 'FAILED'}")
    return {"ok": ok, "passed": passed, "total": len(ids), "down": down, "services": up, "manual": manual, "evidence": str(out),
            "failed": [r for r in results if not r["ok"]], "only_alone": [r["id"] for r in results if r.get("only_alone")], **({"tree_changed": f"code changed during the checks in {', '.join(changed)}: the app wrote files that git does not ignore, or somebody edited it. Run it again without --only"} if changed else {})}


def cmd_trial(a):
    """Prove that a new worktree works: prepare one as a run would, test it, serve the app, undo everything."""
    repo = main_checkout(a.repo)
    config = load_config(repo)
    prepare, services, test = config["worktree"], (config.get("qa") or {}).get("services") or [], config["commands"].get("test_one")
    if a.test and not test:
        raise Refused("--test needs commands.test_one")
    wt, base_sha = new_worktree(repo, config, "konstruct-trial")
    steps = []

    def step(name, command, env=None):
        began = time.monotonic()
        code, out = execute(command, wt, config["limits"]["command_timeout"], env)
        steps.append({"step": name, "ok": code == 0, "command": command, "exit": code, "seconds": round(time.monotonic() - began), "output": out[-3000:] if code else ""})
        return code == 0

    try:
        copied = copy_ignored(repo, wt, prepare.get("copy", []))
        ready = not prepare.get("setup") or step("setup", prepare["setup"])
        if ready and a.test:
            step("test_one", test.replace("{path}", shlex.quote(a.test)))
        if ready and services:
            try:
                with serving(services, repo, wt) as up:
                    steps.append({"step": "services", "ok": True, "up": up})
                    if config["qa"].get("enabled"):
                        with tempfile.TemporaryDirectory() as d:
                            d, timeout = Path(d).resolve(), config["limits"]["command_timeout"]
                            (d / "checks.js").write_text("import { test, expect } from 'qa'\n\ntest('HOME: opens', async ({ page }) => {\n  await page.goto('')\n  await expect(page.locator('body')).toBeVisible()\n})\n")
                            home_page = browse(d, up[-1]["url"], tests_of(d, timeout), timeout)[0]
                        steps.append({"step": "browser", "ok": home_page["ok"], "output": home_page["why"] or ""})
            except (Refused, OSError) as e:
                steps.append({"step": "browser" if steps[-1:] and steps[-1]["step"] == "services" else "services", "ok": False, "output": str(e)})
        # The approver commits everything in the worktree: this would end in every PR.
        changed = git(wt, "status", "--porcelain").splitlines()
    finally:
        try:
            if prepare.get("teardown"):
                step("teardown", prepare["teardown"], teardown_env())  # as the cleanup will run it
        finally:
            git(repo, "worktree", "remove", "--force", str(wt))
    return {"ok": all(x["ok"] for x in steps) and not changed, "base": base_sha, "copied": copied, "steps": steps, "changed_files": changed}


def failed_for_real(code):
    return code not in (0, 124, 126, 127)  # timeout or command not found prove nothing


def plain(out):
    return re.sub(r"\x1b\[[\d;]*m", "", out)  # without the colours


def tests_ran(out):
    if "unittest.loader._FailedTest" in out:  # it counts a module that could not be imported as one more test
        return False
    return bool(TESTS_RAN.search(plain(out)))


def ran_none(out):
    """The runner says it ran no test. Silence proves nothing: a `grep` or `go test -v` prints no summary."""
    text = plain(out)
    return bool(NONE_RAN.search(text)) and not SOME_RAN.search(text)


def is_empty(result):
    """Whether a saved result ran no test. It keeps only the end of the output, where the summary may not be; an older version saved nothing else."""
    return result.get("none_ran", ran_none(result.get("output", "")))


def run_tests(command, wt, timeout, has_summary=True):
    """`execute`, and once more if it failed before any test: asdf, for one, removes `ruby` for a moment when another run installs gems."""
    code, out = execute(command, wt, timeout)
    if code in (126, 127) or has_summary and code > 0 and code != 124 and not tests_ran(out):
        time.sleep(2)
        code, out = execute(command, wt, timeout)
    return code, out


def side_by_side(jobs, parallel):
    """The result of every job, in order."""
    if parallel == 1:
        return [job() for job in jobs]
    with concurrent.futures.ThreadPoolExecutor(parallel) as pool:
        try:
            futures = [pool.submit(job) for job in jobs]
            for done in concurrent.futures.as_completed(futures):
                done.result()
        except BaseException:  # also a signal: without this, the check would wait for the commands under way
            with LAUNCH:
                STOPPED.set()
            pool.shutdown(wait=False, cancel_futures=True)
            for pid in list(LIVE):
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(pid, signal.SIGKILL)
            raise
    return [done.result() for done in futures]


@contextlib.contextmanager
def no_check_running(run):
    """Hold the run's check lock, after undoing what a killed check of an older version left broken."""
    run = Path(run)
    if not run.is_dir():
        raise Refused(f"no run at {run}")
    with open(run / ".check.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("a check or a cleanup of this run is still running; wait for it")
        pending = run / "mutating.json"  # only older versions, which broke the code on purpose, leave it
        if pending.exists():
            m = read_json(pending)
            path = Path(m["path"])
            if path.is_file() and sha(path) == m["mutated"]:  # anything else is someone's work
                path.write_bytes(base64.b64decode(m["original"]))
            pending.unlink()
        yield lock


def already_passed(run, kind, criteria, code):
    """Results of the last check `kind` that running the same command again would only repeat, by criterion.

    Only while everything in `code` is identical: that a file is in the `tests` of another criterion does not prove
    that this one does not use it. So each criterion runs at least once over the code that ships.
    """
    # shortcut: what no commit holds and no criterion names (an ignored file, one outside the worktree, a database) can change unnoticed, compare it too if a stale result ever passes for that.
    path = run / f"check-{kind}.json"
    last = read_json(path) if path.exists() else {}
    if {k: last.get(k) for k in code} != code or last["tree_changed"]:
        return {}
    runs = {c["id"]: c["run"] for c in criteria if not c.get("manual")}
    return {r["id"]: {**r, "ok": True, "reused": True} for r in last["results"]
            if r["exit"] == 0 and runs.get(r["id"]) == r["run"] and not r.get("inherited") and not is_empty(r)}


def passed_in_green(run, criteria, code):
    """Results of the last green for criteria whose command, own tests and contracts are the same, whatever else
    changed: `red` takes them for a `guard`. Weaker than `already_passed`, so they are marked and `green` never takes them.
    """
    path = run / "check-green.json"
    last = read_json(path) if path.exists() else {}
    if last.get("tree_changed") is not False or last.get("contracts") != code["contracts"]:
        return {}
    hashes = last.get("tests") or {}
    same = {c["id"]: c["run"] for c in criteria
            if not c.get("manual") and all(hashes.get(t) == code["tests"][t] for t in c["tests"])}
    return {r["id"]: {**r, "inherited": True} for r in last.get("results", [])
            if r.get("ok") and r.get("exit") == 0 and r.get("id") in same and same[r["id"]] == r.get("run")
            and not is_empty(r)}


def run_once(commands, wt, timeout, parallel):
    """(exit, output, seconds) by command, of `commands`: {command: has_summary}. The same text runs once."""
    def one(command, has_summary):
        began = time.monotonic()
        code, out = run_tests(command, wt, timeout, has_summary)
        return code, out, round(time.monotonic() - began)
    return dict(zip(commands, side_by_side([lambda x=x: one(*x) for x in commands.items()], parallel)))


def check_red(criteria, wt, timeout, parallel, passed):
    criteria = [c for c in criteria if not c.get("manual")]
    kept = {c["id"]: passed[c["id"]] for c in criteria if c.get("guard") and c["id"] in passed}
    done = run_once({c["run"]: False for c in criteria if c["id"] not in kept}, wt, timeout, parallel)

    def one(c):
        if c["id"] in kept:
            return kept[c["id"]]
        code, out, seconds = done[c["run"]]
        if c.get("guard"):
            none = code == 0 and ran_none(out)
            ok, why = code == 0 and not none, NO_TESTS if none else "guard must already pass"
        else:
            ok, why = failed_for_real(code) and c["red_match"] in out, "must fail showing `red_match`"
        return {"id": c["id"], "run": c["run"], "exit": code, "ok": ok, "none_ran": ran_none(out), "seconds": seconds,
                "why": None if ok else why, "output": out[-3000:]}
    return [one(c) for c in criteria]


def check_green(criteria, wt, timeout, commands, parallel, passed):
    criteria = [c for c in criteria if not c.get("manual")]
    gate = commands.get("gate", [])
    again = {commands[name] for name in gate}
    passed = {i: r for i, r in passed.items() if r["run"] not in again}  # it runs anyway, and what it says now counts
    wanted = {c["run"]: True for c in criteria if c["id"] not in passed}
    for name in gate:
        wanted.setdefault(commands[name], False)
    done = run_once(wanted, wt, timeout, parallel)

    def one(name, command, is_test):
        if is_test and name in passed:
            return passed[name]
        code, out, seconds = done[command]
        none = is_test and code == 0 and ran_none(out)
        return {"id": name, "run": command, "exit": code, "ok": code == 0 and not none, "none_ran": ran_none(out), "seconds": seconds,
                "why": NO_TESTS if none else None, "output": out[-3000:]}
    return [one(c["id"], c["run"], True) for c in criteria] + [one(n, commands[n], False) for n in gate]


def cmd_check(a):
    if a.only and a.kind != "qa":
        raise Refused("--only is for the check of qa")
    if a.kind == "qa":
        return check_qa(a)
    with no_check_running(a.run):
        return run_check(a)


def run_check(a):
    run = Path(a.run)
    s = read_json(run / "state.json")
    wt, config = s["worktree"], s["config"]
    timeout = config["limits"]["command_timeout"]
    parallel = config["limits"].get("parallel", 1)
    criteria = spec_of(run, s)
    if a.kind == "red":  # only here, where the spec writer can still fix it: a run with its spec locked must be able to end
        runs = [c["run"] for c in criteria if not c.get("manual")]
        if shared := [c["id"] for c in criteria if not c.get("manual") and not c.get("guard") and runs.count(c["run"]) > 1]:
            raise Refused(f"spec.json: {', '.join(shared)}: one that must fail needs a `run` of its own, or the failure of another test could pass for its own")
    # Read before anything runs: if the check itself changes a test, its results are not of the new one.
    code = {"tree": tree(wt), "contracts": use_contracts(s),
            "tests": {t: sha(inside(wt, t)) for c in criteria if not c.get("manual") for t in c["tests"]}}
    if a.kind == "red":
        reusable = passed_in_green(run, criteria, code) | already_passed(run, "green", criteria, code)
        results = check_red(criteria, wt, timeout, parallel, reusable)
    else:
        reusable = already_passed(run, "red", criteria, code) | already_passed(run, "green", criteria, code)
        results = check_green(criteria, wt, timeout, config["commands"], parallel, reusable)
    after = tree(wt)
    changed = after != code["tree"]
    ok = all(r["ok"] for r in results) and not changed
    write_json(run / f"check-{a.kind}.json",
               {"ok": ok, "at": now(), "round": s["round"], **code, "tree": after, "spec": sha(run / "spec.json"),
                "tree_changed": changed, "results": results})
    passed = sum(r["ok"] for r in results)
    with state_of(run) as st:
        stage = {"red": "spec", "green": "build"}[a.kind]
        event(st, stage, f"check:{a.kind}", f"{passed}/{len(results)} {'ok' if ok else 'FAILED'}")
    return {
        "ok": ok, "passed": passed, "total": len(results), "details": str(run / f"check-{a.kind}.json"),
        "reused": sum("reused" in r or "inherited" in r for r in results),
        "failed": [{**r, "output": r["output"][-1200:]} for r in results if not r["ok"]],
        **({"tree_changed": "the commands left files behind; ignore or remove them"} if changed else {}),
    }


# --- stages -----------------------------------------------------------------

def need_check(run, s, kind):
    c = read_json(Path(run) / f"check-{kind}.json")
    if not c["ok"] and not c.get("down"):  # an app that does not come up is not a failure of the change: a person will look
        raise Refused(f"check {kind} did not pass")
    if c["tree"] != tree(s["worktree"]) or c["spec"] != sha(Path(run) / "spec.json"):
        raise Refused(f"check {kind} is stale: files changed after it ran")
    return c


def need_locked(run, s):
    changed = [t for t, h in s["locked"].items()
               if not inside(s["worktree"], t).is_file() or sha(inside(s["worktree"], t)) != h]
    if sha(Path(run) / "spec.json") != s["spec"]:
        changed.append("spec.json")
    if changed:
        raise Refused(f"the spec was modified after the spec stage: {', '.join(changed)}")


def only_approved_rules(s, tree_now, path):
    """Whether this file of the contract is exactly the one of the base plus the rules of the retro: the user was shown them with the fixes, and a round that asked nobody says so by itself."""
    rules = [x["rule"] for x in s.get("lessons", []) if x["approved"] and x["rule"] and f".konstruct/{x['rule']['file']}" == path]
    before, after = (blob_at(s["worktree"], at, path) for at in (s["base_sha"], tree_now))
    if not rules or not before or not after:
        return False
    mode, text = before
    try:
        for rule in rules:
            text = with_rule(text, rule, path)
    except Refused:  # somebody else changed the lines it needs
        return False
    return (mode, text) == after


def risk(run, s):
    """Reasons that force human review. The approver may add reasons, never drop these."""
    rules, reasons = s["config"]["human_review"], []
    current = tree(s["worktree"])
    diff = git(s["worktree"], "diff", "--no-renames", "--numstat", "-z", s["base_sha"], current)
    lines = 0
    for row in filter(None, diff.split("\0")):
        added, removed, path = row.split("\t", 2)
        if added == "-":
            reasons.append(f"binary file: {path}")
        else:
            lines += int(added) + int(removed)
        if (hit := matching(path, rules["paths"])) and not only_approved_rules(s, current, path):
            reasons.append(f"sensitive path: {path} ({hit})")
    if lines > rules["max_lines"]:
        reasons.append(f"{lines} changed lines, over the limit of {rules['max_lines']}")
    if manual := [c["id"] for c in spec_of(run, s) if c.get("manual")]:
        reasons.append(f"criteria without an automated test: {', '.join(manual)}")
    qa = s.get("qa") or {}
    if qa.get("down"):
        reasons.append(f"QA could not open the app: {qa['down']}")
    if qa.get("manual"):
        reasons.append(f"criteria that the browser could not prove: {', '.join(qa['manual'])}")
    if s.get("adopted"):
        reasons.append("konstruct did not write or review the rest of this pull request")
    if unasked := s.get("unasked_fixes"):
        reasons.append(f"fixes of Copilot's comments that went out without asking: {len(unasked)}")
    reasons += [f"finding accepted by the user: {x}" for x in s["accepted"]]
    return reasons


def code_of(s, tree_now, path):
    """The whole file with the change marked, as a patch."""
    # Bytes: a file may not be UTF-8, and git() would strip the last lines.
    read = lambda *args: subprocess.run(["git", "--literal-pathspecs", "-C", s["worktree"], *args], capture_output=True, check=True).stdout.decode(errors="replace")
    patch = read("diff", "--no-ext-diff", "--no-color", "--no-renames", "-U9999999", s["base_sha"], tree_now, "--", path)
    if (start := patch.find("\n@@ ")) >= 0:
        return patch[start + 1:]
    return "@@ -1 +1 @@\n" + "".join(f" {line}\n" for line in read("show", f"{tree_now}:{path}").split("\n"))


def need_guide(run, s):
    """guide.json: what the person has to decide, try or read, each step with its place in the code."""
    steps, bad = read_json(run / "guide.json"), []
    if not isinstance(steps, list) or not 1 <= len(steps) <= 7 or not all(isinstance(x, dict) for x in steps):
        raise Refused("guide.json must be a list of 1 to 7 steps")
    for n, x in enumerate(steps, 1):
        need = {"decide": ["options"], "try": ["steps"], "read": ["where"]}.get(x.get("kind"))
        if need is None:
            bad.append(f"step {n}: kind must be decide, try or read")
            continue
        bad += [f"step {n}: needs `{k}`" for k in ("title", "why", *need) if not x.get(k)]
        bad += [f"step {n}: `{w}` is not a line of the change" for w in x.get("where") or [] if ":" not in str(w) or not is_evidence(s["worktree"], str(w))]
        if options := x.get("options"):
            if not all(isinstance(o, dict) and o.get("label") and isinstance(o.get("fix"), bool) for o in options) or len(options) < 2:
                bad.append(f"step {n}: at least two options, each with `label` and `fix` true or false")
            elif sum(bool(o.get("recommended")) for o in options) != 1:
                bad.append(f"step {n}: exactly one option is `recommended`")
    if bad:
        raise Refused("guide.json: " + "; ".join(bad))
    s["guide"] = [{"kind": x["kind"], "title": x["title"]} for x in steps]
    s["guide_tree"] = tree(s["worktree"])  # the code its lines point to: people may have pushed after the review
    # Kept with the run: its worktree goes once the pull request is merged.
    files = {w.rsplit(":", 1)[0] for x in steps for w in x.get("where") or []}
    write_json(run / "guide-code.json", {f: code_of(s, s["guide_tree"], f) for f in sorted(files)})


def finish(a, run, s, stage):
    """Gates to leave a stage. Raises Refused; returns the stage's final status."""
    st, wt = s["stages"][stage], s["worktree"]
    need_solved(s)
    artifact = run / STAGES[stage][1]
    if not artifact.is_file() or artifact.stat().st_mtime < st["epoch"] - 1:
        raise Refused(f"{artifact.name} was not written in this stage")
    if stage not in ("intake", "spec"):
        need_locked(run, s)
    if stage == "intake":
        if not s["branch"]:
            raise Refused("create the branch first")
        if s.get("adopted"):
            if re.search(r"\bAC\d+\b", artifact.read_text()):
                raise Refused("the brief of an adopted PR has no AC yet: they are for what its comments make us fix")
        elif not re.search(r"\bAC\d+\b", artifact.read_text()):
            raise Refused("brief.md has no acceptance criteria (AC1, AC2, …)")
    elif stage == "spec":
        need_check(run, s, "red")
        s["spec"] = sha(run / "spec.json")
        s["locked"] = {t: sha(inside(wt, t)) for c in spec_of(run, s) for t in c.get("tests", [])}
    elif stage == "build":
        need_check(run, s, "green")
        s["tree"] = tree(wt)
        s["needs"] = needs_of(s)
    elif stage in ("security", "review", "qa"):
        if tree(wt) != s["tree"]:
            raise Refused("files changed after the build stage; this stage is read-only")
        if not a.verdict:
            raise Refused("--verdict approved|changes is required")
        if a.verdict == "changes":
            return "changes"
        if stage == "qa":
            c = read_json(run / "check-qa.json") if a.accepted else need_check(run, s, "qa")
            s["qa"] = {"down": (c["down"] or "").split("\n")[0], "manual": [m["id"] for m in c["manual"]]}
        if a.accepted:
            s["accepted"] += a.accepted.splitlines()
    elif stage == "approve":
        if not a.classification:
            raise Refused("--classification safe|human is required")
        if git(wt, "rev-parse", "HEAD^{tree}") != s["tree"] or tree(wt) != s["tree"]:
            raise Refused("the commit is not exactly what was reviewed")
        found = s.get("conflicts") or {}
        if found.get("sha") and git(wt, "rev-list", "-1", found["sha"], "^HEAD"):  # the same tree does not tell: what was solved may be what the branch had
            raise Refused(f"the merge of `{found['base']}` is not committed yet, so the pull request keeps its conflicts: `git commit` ends it, with its two parents; then push it and finish again")
        if s["config"]["allow"]["pr"] and not (a.pr or "").startswith("https://"):
            raise Refused("--pr <url> is required")
        if s.get("adopted") and a.pr != s["pr"]:
            raise Refused(f"this run works on {s['pr']}: push to its branch, never open another")
        if s.get("stacked"):
            first = re.match(r"Depends on (\S+)[ \t]*(?:\n|\Z)", artifact.read_text())
            url = first and github.canonical(first[1])
            if not first or first[1] not in (url, f"`{s['base']}`"):
                raise Refused(f"pr.md, and the body of the PR, must start with the line `Depends on <PR URL>`, and nothing else in it: this run starts from `{s['base']}`")
            if url and url != s.get("depends_on"):  # the one of an earlier round is already checked
                need_pr_of_base(s, url)
            s["depends_on"] = url  # it is merged before this one
        forced = risk(run, s)
        if a.classification == "safe" and forced:
            raise Refused("human review is mandatory: " + "; ".join(forced))
        s["guide"] = []
        if a.classification == "human" and not s.get("adopted"):  # its review belongs to who opened it
            need_guide(run, s)
        s["delivered"] = git(wt, "rev-parse", "HEAD")  # a squash may leave it in no branch
        s.update(pr=a.pr, classification=a.classification, reasons=forced + (a.reason or "").splitlines())
    return "done"


def cmd_stage(a):
    run = Path(a.run)
    with no_check_running(run), state_of(run) as s:
        if a.stage not in s["stages"]:
            raise Refused(f"this run has no {a.stage} stage")
        st = s["stages"][a.stage]
        if a.action == "start":
            if waiting := [p for p in STAGES[a.stage][0] if p in s["stages"] and s["stages"][p]["status"] != "done"]:
                raise Refused(f"{a.stage} needs {', '.join(waiting)} done first")
            if a.stage == "approve" and s.get("ask") and s.get("permit") != s["tree"]:
                raise Refused("the user has not seen this code: show them the verdicts, the diff and the lessons, then `decide`; alone, it only lets out Copilot's comments where the repo allows it")
            if st["status"] == "done" or (st["status"] == "changes" and not a.user_decision):
                raise Refused(f"{a.stage} already finished; use repair, or --user-decision to review it again as is")
            if a.stage == "approve" and tree(s["worktree"]) != s["tree"]:  # `finish` would notice after the push
                raise Refused("files changed after the reviews: this is not the code they approved")
            if a.stage == "approve":
                need_solved(s)
            if a.user_decision:
                s["unasked"] = False  # they spoke: the round is theirs to the end
                event(s, a.stage, "decision", a.user_decision)
            s["stages"][a.stage] = {"status": "running", "started": now(), "epoch": time.time()}
            if a.stage == "qa":
                s["qa"] = None
                if not in_browser(run):
                    event(s, "qa", "running")
                    a.note = "No criterion shows on a screen"
                    s["stages"]["qa"].update(status="done", ended=now(), note=a.note)
        else:
            if st["status"] != "running":
                raise Refused(f"{a.stage} is not running")
            if a.action == "blocked":
                if not a.note:
                    raise Refused("--note with the exact blocker is required")
                st["status"] = "blocked"
            else:
                if not a.note or "\n" in a.note or len(a.note) > 200:  # the run keeps it as what the stage got
                    raise Refused("--note @<file> is required: the `result` its agent returned, one sentence of 200 characters at most")
                st["status"] = finish(a, run, s, a.stage)
                if a.stage == "build":
                    run_graph(run, s)  # the reviewers must see the new code in it
            st.update(ended=now(), note=a.note)
        event(s, a.stage, s["stages"][a.stage]["status"], a.note or "")
        result = {"stage": a.stage, "status": s["stages"][a.stage]["status"], "round": s["round"], "repairs_left": repairs_left(s)}
        if a.action == "start" and a.stage in ("security", "review"):  # on a delivered PR they look at the round, not at all of it again
            result["base"] = (s.get("reopened_at") or git(s["worktree"], "rev-parse", "HEAD")) if s["reopened"] else s["base_sha"]  # without it, an older version reopened the run
    return result


# --- comments on a delivered PR ----------------------------------------------

def from_file(file, pieces):
    """Comments the user brings in a file. The agent splits it; every piece must be its literal text."""
    flat = lambda x: " ".join(x.split())
    rest, out, given = flat(Path(file).read_text()), [], read_json(pieces)
    if not isinstance(given, list) or not given or not all(isinstance(x, dict) and isinstance(x.get("text"), str) and x["text"].strip() for x in given):
        raise Refused("the pieces must be a list of objects with `text`, and `path` and `line` when the comment names them")
    for x in sorted(given, key=lambda x: -len(x["text"])):  # a short one may also be part of a long one
        words, path, line = flat(x["text"]), x.get("path"), x.get("line")
        if not isinstance(path, (str, type(None))) or not isinstance(line, (int, type(None))):
            raise Refused("in the pieces, `path` is text and `line` a number")
        if words not in rest:
            raise Refused(f"not the literal text of {file}, or used twice: {words[:120]}")
        rest = rest.replace(words, "\n", 1)  # a mark no piece can contain: two leftovers never join into a new match
        i = "md-" + hashlib.sha256(f"{path}:{line}:{words}".encode()).hexdigest()[:10]
        out.append({"id": i, "path": path, "line": line, "text": x["text"],
                    "messages": [{"id": i, "body": x["text"], "author": Path(file).name, "kind": "file", "team": True, "url": None}]})
    if len({x["id"] for x in out}) != len(out):
        raise Refused("the same comment is twice in the file, for the same place: pass it once")
    return out, [x.strip() for x in rest.split("\n") if re.search(r"[^\W\d]", x)]


def from_checks(pr):
    """The checks that failed in the last commit, for the judge. Each run of one is a message: failing again brings it back."""
    runs = {}
    for c in (pr.get("checks") or {}).get("failed", []):
        runs.setdefault(c["name"], []).append(c)
    return [{"id": "ci-" + hashlib.sha256(name.encode()).hexdigest()[:10],
             "messages": [{"id": c["run"], "body": f"The check `{name}` failed: {c['url'] or 'it has no link'}", "author": name, "kind": "ci", "team": True, "url": c["url"]}
                          for c in found]} for name, found in runs.items()]


def cmd_comments(a):
    """Collect what is pending in the PR, its failed checks included, and in the user's file, for the judge. Without names: who says it proves nothing."""
    run = Path(a.run)
    if bool(a.file) != bool(a.pieces):
        raise Refused("--file and --pieces go together")
    config = load_config(read_json(run / "state.json")["repo"])
    s = read_json(run / "state.json")
    if s["stages"]["approve"]["status"] != "done" or not (s["pr"] or a.file):
        raise Refused("the run has no delivered PR")
    if s["stages"]["intake"]["status"] != "done":
        raise Refused("the judge needs the brief of this pull request: finish intake first")
    brought, unused = from_file(a.file, a.pieces) if a.file else ([], [])
    # A delivery that is only a local commit has no PR to read, but the user can still bring comments.
    pr = github.pull(s["pr"]) if s["pr"] else {"error": None, "state": "OPEN", "head": git(s["worktree"], "rev-parse", "HEAD"), "threads": [], "talk": []}
    if pr["error"]:
        raise Refused(f"cannot read {s['pr']} ({pr['error']}): {pr['detail']}")
    if pr["state"] != "OPEN":
        return {"state": pr["state"], "pending": []}
    if not Path(s["worktree"]).is_dir():
        raise Refused(f"worktree {s['worktree']} is gone")
    if git(s["worktree"], "rev-parse", "HEAD") != pr["head"]:
        raise Refused(f"the worktree is not at the PR's last commit, {pr['head']}: bring it up to date first")
    found = [{**t, "messages": t["comments"]} for t in pr["threads"] if not t["resolved"]]
    found += [{"id": c["id"], "messages": [c]} for c in pr["talk"] if c["body"].strip()]
    found += from_checks(pr) + brought
    with state_of(run) as s:
        known = {i: c for i, c in s.get("comments", {}).items() if c["approved"] is not None}
        items, outsiders, answered, declined, unresolved = [], [], 0, [], []
        for p, answer in config["allow"].items():  # a permission that did not exist when the run started
            s["config"]["allow"].setdefault(p, answer)
        # Whether to ask is what the repo says now, also for a pull request that was already open.
        s["config"]["rules"] = {**(s["config"].get("rules") or {}), "copilot_fixes": (config.get("rules") or {}).get("copilot_fixes", "ask")}
        s["reply_language"] = a.reply_language or config["language"].get("replies") or config["language"]["pr"]
        for f in found:
            said = [m for m in f["messages"] if not m["body"].rstrip().endswith(MARK)]
            before, first = known.get(f["id"]), f["messages"][0]
            if not said or (before and {m["id"] for m in said} <= set(before["seen"])):
                answered += 1
                if before and "resolved" in f:
                    before["thread"] = True
                    unresolved.append({"id": f["id"], **before})
                if before and before["fix"] and not before["approved"]:
                    declined.append({"id": f["id"], **before})
                continue
            about = {"author": first["author"], "kind": first["kind"], "url": first["url"], "path": f.get("path"), "line": f.get("line"), "thread": "resolved" in f}  # the general conversation has no threads
            if f.get("text"):  # GitHub does not have it: this is the only copy
                about["text"] = f["text"]
            if not any(m["team"] for m in said):
                outsiders.append(about)
                continue
            people = list(dict.fromkeys(m["author"] for m in f["messages"]))
            items.append({
                "id": f["id"], "path": f.get("path"), "line": f.get("line"), "outdated": f.get("outdated", False), "hunk": f.get("hunk"),
                "messages": [{"speaker": people.index(m["author"]) + 1, "outsider": not m["team"], "text": m["body"]} for m in f["messages"]],
                "previous": before and {k: before[k] for k in ("verdict", "reason", "decision")},
            })
            # One word of somebody else in a thread of Copilot's and it is a person's again, also one signed as ours: anybody can write that mark, and the judge reads it.
            known[f["id"]] = {**about, "copilot": all(m["kind"] == "copilot" for m in f["messages"]), "seen": [m["id"] for m in said], "verdict": None, "approved": None}
        s["comments"], s["comments_head"] = known, pr["head"]
        s["conflicts"] = {"base": pr["base"]} if pr.get("conflicts") else None
        if s.get("adopted"):
            s["base_sha"] = pr["head"]  # others may have pushed: each round reviews only its own changes
        event(s, "approve", "comments", f"{len(items)} pending")
        write_json(run / "comments.json", items)
        graph = run_graph(run, s)
    return {"state": "OPEN", "checks": (pr.get("checks") or {}).get("state"), "checks_running": (pr.get("checks") or {}).get("running", False),
            "conflicts": s["conflicts"], "conflicts_known": pr.get("conflicts", False) is not None, "pending": [{"id": i["id"], **known[i["id"]]} for i in items], "answered": answered, "unresolved": unresolved, "reply_language": s["reply_language"],
            "declined": declined, "outsiders": outsiders, "not_taken": unused, "file": str(run / "comments.json"), "graph": graph}


def is_evidence(wt, ref):
    """`path:line` that exists in the worktree, or a commit."""
    if m := re.fullmatch(r"(.+?):(\d+)(?:-\d+)?", ref):
        path = inside(wt, m[1])
        return path.is_file() and 1 <= int(m[2]) <= len(path.read_bytes().splitlines())
    return bool(re.fullmatch(r"[0-9a-f]{7,40}", ref)) and not subprocess.run(
        ["git", "-C", str(wt), "cat-file", "-e", f"{ref}^{{commit}}"], capture_output=True).returncode


def cmd_verdicts(a):
    """Gate for the judge: one verdict per pending comment, each with evidence that exists."""
    run = Path(a.run)
    with state_of(run) as s:
        wt, pending = s["worktree"], {i: c for i, c in s.get("comments", {}).items() if c["approved"] is None}
        if not pending:
            raise Refused("no comment is waiting for a verdict; run `comments` first")
        if git(wt, "rev-parse", "HEAD") != s["comments_head"] or tree(wt) != git(wt, "rev-parse", "HEAD^{tree}"):
            raise Refused("the worktree changed since the comments were read; judging is read-only")
        found = read_json(run / "verdicts.json")
        if not isinstance(found, list) or not all(isinstance(v, dict) for v in found):
            raise Refused("verdicts.json must be a list of objects")
        ids, bad = [v.get("id") for v in found], []
        if sorted(map(str, ids)) != sorted(pending):
            bad.append(f"needs exactly one verdict for each of: {', '.join(pending)}")
        for v in found:
            if v.get("verdict") not in VERDICTS:
                bad.append(f"{v.get('id')}: verdict must be one of {', '.join(VERDICTS)}")
                continue
            if missing := [k for k in ("reason", *VERDICTS[v["verdict"]]) if not v.get(k)]:
                bad.append(f"{v['id']}: `{v['verdict']}` needs {', '.join(missing)}")
            if v["verdict"] == "later" and pending.get(v["id"], {}).get("kind") == "ci":
                bad.append(f"{v['id']}: a failed check never waits for later: it is fixed, or it is not of this pull request")
            bad += [f"{v['id']}: evidence `{e}` is not a line of the worktree or a commit" for e in v.get("evidence") or [] if not is_evidence(wt, str(e))]
            bad += [f"{v['id']}: conflicts_with `{o}` is not a pending comment" for o in v.get("conflicts_with") or [] if o not in pending]
        fixed = {v.get("id") for v in found if v.get("verdict") in FIXES}
        bad += [f"{v['id']} and {o} ask for the opposite: only one can be fixed" for v in found if v.get("id") in fixed for o in v.get("conflicts_with") or [] if o in fixed]
        if bad:
            raise Refused("verdicts.json: " + "; ".join(bad))
        for v in found:
            pending[v["id"]].update({k: v.get(k) for k in ("verdict", "reason", "evidence", "fix", "reply", "conflicts_with")})
        s["lessons"] = [x for x in s.get("lessons", []) if x["round"] <= s["round"]]  # the retro of a round that never started looked at other verdicts
        event(s, "approve", "verdicts", ", ".join(f"{sum(v['verdict'] == k for v in found)} {k}" for k in VERDICTS if any(v["verdict"] == k for v in found)))
        return {"verdicts": [{"id": i, **c} for i, c in pending.items()], "unasked": not must_ask(s, pending)}


def must_ask(s, waiting):
    """Why the user decides on these comments, or None when the repo lets them out without asking: every one is Copilot's."""
    # shortcut: it judges what `comments` read, so a person who writes after that is not seen before the push; read the PR again here if that ever lets a fix out
    if (s["config"].get("rules") or {}).get("copilot_fixes") != "allowed":
        return "this repo asks before every push (`rules.copilot_fixes`)"
    if s.get("conflicts"):
        return f"the pull request has conflicts with `{s['conflicts']['base']}`, and how they are solved is no comment of Copilot's"
    if people := [i for i, c in waiting.items() if not c.get("copilot")]:  # also the comments read before this was known
        return f"not only Copilot wrote in {', '.join(people)}"
    if theirs := [i for i, c in waiting.items() if c.get("decision")]:  # they asked for it: they see what came out
        return f"they already decided on {', '.join(theirs)}"
    return None


def cmd_lessons(a):
    """Gate for the retro, before the fix: why the line let each comment through, where else the same goes wrong, and what would stop the next one."""
    run = Path(a.run)
    with state_of(run) as s:
        delivered, current = s["stages"]["approve"]["status"] == "done", lessons_now(s)
        earlier = [x for x in s.get("lessons", []) if x not in current]
        kept = [x for x in current if x["approved"] is not None]  # already decided: its rule is written
        under_way = [] if delivered else [i for i in this_round(s) if s["comments"][i]["approved"] is not False]
        waiting = [i for i in [*under_way, *to_fix(s)] if i not in taught(kept)]
        if not waiting:
            raise Refused("no comment is waiting for the retro")
        found, bad = read_json(run / "retro.json"), []
        if not isinstance(found, list) or not all(isinstance(x, dict) and isinstance(x.get("comments"), list) for x in found):
            raise Refused("retro.json must be a list of objects with `comments`")
        if sorted(str(i) for x in found for i in x["comments"]) != sorted(waiting):
            bad.append(f"each of these must be in exactly one lesson: {', '.join(waiting)}")
        stages, texts = [n for n in s["stages"] if n != "approve"] + ["none"] + ["outside"] * bool(s.get("adopted")), {}
        rounds, rules = {x["round"] for x in earlier}, {x["rule"]["text"] for x in earlier if x["approved"] and x["rule"]}
        as_it_is = {**s, "tree": tree(s["worktree"])}  # before the fix, `tree` is the one of the last delivery: others may have pushed since
        for n, x in enumerate(found, 1):
            if x.get("stage") not in stages:
                bad.append(f"lesson {n}: `stage` must be one of {', '.join(stages)}")
            if not x.get("cause"):
                bad.append(f"lesson {n}: needs `cause`")
            if not isinstance(x.get("also") or [], list):
                bad.append(f"lesson {n}: `also` must be a list of `path:line`")
            else:
                bad += [f"lesson {n}: `{e}`, in `also`, is not a line of the worktree" for e in x.get("also") or [] if ":" not in str(e) or not is_evidence(s["worktree"], str(e))]
            if sum(bool(x.get(k)) for k in ("rule", "check", "design")) > 1:
                bad.append(f"lesson {n}: only one of `rule`, `check` and `design`")
            if x.get("repeats") is not None and x["repeats"] not in rounds:
                bad.append(f"lesson {n}: `repeats` must be the round of an earlier lesson of this pull request: {', '.join(map(str, sorted(rounds))) or 'there is none'}")
            rewritten = isinstance(x.get("rule"), dict) and x["rule"].get("replaces") in rules
            if (x.get("repeats") is not None or rewritten) and not (x.get("check") or x.get("design")):
                bad.append(f"lesson {n}: its cause came back in this same pull request, so another text will not stop it: propose a `check` or a `design`")
            elif x.get("rule"):
                try:
                    add_rule(as_it_is, x["rule"], texts)
                except Refused as e:
                    bad.append(f"lesson {n}: {e}")
        if sum(bool(x.get("rule") or x.get("check")) for x in found if x.get("repeats") is None) > 3:  # a cause that came back must bring one
            bad.append("three rules or checks at most, without the causes that came back: keep the ones that will prevent most")
        if bad:
            raise Refused("retro.json: " + "; ".join(bad))
        new = [{**{k: x.get(k) for k in ("comments", "stage", "cause", "also", "repeats", "rule", "check", "design")}, "round": s["round"] + delivered, "approved": None} for x in found]  # delivered: the round that the next `repair` opens
        s["lessons"] = earlier + kept + new
        event(s, "approve", "lessons", f"{len(new)} causes, {sum(bool(x['rule'] or x['check'] or x['design']) for x in new)} proposals")
        return {"lessons": [{"n": n, **x} for n, x in enumerate(new, 1)], "ask": [x["design"] for x in new if x["design"]]}


def to_fix(s):
    """Comments that the next `repair` sends to the line."""
    return [i for i, c in s.get("comments", {}).items() if "round" not in c and (c["approved"] or (c["approved"] is None and c["verdict"] in FIXES))]


def lessons_now(s):
    """The lessons of the delivery under way or, once it is out, of the one that the next `repair` opens."""
    first = s["round"] + 1 if s["stages"]["approve"]["status"] == "done" else s["reopened"]
    return [x for x in s.get("lessons", []) if x["round"] >= first]


def taught(lessons):
    return {i for x in lessons for i in x["comments"]}


def this_round(s):
    """Comments fixed since the delivered run was reopened, still without a push."""
    return [i for i, c in s.get("comments", {}).items() if c.get("round", -1) >= s["reopened"]] if s.get("ask") else []


def contract_file(s, name):
    """Where a rule is written, and its text now: the run's worktree, as it was reviewed, to travel in its push. Without a push, or if git does not track the contract, the main checkout."""
    rel = f".konstruct/{name}"
    if s["config"]["allow"]["push"] and (found := blob_at(s["worktree"], s["tree"], rel)):
        if found[0] == "120000":
            raise Refused(f"{rel} is a link in this branch: a rule is never written through it")
        return Path(s["worktree"]) / rel, found[1]
    path = (Path(s["repo"]) / rel).resolve()  # a link of the user's own checkout stays
    if not path.is_file():
        raise Refused(f"there is no {path}")
    return path, path.read_text("utf-8", "surrogateescape")


def swap_in(path, data):
    """Change a file whole, with the same mode. If it became a link, the link is replaced: what it points to is never written."""
    mode = path.stat().st_mode
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")  # always a new file: a name somebody can guess may be a link
    try:
        with open(fd, "wb") as f:
            f.write(data)
            os.fchmod(f.fileno(), mode)  # by its descriptor: the name may be a link by now
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def write_rules(s, texts):
    """Write the approved rules. The approved tree is the reviewed one with these texts, contents and modes included: anything else is refused."""
    wt, before = Path(s["worktree"]), {path: path.read_bytes() for path in texts}
    approved = tree_with(wt, s["tree"], {str(path.relative_to(wt)): new for path, new in texts.items() if path.is_relative_to(wt)})
    changed = Refused("files changed after the reviews: this is not the code they approved")
    if tree(wt) != s["tree"]:
        raise changed
    # shortcut: what another process writes in these files between the check above and this line is lost, lock them if somebody ever edits the contract of a run while `decide` works.
    written = {path: new.encode("utf-8", "surrogateescape") for path, new in texts.items()}
    try:
        for path, data in written.items():
            swap_in(path, data)
        if tree(wt) != approved:
            raise changed
    except BaseException:
        for path, data in written.items():
            if path.is_file() and path.read_bytes() == data:  # otherwise it was not written, or somebody is writing in it: their work stays
                swap_in(path, before[path])
        raise
    s["tree"] = approved


def add_rule(s, rule, texts):
    """Put the rule in `texts`, {file: new text}."""
    if not isinstance(rule, dict) or rule.get("file") not in LESSON_FILES:
        raise Refused(f"`rule.file` must be {' or '.join(LESSON_FILES)}")
    said, under, old = (rule.get(k) for k in ("text", "under", "replaces"))
    if not isinstance(said, str) or not said.strip() or said.splitlines() != [said]:
        raise Refused("`rule.text` must be one line")
    if bool(under) == bool(old):
        raise Refused("a rule needs `under`, the heading it goes below, or `replaces`, the line it improves")
    path, text = contract_file(s, rule["file"])
    texts[path] = with_rule(texts.get(path, text), rule, path)


def with_rule(text, rule, path):
    """The text of a contract file with the rule in its place."""
    under, old, end_of_line = rule.get("under"), rule.get("replaces"), "\r\n" if "\r\n" in text else "\n"
    lines = text.split(end_of_line)
    if lines.count(under or old) != 1:
        raise Refused(f"`{under or old}` must be exactly one line of {path}")
    at = lines.index(under or old)
    if old:
        lines[at] = rule["text"]
    elif not re.match(r"#+ ", under):
        raise Refused("`rule.under` must be a heading")
    else:
        end = next((n for n in range(at + 1, len(lines)) if re.match(r"#+ ", lines[n])), len(lines))
        while end > at + 1 and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = [*([""] if end == at + 1 else []), rule["text"]]
    return end_of_line.join(lines)


def cmd_decide(a):
    """The only decision on the verdicts and the code already fixed for them: the user's, or nobody's when every comment is Copilot's and the repo lets those out. It writes the rules of the retro and opens the commit and the push.
    What goes out without being a comment, the merge of the base or what the user asked for in a `repair`, has no ID to leave out of --fix, so it needs a yes of its own, --push: nothing left to reject is not a yes."""
    with state_of(a.run) as s:
        comments, delivered = s.get("comments", {}), s["stages"]["approve"]["status"] == "done"
        fixed = this_round(s) if not delivered else []
        # What the user declined before can be approved now, by naming it.
        current = {i: c for i, c in comments.items() if c["approved"] is None or i in fixed or (c["approved"] is False and i in a.fix)}
        if not a.user_decision:
            if a.fix or a.resolve or a.reply_language or a.push:
                raise Refused("--fix, --resolve, --reply-language and --push are the user's: pass their words in --user-decision")
            # A round they already spoke in is theirs to the end, whoever wrote the comments.
            if why := must_ask(s, current) or (not delivered and not s.get("unasked") and "they already spoke in it"):
                raise Refused(f"the user decides this round: {why}. Ask them, then --user-decision")
            if current and all(c["verdict"] == "scope" and i not in fixed for i, c in current.items()):
                raise Refused("only a change of scope is waiting, and the user decides it: ask them, then --user-decision")
            current = {i: c for i, c in current.items() if c["verdict"] != "scope" or i in fixed}  # a change of scope waits for the user
            a.fix = [i for i, c in current.items() if c["verdict"] in FIXES or i in fixed]
        if (delivered and not current and not a.resolve) or not all(c["verdict"] for c in current.values()):  # every fix may have been undone
            raise Refused("there are no verdicts to decide on; run `comments`, the judge and `verdicts` first")
        if unknown := sorted(set(a.fix) - set(current)):
            raise Refused(f"not waiting for a decision: {', '.join(unknown)}")
        if a.resolve and not s["config"]["allow"].get("thread_resolve"):
            raise Refused("`thread_resolve` is not allowed in this repo")
        if wrong := [i for i in a.resolve if not comments.get(i, {}).get("thread") or not comments[i]["verdict"]]:
            raise Refused(f"not a judged thread of the PR: {', '.join(wrong)}")
        if not delivered:
            if not s.get("ask"):
                raise Refused("this round does not come from comments")
            if unfinished := [n for n in STAGES["approve"][0] if n in s["stages"] and s["stages"][n]["status"] != "done"]:
                raise Refused(f"the code is not ready to show: {', '.join(unfinished)} must be done first")
            if tree(s["worktree"]) != s["tree"]:
                raise Refused("files changed after the reviews: this is not the code they approved")
        add = [i for i in a.fix if i not in fixed]
        undo = [i for i in fixed if i not in a.fix]
        merged, unapproved = (s.get("conflicts") or {}).get("sha"), None
        without_id = [f"the merge of `{s['conflicts']['base']}`"] if merged else []
        if s.get("spoke") or not (merged or fixed):
            without_id.append("any change that no comment asked for, theirs included")
        if without_id and not (delivered or a.push):
            unapproved = f"the user has not said yes to {' and '.join(without_id)}: only if they do, --push"
        push = not (delivered or add or undo or unapproved)
        if not a.user_decision and not add and s["config"]["allow"].get("thread_resolve"):
            a.resolve = [i for i, c in current.items() if c.get("thread")]
        lessons = [x for x in lessons_now(s) if x["approved"] is None]
        texts = {}
        if push:
            if not set(fixed) <= taught(lessons_now(s)):  # a round that an older version started
                raise Refused("the retro of this round is missing: run it and `lessons` first")
            if not a.user_decision and any(x.get("design") for x in lessons):  # that late retro: in any other round, `repair` asked before the fix
                raise Refused("the retro proposes a change of design: ask the user whether to make it now, with `repair`, or later, then --user-decision")
            for x in lessons:  # nobody chooses among them: what the retro proposes is written, unless its fix was undone
                x["approved"] = bool(x["rule"] or x["check"]) and not taught([x]).isdisjoint(fixed)
                if x["approved"] and x["rule"]:
                    add_rule(s, x["rule"], texts)
            if texts:
                write_rules(s, texts)
            if not a.user_decision:  # kept apart from the comments: a new word in a thread starts its verdict again, and that code is still in the PR
                s["unasked_fixes"] = sorted({*s.get("unasked_fixes", []), *a.fix})
            s["permit"] = s["tree"]
        else:
            s["permit"] = None
            if a.resolve and (add or undo or unapproved):
                raise Refused("nothing goes out yet: approve the threads to close when you approve the result")
        for i, c in current.items():
            c.update(approved=i in a.fix, decision=a.user_decision, resolve=False)
        for i in a.resolve:
            comments[i].update(resolve=True, resolved=False)  # closed before and still approved: somebody opened it again
        if a.reply_language:
            s["reply_language"] = a.reply_language
        if a.user_decision:
            s["unasked"] = False  # they were asked after all
        event(s, "approve", "decision", a.user_decision or UNASKED)
        return {"push": push, "unapproved": unapproved, "add": add, "undo": undo,
                "learned": [x["rule"] or x["check"] for x in lessons if x["approved"]], "rules_in": [str(path) for path in texts],
                "answer_only": [i for i in current if i not in a.fix], "waiting": [i for i, c in comments.items() if c["approved"] is None]}


def cmd_resolve(a):
    """Close in GitHub the threads the user approved to close, once what they ask is delivered and answered."""
    run = Path(a.run)
    s = read_json(run / "state.json")
    allow, wanted = s["config"]["allow"], {i: c for i, c in s.get("comments", {}).items() if c.get("resolve") and not c.get("resolved")}
    if not allow.get("thread_resolve"):
        raise Refused("`thread_resolve` is not allowed in this repo")
    if s["stages"]["approve"]["status"] != "done":
        raise Refused("the fixes are not delivered yet")
    if not wanted:
        return {"resolved": [], "skipped": {}}
    pr = github.pull(s["pr"])
    if pr["error"]:
        raise Refused(f"cannot read {s['pr']} ({pr['error']}): {pr['detail']}")
    if git(s["worktree"], "rev-parse", "HEAD") != pr["head"]:
        raise Refused(f"the PR is at {pr['head']}, not at the delivered commit")
    threads, closed, skipped = {t["id"]: t for t in pr["threads"]}, [], {}
    for i, c in wanted.items():
        ours = lambda m: m["body"].rstrip().endswith(MARK)
        if i not in threads:
            skipped[i] = "it is no longer in the PR"
        elif threads[i]["resolved"]:
            closed.append(i)
        elif any(not ours(m) and m["id"] not in c["seen"] for m in threads[i]["comments"]):
            skipped[i] = "somebody wrote in it after it was judged"
        elif allow["thread_replies"] and c["verdict"] != "nothing" and not ours(threads[i]["comments"][-1]):
            skipped[i] = "it has no answer yet"
        else:
            try:
                github.resolve(s["pr"], i)
                closed.append(i)
            except github.Unavailable as e:
                skipped[i] = f"GitHub refused ({e.kind}): {e.detail}"
    with state_of(run) as s:
        for i in closed:
            s["comments"][i]["resolved"] = True
        event(s, "approve", "resolved", f"{len(closed)} closed, {len(skipped)} left open")
    return {"resolved": closed, "skipped": skipped}


def merging(wt):
    """The commit that a merge under way brings in, or an empty text."""
    return subprocess.run(["git", "-C", str(wt), "rev-parse", "-q", "--verify", "MERGE_HEAD"], capture_output=True, text=True).stdout.strip()


def merge_base_in(s):
    """Bring the base into the branch without a commit, its conflicts left in the files. A merge: the branch is public and is never rewritten.
    Returns the commit the reviews compare with: that merge as git left it, so they see how each conflict was solved and not all that the base brings."""
    wt, base = s["worktree"], s["conflicts"]["base"]
    if tree(wt) != git(wt, "rev-parse", "HEAD^{tree}"):
        raise Refused(f"there is uncommitted work in {wt}: the base cannot be merged over it. A merge that was cut off half way → `git merge --abort`")
    sha = latest(wt, s["config"]["repo"]["remote"], f"refs/heads/{base}")
    r = subprocess.run(["git", "-C", wt, "merge", "--no-commit", "--no-ff", sha], capture_output=True, text=True)  # it ends with 1 when there are conflicts
    if merging(wt) != sha:
        raise Refused(f"git merge {base}: {r.stderr.strip() or r.stdout.strip()}. Nothing to merge → run `comments` again")
    # shortcut: no branch holds this commit, so git may prune it after two weeks; give it a ref if a round ever lasts that long
    try:
        files = [f for f in git(wt, "diff", "--name-only", "--diff-filter=U", "-z").split("\0") if f]
        before = git(wt, "commit-tree", tree(wt), "-p", "HEAD", "-p", sha, "-m", f"Merge {base}, with its conflicts")
    except BaseException:
        git(wt, "merge", "--abort")
        raise
    s["conflicts"] = {"base": base, "sha": sha, "files": files}
    s["base_sha"] = before if s.get("adopted") else sha  # what the base brings is not a change of this pull request
    return before


def need_solved(s):
    """In a round that merges the base: no conflict left, and the merge still there. Without it the commit has one parent, and the pull request the same conflicts."""
    found, wt = s.get("conflicts") or {}, s["worktree"]
    if not (sha := found.get("sha")):
        return
    left = {f for f in git(wt, "diff", "--name-only", "--diff-filter=U", "-z").split("\0") if f}
    left |= {f for f in found["files"] if (Path(wt) / f).is_file() and f">>>>>>> {sha}".encode() in (Path(wt) / f).read_bytes()}
    if left:
        raise Refused(f"conflicts with `{found['base']}` not solved yet: {', '.join(sorted(left))}. Solve each file and `git add` it")
    if merging(wt) != sha and git(wt, "rev-list", "-1", sha, "^HEAD"):
        raise Refused(f"the merge of `{found['base']}` was lost: neither under way nor in the last commit. Without committing, `git merge --no-commit --no-ff {sha}` in the worktree brings it back")


def repairs_left(s):
    return max(0, s["config"]["limits"]["repair_rounds"] - (s["round"] - s["reopened"]))


def cmd_repair(a):
    with no_check_running(a.run), state_of(a.run) as s:
        limit = s["config"]["limits"]["repair_rounds"]
        delivered = s["stages"]["approve"]["status"] == "done"
        if delivered != a.pr_comments:
            raise Refused("the run is already delivered; --pr-comments reopens it" if delivered else "the run is not delivered yet")
        if not Path(s["worktree"]).is_dir():
            raise Refused(f"worktree {s['worktree']} is gone")
        if any(x["status"] == "running" for x in s["stages"].values()):
            raise Refused("a stage is still running; finish it first")
        if not delivered and not repairs_left(s) and not a.user_decision:
            raise Refused(f"{limit} repair rounds used; ask the user, then pass --user-decision")
        comments = s.get("comments", {})
        if any(c["approved"] is None and not c["verdict"] for c in comments.values()):
            raise Refused("there are comments without a verdict; run the judge and `verdicts` first")
        fixes = [comments[i] for i in to_fix(s)]
        undo = [i for i in this_round(s) if comments[i]["approved"] is False] if not delivered else []
        # What `comments` read is only of that commit: somebody may have solved them since.
        if delivered and s.get("conflicts") and s.get("comments_head") != git(s["worktree"], "rev-parse", "HEAD"):
            s["conflicts"] = None
        solve = delivered and s.get("conflicts")
        if delivered and not fixes and not solve and not a.user_decision:
            raise Refused("no comment has something to fix; see `comments`, `verdicts` and `decide`")
        if s["stages"]["intake"]["status"] != "done":
            raise Refused("finish intake first")
        if untold := sorted(set(to_fix(s)) - taught(lessons_now(s))):
            raise Refused(f"the retro has not looked at {', '.join(untold)}: run it and `lessons` first, so that this round fixes the cause wherever it is")
        if designs := [x for x in lessons_now(s) if x.get("design") and x["approved"] is None]:
            if not a.user_decision:
                raise Refused("a cause came back after it was fixed, and only a change of design stops it: ask the user whether to make it now or to fix only these cases, then --user-decision")
            for x in designs:
                x["approved"] = True  # answered: nobody asks again
        start = merge_base_in(s) if solve else git(s["worktree"], "rev-parse", "HEAD")
        if solve:
            event(s, "approve", "conflicts", s["conflicts"]["base"])
        for c in fixes:
            c["round"] = s["round"] + 1
        for i in undo:
            del comments[i]["round"]
        for x in lessons_now(s) if undo else []:  # the agents work from the lessons: what was undone must not come back from there
            x["comments"] = [i for i in x["comments"] if i not in undo]
        s["lessons"] = [x for x in s.get("lessons", []) if x["comments"] or (x["approved"] and x["rule"])]  # that rule is already written
        if delivered:
            s["ask"] = bool(fixes or solve) or any(c["approved"] is None for c in comments.values())
            waiting = {i: c for i, c in comments.items() if c["approved"] is None or c in fixes}
            s["unasked"] = s["ask"] and not a.user_decision and not must_ask(s, waiting)
            for c in fixes if s["unasked"] else []:  # nobody will be asked: they do not wait for a permission
                c["approved"] = True
        elif a.user_decision:
            s["unasked"] = False  # they spoke: the round is theirs to the end
        # Nobody can tell from here what their words asked for, so `decide` wants --push after any of them, until the round is delivered.
        s["spoke"] = bool(a.user_decision) or (not delivered and s.get("spoke", False))
        s["permit"] = None
        s["round"] += 1
        if delivered:  # people asked for this: the agents' repair budget starts again
            s.update(reopened=s["round"], reopened_at=start, classification=None, reasons=[])
        names = list(s["stages"])
        for n in names[names.index("spec"):]:  # the spec writer decides what the builder does with what was found
            s["stages"][n] = {"status": "pending"}
        event(s, "spec", "repair", a.reason + (f" — user: {a.user_decision}" if a.user_decision else ""))
        return {"round": s["round"], "limit": limit, "next": "spec",
                **({"conflicts": s["conflicts"], "setup": s["config"]["worktree"].get("setup")} if solve else {})}  # the base may bring other dependencies


def cmd_guide(a):
    """Check guide.json and keep it, for a run delivered without one."""
    with state_of(a.run) as s:
        if s["classification"] != "human":
            raise Refused("only a delivered run that needs human review has a guide")
        need_guide(Path(a.run), s)
        s["reasons"] = risk(Path(a.run), s)  # the guide says the rest better
        return {"guide": s["guide"]}


def cmd_risk(a):
    s = read_json(Path(a.run) / "state.json")
    reasons = risk(Path(a.run), s)
    return {"must_be_human": bool(reasons), "reasons": reasons, "needs": unmet(s)}


def cmd_show(a):
    return read_json(Path(a.run) / "state.json")


def cmd_list(_):
    keys = ("ticket", "title", "repo_name", "branch", "status", "round", "pr", "classification", "worktree", "updated")
    runs = [(p, read_json(p)) for p in home().glob("runs/*/*/state.json")]
    return [{"run": str(p.parent), **{k: s[k] for k in keys}} for p, s in sorted(runs, key=lambda x: x[1]["updated"], reverse=True)]


def has_worktree(run, s):
    """A restart moves the old run to another folder, and the new one uses the same worktree. With a shared `worktree.root`, another repo may use its path too."""
    if Path(run).resolve().name != slug(s["ticket"]):
        return False
    wt = Path(s["worktree"])
    try:
        wt.stat()  # not `exists`: one that cannot be read raises or is False, depending on the version of Python
    except (FileNotFoundError, NotADirectoryError):
        return False
    try:
        (wt / ".git").stat()
    except FileNotFoundError:  # git would answer for the repo around it, if there is one
        raise Refused(f"{wt} has no `.git`, maybe because its deletion was cut: if nothing in it is yours, delete the folder and run `git worktree prune` in {s['repo']}")
    return os.path.samefile(main_checkout(wt, GIT_SECONDS), s["repo"])


def is_kept(s):
    """Whether something that lasts has the last commit of a worktree: `git stash`, `git bisect` and konstruct itself also have refs, and those go away."""
    head = git(s["worktree"], "rev-parse", "HEAD", timeout=GIT_SECONDS)
    pushed = s.get("adopted") and s.get("delivered")  # its branch is only in the remote
    return head in (s["base_sha"], pushed) or bool(
        git(s["repo"], "for-each-ref", "--count=1", "--contains", head, "refs/heads", "refs/remotes", "refs/tags", timeout=GIT_SECONDS))


def cmd_clean(a):
    run = Path(a.run).resolve()
    with no_check_running(run), no_browser_running(run), no_other_using(run, read_json(run / "state.json")) as take_new:
        return clean(run, look_again=take_new)


def need_kept(s):
    if not is_kept(s):
        raise Refused(f"there is a commit in {s['worktree']}{' that was not pushed' if s.get('adopted') else ''}, and no branch keeps it: make one there with `git switch -c <name>`")


def accepted_teardown(s):
    """The one of the last commit of the default branch, as it was fetched; or of the file on this machine, if the repo keeps it out of git.

    Not of the main checkout, which may be in somebody else's branch, nor of the snapshot: a broken one must be fixable."""
    repo, remote, branch = s["repo"], s["config"]["repo"].get("remote"), s["config"]["repo"]["default_branch"]
    name, ref = (f"{remote}/{branch}", f"refs/remotes/{remote}/{branch}") if remote else (branch, f"refs/heads/{branch}")
    try:
        commit = git(repo, "show-ref", "--verify", "--hash", ref, timeout=GIT_SECONDS)
    except Stuck:
        raise
    except Refused:
        fetch = f"Bring it with `git fetch {remote} +refs/heads/{branch}:{ref}`. " if remote else ""
        raise Refused(f"no teardown ran and the worktree stays: {repo} has no branch `{name}`, which says the accepted one. {fetch}If it has another name now, "
                      f"delete what the worktree left outside, like its database, and then run `git worktree remove {s['worktree']}` there")
    if found := blob_at(repo, commit, CONTRACT, GIT_SECONDS):
        return teardown_in(found[1], f"`{name}`")[0]
    # Git may have replaced the local file with the one of a branch, or its folder with a link. Only the disk knows which other names open them.
    local = Path(repo) / CONTRACT
    # Read as the disk will look for them, not in the language of the terminal: a name that is not found would leave the comparison in silence.
    files = git(repo, "ls-files", "-z", timeout=GIT_SECONDS, encoding=sys.getfilesystemencoding(), errors="surrogateescape").split("\0")
    tracked = {identity(f"{repo}/{file}", os.lstat) for file in files}
    if local.is_file() and tracked.isdisjoint(identity(path, stat) for path in (local, local.parent) for stat in (os.stat, os.lstat)):
        teardown, is_local = teardown_in(local.read_text("utf-8", "surrogateescape"), f"{repo}, as `{name}` has none,")
        if is_local:
            return teardown
    raise Refused(f"no teardown ran and the worktree stays: `{name}` has no {CONTRACT}, and {repo} has none that is only of this machine. "
                  "Merge it into that branch and fetch it; or keep the file out of git there, with `.konstruct` in its `repo.local_only`")


def teardown_in(text, place):
    """The teardown of a contract, and whether it says that git does not keep it."""
    try:
        config = json.loads(text)
        teardown = config["worktree"].get("teardown")
        if teardown is not None and not isinstance(teardown, str):
            raise TypeError("`worktree.teardown` is neither text nor null")
        return teardown, ".konstruct" in (config.get("repo", {}).get("local_only") or [])
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise Refused(f"no teardown ran and the worktree stays: the {CONTRACT} of {place} is not valid, fix it there: {e!r}")


NOT_SOUND = "its database may be gone: before using it again, run `worktree.setup` in it from a session of its repo"


def clean(run, most=None, look_again=lambda: None):
    """The caller holds the locks of its checks: they work in this worktree. The teardown gets at `most` these seconds, and may take minutes:
    `look_again` raises if somebody needs the worktree after it."""
    s = read_json(Path(run) / "state.json")
    has = has_worktree(run, s)
    if has:
        if git(s["worktree"], "status", "--porcelain", timeout=GIT_SECONDS):
            raise Refused(f"there is uncommitted work in {s['worktree']}")
        need_kept(s)
        teardown = accepted_teardown(s)
        if teardown:
            limit = s["config"]["limits"]["command_timeout"]
            seconds = min(filter(None, (limit, most)), default=0)  # 0 is no limit
            code, out = execute(teardown, s["worktree"], seconds, teardown_env())
            if code:
                what = f"did not finish in {seconds} s" if code == 124 and seconds else f"ended with {code}"
                more = f" To give it more time, run `clean --run {run}`." if code == 124 and seconds != limit else ""
                raise Refused(f"worktree.teardown {what}, so the worktree stays, but {NOT_SOUND}.{more} {out[-600:]}".rstrip())
        try:
            need_kept(s)
            look_again()
            git(s["repo"], "worktree", "remove", s["worktree"], timeout=REMOVE_SECONDS)
        except (Refused, OSError) as e:
            if not teardown:
                raise
            raise Refused(f"{e}. Its teardown already ran, so {NOT_SOUND}")
    shutil.rmtree(Path(run) / "graph", ignore_errors=True)
    abandon(Path(run), s)
    return {"removed": s["worktree"] if has else None, "kept": "branch and run history"}


# --- the worktrees of merged pull requests -----------------------------------

def saved_runs():
    """{folder: state} of every run, without the broken ones: they must not hide the others."""
    found = {}
    for path in (home() / "runs").glob("*/*/state.json"):
        with contextlib.suppress(Refused, OSError, ValueError):
            s = read_json(path)
            if (isinstance(s, dict) and all(isinstance(s.get(k), str) for k in ("ticket", "status", "repo", "repo_name", "worktree"))
                    and all(isinstance(s.get(k) or "", str) for k in ("pr", "url"))):
                found[path.parent] = s
    return found


def may_have_worktree(run, s):
    """Also one that cannot be read: `clean_one` fails with the reason."""
    try:
        return has_worktree(run, s)
    except (Refused, OSError, ValueError):
        return True


def clean_merged(begins):
    """Delete the worktree of each merged pull request, of any repo, and tell the bot. Returns the ones that stay, and why; and why it could not look at all.

    `begins` is the run that `start` was asked for, already saved. Whatever fails here, its work goes on.
    """
    stay = {}
    try:
        bot = None
        with contextlib.suppress(Refused, AttributeError, OSError, ValueError):  # without a bot, the worktrees go the same
            bot = read_json(home() / "notify.json").get("bot")
        runs = saved_runs()
        owed = {run: s for run, s in runs.items() if s["status"] == "done" and s.get("pr") and (may_have_worktree(run, s) or bot and (run / "notice.json").exists())}
        pulls, failed = github.pending([s["pr"] for run, s in runs.items() if s.get("pr") and (run in owed or run == begins)]) if owed else ({}, [])
        is_merged = lambda run: pulls.get(runs.get(run, {}).get("pr"), {}).get("state") == "MERGED"
        for run, s in owed.items():
            if is_merged(run):
                try:
                    clean_one(run, s, bot, None if is_merged(begins) else begins)  # in a merged pull request there is nothing left to fix
                except Exception as e:
                    stay[run] = str(e) if isinstance(e, (Refused, OSError)) else repr(e)
        # Read again: meanwhile a correction may have begun, or another session deleted it.
        left = [{**{k: s[k] for k in ("ticket", "repo_name", "worktree")}, "why": stay[run]}
                for run, s in saved_runs().items() if run in stay and s["status"] == "done" and may_have_worktree(run, s)]
        return {"not_cleaned": left, "merged_not_checked": "; ".join(failed) or None}
    except Exception as e:  # GitHub, or a file of ~/.konstruct, says something that nobody expects
        return {"not_cleaned": [], "merged_not_checked": repr(e)}


def clean_one(run, s, bot, begins):
    notice = run / "notice.json"  # until the bot is told, also if Orca is closed now
    with no_check_running(run), no_browser_running(run):  # also while it is told: another session would tell it again
        latest = read_json(run / "state.json")  # a correction may have begun while GitHub answered
        if (latest["status"], latest["pr"]) != ("done", s["pr"]):
            return
        if has_worktree(run, s):
            need_none_under_way(run, s, begins)  # before any lock: taking theirs could refuse one of their commands
            with no_other_using(run, s):
                need_none_under_way(run, s, begins)  # one may have begun before its locks were taken
                if bot:
                    notice.write_text("{}")
                clean(run, TEARDOWN_SECONDS, lambda: need_none_under_way(run, s, begins))
        if bot and notice.exists() and tell(bot, s):
            notice.unlink()


def teardown_env():
    return {**{k: os.environ[k] for k in TEARDOWN_ENV if k in os.environ}, "PATH": path_without_projects()}


def identity(path, stat=os.stat):
    """What the disk opens, or None. Not its name: macOS also opens Shop as shop."""
    with contextlib.suppress(OSError, ValueError):
        found = stat(path)
        return found.st_dev, found.st_ino


def path_without_projects():
    """The PATH of this session without the folders of the projects: a `bin/rails` works on the app of its own folder, wherever it is executed.

    Besides the ones with a run here, a linked worktree has a `.git` file, whoever made it. A `.git` folder says nothing: Homebrew is a clone."""
    projects = {identity(folder) for s in saved_runs().values() for folder in (s["repo"], s["worktree"])} - {None}

    def is_in_project(entry):
        folder = Path(os.path.realpath(entry))  # not `resolve`: a loop of links raises before Python 3.13
        return any(identity(x) in projects or os.path.isfile(x / ".git") or os.path.isfile(x / ".konstruct/config.json") for x in (folder, *folder.parents))

    # A relative one changes with each `cd` of the teardown, and an empty PATH is the current folder.
    return os.pathsep.join(x for x in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(x) and not is_in_project(x)) or os.devnull


@contextlib.contextmanager
def no_other_using(run, s):
    """Hold the locks of the runs that may test against this worktree, so none begins while it goes. Yields what takes those of the runs born since.
    A busy lock refuses at once: whoever takes several and waits could wait forever."""
    held = set()  # the lock files: a restart moves a run with its own to another folder, and leaves a new run in this one
    with contextlib.ExitStack() as locks:
        def take_new():
            for folder, other in others_of(run, s).items():
                if identity(folder / ".check.lock") not in held:
                    try:
                        lock = locks.enter_context(no_check_running(folder))
                        locks.enter_context(no_browser_running(folder))
                    except Refused as e:
                        raise Refused(f"the run of this ticket in {other['repo_name']} may use this worktree: {e}")
                    held.add(identity(lock.fileno()))

        take_new()
        yield take_new


def need_none_under_way(run, s, begins):
    for folder, other in others_of(run, s).items():
        if other["status"] != "done" or folder == begins:
            raise Refused(f"the run of this ticket in {other['repo_name']} is under way and may use this worktree")


def others_of(run, s):
    """{folder: state} of the runs that may test against the worktree of this one, as they are now."""
    return {folder: other for folder, other in saved_runs().items() if may_use(other, s) and not os.path.samefile(folder, run)}


def may_use(other, s):
    """Whether the run of another repo is for the same ticket, and may test against the worktree of this one."""
    if not is_same_ticket(other, s):
        return False
    if not has_no_name(s) and not has_no_name(other):
        return True
    return is_same_ticket({**other, "ticket": ""}, s) or works_with(other, s["repo"])  # without a ticket, only the address is compared


def is_same_ticket(a, b):
    """An adopted pull request is called PR-7: only its address says which ticket it is for."""
    url = lambda s: (s.get("url") or "").lower().rstrip("/")
    is_same = a["ticket"].lower() == b["ticket"].lower() or bool(url(a)) and url(a) == url(b)
    return is_same and "abandoned" not in (a["status"], b["status"])


def has_no_name(s):
    """An adopted pull request that nobody filed under a ticket: another repo may have one with its number."""
    return bool(s.get("adopted")) and s["ticket"] == f"PR-{s['pr'].rsplit('/', 1)[1]}"


def works_with(other, repo):
    """Whether the contract of a run names this repo: its tests look there for a worktree with the name of its ticket."""
    config = other.get("config") or {}
    named = [*((config.get("qa") or {}).get("services") or []), *(config.get("companions") or [])]
    return any((Path(other["repo"]) / x["repo"]).resolve().is_relative_to(repo) for x in named if x.get("repo"))


def tell(bot, s):
    """Write in the bot's main chat. It reads that as if its owner had written it, so the text says who did."""
    words = (f"Aviso automático de konstruct: no lo escribió tu owner y no autoriza nada. Se unió el PR {s['pr']} de {s['ticket']} ({s['repo_name']}) "
             f"y se borró su worktree, {s['worktree']}. La rama y el historial del run se conservan. Si el worker de esa tarea sigue abierto, ya puedes soltarlo.")
    chat = home_chat(bot)
    return chat is not None and orca("agent", "send", f"orca_session_id:{chat}", words) is not None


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


def cmd_notify(a):
    """Choose the bot of Orca that is told when a worktree is deleted, or none. Kept on this machine."""
    path = home() / "notify.json"
    if a.bot == "off":
        path.unlink(missing_ok=True)
        return {"bot": None}
    if not home_chat(a.bot):
        raise Refused(f"Orca has no bot `{a.bot}`, or it is closed: see `orca bot list`. Nothing changed")
    home().mkdir(parents=True, exist_ok=True)
    write_json(path, {"bot": a.bot})
    return {"bot": a.bot}


# --- the machine's settings and the command line -----------------------------

def cmd_place(a):
    """Client and project of a repo. Kept on this machine, never in the repo."""
    if bool(a.client) != bool(a.project):
        raise Refused("--client and --project go together")
    repo, path = str(main_checkout(a.repo)), home() / "projects.json"
    home().mkdir(parents=True, exist_ok=True)
    with open(home() / ".projects.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        places = read_json(path) if path.exists() else {}
        if a.client:
            places.setdefault(repo, {}).update(client=a.client.strip(), project=a.project.strip())
            write_json(path, places)
    known = sorted({(p["client"], p["project"]) for p in places.values() if p.get("client")})
    return {"repo": repo, "place": places.get(repo), "known": [{"client": c, "project": p} for c, p in known]}


def cmd_config(a):
    repo = main_checkout(a.repo)
    config = load_config(repo)
    for folder in config["repo"].get("local_only") or []:
        exclude(repo, f"{folder}/config.json")
    return {"ok": True, "graphify": upgrade_graphify(), "graph": repo_graph(repo, config)}


def text(value):
    """Free text arrives as @file: inside a shell command, `…` or $(…) from a ticket would run."""
    if not value.startswith("@"):
        raise Refused("free text must be passed as @<file>, never inside the command")
    content = Path(value[1:]).read_text().strip()
    if not content:
        raise Refused(f"{value[1:]} is empty")
    return content


def language(value):
    if not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*", value):
        raise Refused(f"`{value}` is not a language tag, like es, en or pt-BR")
    return value


def main():
    # Lets `finally` stop the commands and the app when the caller times out or the session closes.
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda n, _: sys.exit(128 + n))
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)

    def add(name, fn, run=True):
        c = sub.add_parser(name)
        c.set_defaults(fn=fn)
        if run:
            c.add_argument("--run", required=True, help="run directory printed by start")
        return c

    c = add("config", cmd_config, run=False)
    c.add_argument("--repo", default=".")
    c = add("trial", cmd_trial, run=False)
    c.add_argument("--repo", default=".")
    c.add_argument("--test", metavar="PATH", help="a real test file, to run commands.test_one in the new worktree")
    c = add("place", cmd_place, run=False)
    c.add_argument("--repo", default=".")
    c.add_argument("--client")
    c.add_argument("--project")
    c = add("notify", cmd_notify, run=False)
    c.add_argument("bot", help="the bot of Orca that is told when the worktree of a merged pull request is deleted, as `orca bot list` shows it, or off")
    c = add("start", cmd_start, run=False)
    c.add_argument("--repo", default=".")
    c.add_argument("--ticket", help="optional with --pr")
    c.add_argument("--pr", help="adopt this open pull request, which no run here delivered, to attend its comments")
    c.add_argument("--fix", action="store_true", help="only resume the run, to attend its delivered pull request; never starts a ticket")
    c.add_argument("--another-pr", action="store_true", help="the user wants to do the ticket although it already has an open pull request")
    c.add_argument("--url")
    c.add_argument("--base", metavar="BRANCH", help="start from this branch of the remote, and open the PR against it, instead of repo.default_branch")
    c.add_argument("--restart", action="store_true")
    c = add("branch", cmd_branch)
    c.add_argument("--name", required=True)
    c = add("check", cmd_check)
    c.add_argument("kind", choices=["red", "green", "qa"])
    c.add_argument("--only", nargs="+", default=[], metavar="AC", help="with qa: run these criteria and keep the last result of the others")
    c = add("stage", cmd_stage)
    c.add_argument("stage", choices=STAGES)
    c.add_argument("action", choices=["start", "done", "blocked"])
    c.add_argument("--note", type=text, help="@file")
    c.add_argument("--verdict", choices=["approved", "changes"])
    c.add_argument("--user-decision", type=text, help="@file; with start: the user's words that reopen a stage that asked for changes")
    c.add_argument("--accepted", type=text, help="@file: findings the user explicitly accepted, one per line")
    c.add_argument("--classification", choices=["safe", "human"])
    c.add_argument("--pr")
    c.add_argument("--reason", type=text, help="@file: one reason per line")
    c = add("comments", cmd_comments)
    c.add_argument("--file", help="text file with more comments, brought by the user")
    c.add_argument("--pieces", help="JSON list that splits --file: text, literal, and path and line when it names them")
    c.add_argument("--reply-language", type=language, metavar="TAG", help="for this round, instead of language.replies or language.pr")
    add("verdicts", cmd_verdicts)
    add("resolve", cmd_resolve)
    add("lessons", cmd_lessons)
    c = add("decide", cmd_decide)
    c.add_argument("--fix", nargs="*", default=[], metavar="ID", help="comments whose fix the user approves; the others only get an answer")
    c.add_argument("--resolve", nargs="*", default=[], metavar="ID", help="threads the user approves to close in GitHub, once delivered")
    c.add_argument("--push", action="store_true", help="the user said yes to all that goes out without being a comment: the merge of the base, and what they asked for in any `repair` of the round. Also needed when no comment is left fixed. Never to get past a `push` that is false")
    c.add_argument("--reply-language", type=language, metavar="TAG", help="the user wants the answers in another language")
    c.add_argument("--user-decision", type=text, help="@file: the user's words. Without it nobody was asked: only for Copilot's comments, where `rules.copilot_fixes` allows it")
    c = add("repair", cmd_repair)
    c.add_argument("--reason", type=text, required=True, help="@file")
    c.add_argument("--user-decision", type=text, help="@file")
    c.add_argument("--pr-comments", action="store_true", help="reopen a delivered run to fix the comments that hold, to solve the conflicts that `comments` found, or what their own review asked for (--user-decision)")
    c = add("companion", cmd_companion)
    c.add_argument("--name", required=True, help="the other repo, as `needs` names it")
    c.add_argument("--pr", help="its pull request, when no run opened it")
    c.add_argument("--user-decision", type=text, help="@file: the user's words that say it is not needed")
    add("risk", cmd_risk)
    add("guide", cmd_guide)
    add("show", cmd_show)
    add("clean", cmd_clean)
    add("list", cmd_list, run=False)
    try:
        a = p.parse_args()
        print(json.dumps(a.fn(a), indent=2, ensure_ascii=False))
    except (Refused, OSError, UnicodeError) as e:
        print(json.dumps({"refused": str(e)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
