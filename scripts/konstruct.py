#!/usr/bin/env python3
"""konstruct run state and gates.

State and artifacts of every run live in ~/.konstruct/runs/<repo>/<ticket>/ (or
$KONSTRUCT_HOME), never in the repository. Agents produce work; this script
decides whether a stage may advance. Python 3.10+, macOS or Linux.
"""
import argparse
import base64
import contextlib
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import github

STAGES = {  # stage: (stages that must be done first, artifact it must write)
    "intake": ([], "brief.md"),
    "spec": (["intake"], "spec.md"),
    "build": (["spec"], "build.md"),
    "verify": (["build"], "verify.md"),
    "security": (["verify"], "security.md"),
    "review": (["verify"], "review.md"),
    "approve": (["security", "review"], "pr.md"),
}
ALLOW = {  # permission: the one it depends on
    "push": None, "pr": "push", "pr_ready": "pr", "thread_replies": "pr",
    "tracker_status": None, "tracker_comment": None, "issue_create": None,
}
VERDICTS = {  # what the judge says of a PR comment: the fields it must bring
    "applies": ("evidence", "fix", "to"), "other_fix": ("evidence", "fix", "to", "reply"), "rejected": ("evidence", "reply"),
    "done": ("evidence", "reply"), "preference": ("evidence", "reply"), "scope": ("fix", "to", "reply"), "nothing": (),
}
MARK = "<!-- konstruct -->"  # ends every reply the approver posts, so it is not taken for a new comment
LANGUAGES = {"chat", "artifacts", "pr", "commit", "code", "tracker"}


class Refused(Exception):
    pass


def home():
    return Path(os.environ.get("KONSTRUCT_HOME") or Path.home() / ".konstruct")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git(cwd, *args, env=None):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env)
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
    os.replace(tmp, path)  # the board reads while we write


@contextlib.contextmanager
def state_of(run):
    """Load the state under a lock and save it if the block does not raise."""
    run = Path(run)
    if not (run / "state.json").is_file():
        raise Refused(f"no run at {run}")
    with open(run / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        s = read_json(run / "state.json")
        yield s
        stages = s["stages"].values()
        s["status"] = (
            "done" if s["stages"]["approve"]["status"] == "done"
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
        if not isinstance(c["human_review"].get("paths"), list):
            bad.append("human_review.paths must be a list")
        if not isinstance(c["human_review"].get("max_lines"), int):
            bad.append("human_review.max_lines must be an integer")
    if bad:
        raise Refused(f"{path}: " + "; ".join(bad))
    return c


# --- git --------------------------------------------------------------------

def main_checkout(path):
    return Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).parent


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


def repo_graph(repo, config):
    """Graph of the main checkout, for init and the user's own sessions. Runs build their own."""
    graph = repo / "graphify-out" / "graph.json"
    shared = git(repo, "ls-files", "graphify-out")  # some teams commit it
    if not shared and subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", str(graph)]).returncode:
        exclude = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
        exclude.parent.mkdir(exist_ok=True)
        with open(exclude, "a") as f:
            f.write("\n/graphify-out/\n")
    return str(graph) if graph.is_file() else build_graph(repo, "graphify-out", config["limits"]["command_timeout"])


def abandon(run, s):
    """An unfinished run that loses its worktree is history, not work in progress."""
    if s["status"] != "done":
        write_json(run / "state.json", {**s, "status": "abandoned", "updated": now()})


def cmd_start(a):
    repo = main_checkout(a.repo)
    config = load_config(repo)
    repo_id = f"{slug(repo.name)}-{hashlib.sha256(str(repo).encode()).hexdigest()[:6]}"
    run = home() / "runs" / repo_id / slug(a.ticket)
    if (run / "state.json").exists():
        s = read_json(run / "state.json")
        if not a.restart:
            if s["status"] != "done" and not Path(s["worktree"]).is_dir():
                raise Refused(f"worktree {s['worktree']} is gone; use --restart to begin again")
            graph = run_graph(run, s) if Path(s["worktree"]).is_dir() else None  # delivered and cleaned
            return {"mode": "resume", "run": str(run), "graph": graph, "state": s}
        if Path(s["worktree"]).exists():
            raise Refused("the previous worktree still exists; `clean` it before --restart")
        abandon(run, s)
        run.rename(run.with_name(f"{run.name}.{int(time.time())}"))

    branch, remote = config["repo"]["default_branch"], config["repo"].get("remote")
    if remote:
        git(repo, "fetch", remote, branch)
        base_sha = git(repo, "rev-parse", "FETCH_HEAD")
    else:
        base_sha = git(repo, "rev-parse", branch)
    root = Path(config["worktree"].get("root") or "../worktrees/{repo}".format(repo=repo.name))
    wt = (repo / root / slug(a.ticket)).resolve()
    if wt.exists():
        raise Refused(f"{wt} already exists and belongs to no run")
    wt.parent.mkdir(parents=True, exist_ok=True)
    git(repo, "worktree", "add", "--detach", str(wt), base_sha)

    try:
        copied = copy_ignored(repo, wt, config["worktree"].get("copy", []))
        run.mkdir(parents=True, exist_ok=True)
        graph = run_graph(run, {"worktree": str(wt), "config": config})
    except BaseException:  # created above, so nothing of the user's is in it
        git(repo, "worktree", "remove", "--force", str(wt))
        raise

    s = {
        "ticket": a.ticket, "url": a.url, "title": a.ticket, "repo": str(repo), "repo_name": repo.name,
        "worktree": str(wt), "branch": None, "base": branch, "base_sha": base_sha,
        # Snapshot: a run cannot loosen its own gates by editing the config.
        "config": config, "round": 0, "reopened": 0, "status": "running", "created": now(), "updated": now(),
        "stages": {n: {"status": "pending"} for n in STAGES}, "events": [],
        "locked": {}, "spec": None, "tree": None, "accepted": [], "pr": None, "classification": None, "reasons": [],
    }
    event(s, "intake", "created", f"from {branch} {base_sha[:9]}")
    write_json(run / "state.json", s)
    return {"mode": "new", "run": str(run), "graph": graph, "copied": copied, "setup": config["worktree"].get("setup"), "state": s}


def cmd_branch(a):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", a.name):
        raise Refused("branch name: only letters, digits, and . _ / -")
    title = re.search(r"^# +(.+)$", (Path(a.run) / "brief.md").read_text(), re.M)
    if not title:
        raise Refused("brief.md has no `# title`")
    with state_of(a.run) as s:
        if s["branch"]:
            raise Refused(f"already on {s['branch']}")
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


def execute(command, wt, timeout):
    """Run a shell command in its own process group; (exit code, output). 124 = timeout."""
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen(command, shell=True, cwd=wt, stdout=out, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            code = p.wait(timeout=timeout or None)
        except subprocess.TimeoutExpired:
            code = 124
        finally:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(p.pid, signal.SIGKILL)
            p.wait()
        out.seek(0)
        return code, out.read().decode(errors="replace")


def failed_for_real(code):
    return code not in (0, 124, 126, 127)  # timeout or command not found prove nothing


@contextlib.contextmanager
def no_check_running(run):
    """Hold the run's check lock, after undoing a mutation left behind by a killed check."""
    run = Path(run)
    if not run.is_dir():
        raise Refused(f"no run at {run}")
    with open(run / ".check.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("a check of this run is still running; wait for it")
        pending = run / "mutating.json"
        if pending.exists():
            m = read_json(pending)
            path = Path(m["path"])
            if path.is_file() and sha(path) == m["mutated"]:  # anything else is someone's work
                path.write_bytes(base64.b64decode(m["original"]))
            pending.unlink()
        yield


def check_red(criteria, wt, timeout):
    results = []
    for c in criteria:
        if c.get("manual"):
            continue
        code, out = execute(c["run"], wt, timeout)
        if c.get("guard"):
            ok, why = code == 0, "guard must already pass"
        else:
            ok, why = failed_for_real(code) and c["red_match"] in out, "must fail showing `red_match`"
        results.append({"id": c["id"], "run": c["run"], "exit": code, "ok": ok,
                        "why": None if ok else why, "output": out[-3000:]})
    return results


def check_green(criteria, wt, timeout, commands):
    jobs = [(c["id"], c["run"]) for c in criteria if not c.get("manual")]
    jobs += [(n, commands[n]) for n in commands.get("gate", [])]
    results = []
    for name, command in jobs:
        code, out = execute(command, wt, timeout)
        results.append({"id": name, "run": command, "exit": code, "ok": code == 0, "output": out[-3000:]})
    return results


def check_mutate(criteria, wt, timeout, run, locked):
    """Break the code on purpose, once per mutation; the criterion's test must notice."""
    auto = {c["id"]: c for c in criteria if not c.get("manual")}
    mutations = read_json(run / "mutations.json") if auto else []
    if missing := sorted(set(auto) - {m.get("ac") for m in mutations}):
        raise Refused(f"mutations.json: no mutation for {', '.join(missing)}")
    if extra := sorted({str(m.get("ac")) for m in mutations} - set(auto)):
        raise Refused(f"mutations.json: unknown or manual criteria {', '.join(extra)}")
    for m in mutations:  # validate everything before touching any file
        if not all(isinstance(m.get(k), str) for k in ("file", "old", "new")):
            raise Refused(f"mutations.json: {m.get('ac')} needs `file`, `old` and `new`")
        path = inside(wt, m["file"])
        if path in {inside(wt, t) for t in locked}:
            raise Refused(f"mutate the code, not the test: {m['file']}")
        try:
            found = path.read_bytes().decode().count(m["old"]) if path.is_file() else 0
        except UnicodeDecodeError:
            raise Refused(f"{m['file']} is not UTF-8; mutate another file")
        if found != 1:
            raise Refused(f"{m['file']}: `old` must appear exactly once")
        if m["old"] == m["new"]:
            raise Refused(f"{m['file']}: mutation changes nothing")
    results = []
    for ac in dict.fromkeys(m["ac"] for m in mutations):  # a failing test would "detect" anything
        code, out = execute(auto[ac]["run"], wt, timeout)
        if code:
            raise Refused(f"{ac} is not green before mutating (exit {code}): {out[-800:]}")
    stamp = int(time.time())
    for n, m in enumerate(mutations):
        path = inside(wt, m["file"])
        original = path.read_bytes()
        mutated = original.decode().replace(m["old"], m["new"]).encode()
        write_json(run / "mutating.json", {"path": str(path), "original": base64.b64encode(original).decode(),
                                           "mutated": hashlib.sha256(mutated).hexdigest()})
        try:
            path.write_bytes(mutated)
            # Distinct mtimes: caches keyed by mtime+size (.pyc) would run the wrong version.
            os.utime(path, (stamp + 2 * n + 1,) * 2)
            code, out = execute(auto[m["ac"]]["run"], wt, timeout)
        finally:
            path.write_bytes(original)
            os.utime(path, (stamp + 2 * n + 2,) * 2)
            (run / "mutating.json").unlink()
        ok = failed_for_real(code)
        results.append({"id": m["ac"], "file": m["file"], "old": m["old"], "new": m["new"], "exit": code, "ok": ok,
                        "why": None if ok else "survived: the test does not notice this change" if code == 0
                        else "inconclusive: timeout or command not found", "output": out[-3000:]})
    return results


def cmd_check(a):
    with no_check_running(a.run):
        return run_check(a)


def run_check(a):
    run = Path(a.run)
    s = read_json(run / "state.json")
    wt, config = s["worktree"], s["config"]
    timeout = config["limits"]["command_timeout"]
    criteria = spec_of(run, s)
    before = tree(wt)
    if a.kind == "red":
        results = check_red(criteria, wt, timeout)
    elif a.kind == "green":
        results = check_green(criteria, wt, timeout, config["commands"])
    else:
        results = check_mutate(criteria, wt, timeout, run, s["locked"])
    after = tree(wt)
    ok = all(r["ok"] for r in results) and before == after
    write_json(run / f"check-{a.kind}.json",
               {"ok": ok, "at": now(), "round": s["round"], "tree": after, "spec": sha(run / "spec.json"),
                "tree_changed": before != after, "results": results})
    passed = sum(r["ok"] for r in results)
    with state_of(run) as st:
        stage = {"red": "spec", "green": "build", "mutate": "verify"}[a.kind]
        event(st, stage, f"check:{a.kind}", f"{passed}/{len(results)} {'ok' if ok else 'FAILED'}")
    return {
        "ok": ok, "passed": passed, "total": len(results), "details": str(run / f"check-{a.kind}.json"),
        "failed": [{**r, "output": r["output"][-1200:]} for r in results if not r["ok"]],
        **({"tree_changed": "the commands left files behind; ignore or remove them"} if before != after else {}),
    }


# --- stages -----------------------------------------------------------------

def need_check(run, s, kind):
    c = read_json(Path(run) / f"check-{kind}.json")
    if not c["ok"]:
        raise Refused(f"check {kind} did not pass")
    if c["tree"] != tree(s["worktree"]) or c["spec"] != sha(Path(run) / "spec.json"):
        raise Refused(f"check {kind} is stale: files changed after it ran")


def need_locked(run, s):
    changed = [t for t, h in s["locked"].items()
               if not inside(s["worktree"], t).is_file() or sha(inside(s["worktree"], t)) != h]
    if sha(Path(run) / "spec.json") != s["spec"]:
        changed.append("spec.json")
    if changed:
        raise Refused(f"the spec was modified after the spec stage: {', '.join(changed)}")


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
        # fnmatch's * also crosses "/", and the leading slash lets **/x match at the root
        if hit := next((p for p in rules["paths"] if fnmatch.fnmatchcase("/" + path.lower(), p.lower())
                        or fnmatch.fnmatchcase(path.lower(), p.lower())), None):
            reasons.append(f"sensitive path: {path} ({hit})")
    if lines > rules["max_lines"]:
        reasons.append(f"{lines} changed lines, over the limit of {rules['max_lines']}")
    if manual := [c["id"] for c in spec_of(run, s) if c.get("manual")]:
        reasons.append(f"criteria without an automated test: {', '.join(manual)}")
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
    # Kept with the run: as a login service, the board may not read the repo (macOS guards Desktop and Documents).
    files = {w.rsplit(":", 1)[0] for x in steps for w in x.get("where") or []}
    write_json(run / "guide-code.json", {f: code_of(s, s["guide_tree"], f) for f in sorted(files)})


def finish(a, run, s, stage):
    """Gates to leave a stage. Raises Refused; returns the stage's final status."""
    st, wt = s["stages"][stage], s["worktree"]
    artifact = run / STAGES[stage][1]
    if not artifact.is_file() or artifact.stat().st_mtime < st["epoch"] - 1:
        raise Refused(f"{artifact.name} was not written in this stage")
    if stage not in ("intake", "spec"):
        need_locked(run, s)
    if stage == "intake":
        if not s["branch"]:
            raise Refused("create the branch first")
        if not re.search(r"\bAC\d+\b", artifact.read_text()):
            raise Refused("brief.md has no acceptance criteria (AC1, AC2, …)")
    elif stage == "spec":
        need_check(run, s, "red")
        s["spec"] = sha(run / "spec.json")
        s["locked"] = {t: sha(inside(wt, t)) for c in spec_of(run, s) for t in c.get("tests", [])}
    elif stage == "build":
        need_check(run, s, "green")
        s["tree"] = tree(wt)
    elif stage in ("verify", "security", "review"):
        if tree(wt) != s["tree"]:
            raise Refused("files changed after the build stage; this stage is read-only")
        if not a.verdict:
            raise Refused("--verdict approved|changes is required")
        if a.verdict == "changes":
            return "changes"
        if stage == "verify":
            need_check(run, s, "mutate")
        if a.accepted:
            s["accepted"] += a.accepted.splitlines()
    elif stage == "approve":
        if not a.classification:
            raise Refused("--classification safe|human is required")
        if git(wt, "rev-parse", "HEAD^{tree}") != s["tree"] or tree(wt) != s["tree"]:
            raise Refused("the commit is not exactly what was reviewed")
        if s["config"]["allow"]["pr"] and not (a.pr or "").startswith("https://"):
            raise Refused("--pr <url> is required")
        forced = risk(run, s)
        if a.classification == "safe" and forced:
            raise Refused("human review is mandatory: " + "; ".join(forced))
        s["guide"] = []
        if a.classification == "human":
            need_guide(run, s)
        s.update(pr=a.pr, classification=a.classification, reasons=forced + (a.reason or "").splitlines())
    return "done"


def cmd_stage(a):
    run = Path(a.run)
    with no_check_running(run), state_of(run) as s:
        st = s["stages"][a.stage]
        if a.action == "start":
            if waiting := [p for p in STAGES[a.stage][0] if s["stages"][p]["status"] != "done"]:
                raise Refused(f"{a.stage} needs {', '.join(waiting)} done first")
            if st["status"] == "done" or (st["status"] == "changes" and not a.user_decision):
                raise Refused(f"{a.stage} already finished; use repair, or --user-decision to review it again as is")
            if a.user_decision:
                event(s, a.stage, "decision", a.user_decision)
            s["stages"][a.stage] = {"status": "running", "started": now(), "epoch": time.time()}
        else:
            if st["status"] != "running":
                raise Refused(f"{a.stage} is not running")
            if a.action == "blocked":
                if not a.note:
                    raise Refused("--note with the exact blocker is required")
                st["status"] = "blocked"
            else:
                st["status"] = finish(a, run, s, a.stage)
                if a.stage == "build":
                    run_graph(run, s)  # the reviewers must see the new code in it
            st.update(ended=now(), note=a.note)
        event(s, a.stage, s["stages"][a.stage]["status"], a.note or "")
        result = {"stage": a.stage, "status": s["stages"][a.stage]["status"], "round": s["round"]}
    return result


# --- comments on a delivered PR ----------------------------------------------

def cmd_comments(a):
    """Collect what is pending in the PR for the judge, without names: who says it proves nothing."""
    run = Path(a.run)
    s = read_json(run / "state.json")
    if s["stages"]["approve"]["status"] != "done" or not s["pr"]:
        raise Refused("the run has no delivered PR")
    pr = github.pull(s["pr"])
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
    with state_of(run) as s:
        known = {i: c for i, c in s.get("comments", {}).items() if c["approved"] is not None}
        items, outsiders, answered, declined = [], [], 0, []
        for f in found:
            said = [m for m in f["messages"] if not m["body"].rstrip().endswith(MARK)]
            before, first = known.get(f["id"]), f["messages"][0]
            if not said or (before and {m["id"] for m in said} <= set(before["seen"])):
                answered += 1
                if before and before["fix"] and not before["approved"]:
                    declined.append({"id": f["id"], **before})
                continue
            about = {"author": first["author"], "kind": first["kind"], "url": first["url"], "path": f.get("path"), "line": f.get("line")}
            if not any(m["team"] for m in said):
                outsiders.append(about)
                continue
            people = list(dict.fromkeys(m["author"] for m in f["messages"]))
            items.append({
                "id": f["id"], "path": f.get("path"), "line": f.get("line"), "outdated": f.get("outdated", False), "hunk": f.get("hunk"),
                "messages": [{"speaker": people.index(m["author"]) + 1, "outsider": not m["team"], "text": m["body"]} for m in f["messages"]],
                "previous": before and {k: before[k] for k in ("verdict", "reason", "decision")},
            })
            known[f["id"]] = {**about, "seen": [m["id"] for m in said], "verdict": None, "approved": None}
        s["comments"], s["comments_head"] = known, pr["head"]
        event(s, "approve", "comments", f"{len(items)} pending")
        write_json(run / "comments.json", items)
        graph = run_graph(run, s)
    return {"state": "OPEN", "pending": [{"id": i["id"], **known[i["id"]]} for i in items], "answered": answered,
            "declined": declined, "outsiders": outsiders, "file": str(run / "comments.json"), "graph": graph}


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
            if v.get("to") not in (None, "spec", "build"):
                bad.append(f"{v['id']}: `to` must be spec or build")
            bad += [f"{v['id']}: evidence `{e}` is not a line of the worktree or a commit" for e in v.get("evidence") or [] if not is_evidence(wt, str(e))]
            bad += [f"{v['id']}: conflicts_with `{o}` is not a pending comment" for o in v.get("conflicts_with") or [] if o not in pending]
        if bad:
            raise Refused("verdicts.json: " + "; ".join(bad))
        for v in found:
            pending[v["id"]].update({k: v.get(k) for k in ("verdict", "reason", "evidence", "fix", "to", "reply", "conflicts_with")})
        event(s, "approve", "verdicts", ", ".join(f"{sum(v['verdict'] == k for v in found)} {k}" for k in VERDICTS if any(v["verdict"] == k for v in found)))
        return {"verdicts": [{"id": i, **c} for i, c in pending.items()]}


def cmd_decide(a):
    """The user's decision on the verdicts. Only what they approve reaches the code."""
    with state_of(a.run) as s:
        # What the user declined before can be approved now, by naming it.
        pending = {i: c for i, c in s.get("comments", {}).items() if c["approved"] is None or (c["approved"] is False and i in a.fix)}
        if not pending or not all(c["verdict"] for c in pending.values()):
            raise Refused("there are no verdicts to decide on; run `comments`, the judge and `verdicts` first")
        if unknown := sorted(set(a.fix) - set(pending)):
            raise Refused(f"not waiting for a decision: {', '.join(unknown)}")
        for i, c in pending.items():
            c.update(approved=i in a.fix, decision=a.user_decision)
        event(s, "approve", "decision", a.user_decision)
        return {"fix": a.fix, "answer_only": [i for i in pending if i not in a.fix]}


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
        if not delivered and s["round"] - s["reopened"] >= limit and not a.user_decision:
            raise Refused(f"{limit} repair rounds used; ask the user, then pass --user-decision")
        if delivered:
            comments = s.get("comments", {}).values()
            if any(c["approved"] is None for c in comments):
                raise Refused("there are comments without the user's decision; use `decide` first")
            fixes = [c for c in comments if c["approved"] and "round" not in c]
            if not fixes and not a.user_decision:
                raise Refused("the user approved no comment to fix; see `comments`, `verdicts` and `decide`")
            if a.to == "build" and any(c["to"] == "spec" for c in fixes):
                raise Refused("an approved comment changes behaviour or tests: --to spec")
            for c in fixes:
                c["round"] = s["round"] + 1
        s["round"] += 1
        if delivered:  # people asked for this: the agents' repair budget starts again
            s.update(reopened=s["round"], classification=None, reasons=[])
        names = list(STAGES)
        for n in names[names.index(a.to):]:
            s["stages"][n] = {"status": "pending"}
        event(s, a.to, "repair", a.reason + (f" — user: {a.user_decision}" if a.user_decision else ""))
        return {"round": s["round"], "limit": limit, "next": a.to}


def cmd_guide(a):
    """Check guide.json and show it on the board, for a run delivered without one."""
    with state_of(a.run) as s:
        if s["classification"] != "human":
            raise Refused("only a delivered run that needs human review has a guide")
        need_guide(Path(a.run), s)
        s["reasons"] = risk(Path(a.run), s)  # the guide says the rest better
        return {"guide": s["guide"]}


def cmd_risk(a):
    s = read_json(Path(a.run) / "state.json")
    reasons = risk(Path(a.run), s)
    return {"must_be_human": bool(reasons), "reasons": reasons}


def cmd_show(a):
    return read_json(Path(a.run) / "state.json")


def cmd_list(_):
    keys = ("ticket", "title", "repo_name", "branch", "status", "round", "pr", "classification", "worktree", "updated")
    runs = [(p, read_json(p)) for p in home().glob("runs/*/*/state.json")]
    return [{"run": str(p.parent), **{k: s[k] for k in keys}} for p, s in sorted(runs, key=lambda x: x[1]["updated"], reverse=True)]


def cmd_clean(a):
    s = read_json(Path(a.run) / "state.json")
    if Path(s["worktree"]).exists():
        git(s["repo"], "worktree", "remove", s["worktree"])  # git refuses when there is uncommitted work
    shutil.rmtree(Path(a.run) / "graph", ignore_errors=True)
    abandon(Path(a.run), s)
    return {"removed": s["worktree"], "kept": "branch and run history"}


def cmd_place(a):
    """Client and project of a repo, for the board. Kept on this machine, never in the repo."""
    if bool(a.client) != bool(a.project):
        raise Refused("--client and --project go together")
    repo, path = str(main_checkout(a.repo)), home() / "projects.json"
    home().mkdir(parents=True, exist_ok=True)
    with open(home() / ".projects.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        places = read_json(path) if path.exists() else {}
        if a.client:
            places[repo] = {"client": a.client.strip(), "project": a.project.strip()}
            write_json(path, places)
    known = sorted({(p["client"], p["project"]) for p in places.values()})
    return {"repo": repo, "place": places.get(repo), "known": [{"client": c, "project": p} for c, p in known]}


def cmd_config(a):
    repo = main_checkout(a.repo)
    config = load_config(repo)
    return {"ok": True, "graphify": upgrade_graphify(), "graph": repo_graph(repo, config)}


def text(value):
    """Free text arrives as @file: inside a shell command, `…` or $(…) from a ticket would run."""
    if not value.startswith("@"):
        raise Refused("free text must be passed as @<file>, never inside the command")
    content = Path(value[1:]).read_text().strip()
    if not content:
        raise Refused(f"{value[1:]} is empty")
    return content


def main():
    # Lets `finally` restore a mutated file when the caller times out or the session closes.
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
    c = add("place", cmd_place, run=False)
    c.add_argument("--repo", default=".")
    c.add_argument("--client")
    c.add_argument("--project")
    c = add("start", cmd_start, run=False)
    c.add_argument("--repo", default=".")
    c.add_argument("--ticket", required=True)
    c.add_argument("--url")
    c.add_argument("--restart", action="store_true")
    c = add("branch", cmd_branch)
    c.add_argument("--name", required=True)
    c = add("check", cmd_check)
    c.add_argument("kind", choices=["red", "green", "mutate"])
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
    add("comments", cmd_comments)
    add("verdicts", cmd_verdicts)
    c = add("decide", cmd_decide)
    c.add_argument("--fix", nargs="*", default=[], metavar="ID", help="comments the user approved to fix; the others only get an answer")
    c.add_argument("--user-decision", type=text, required=True, help="@file: the user's words")
    c = add("repair", cmd_repair)
    c.add_argument("--to", choices=["spec", "build"], required=True)
    c.add_argument("--reason", type=text, required=True, help="@file")
    c.add_argument("--user-decision", type=text, help="@file")
    c.add_argument("--pr-comments", action="store_true", help="reopen a delivered run to fix the PR comments the user approved, or what their own review asked for (--user-decision)")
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
