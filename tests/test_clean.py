"""What `start` does with the worktrees of merged pull requests, and what it tells a bot of Orca."""
import fcntl
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from support.base import CLI, PR, ROOT, Base

WEB_PR, DOCS_PR = "https://github.com/acme/web/pull/3", "https://github.com/acme/docs/pull/8"
FAKE_GH = """#!{python}
import json, os, pathlib, sys
tmp = pathlib.Path({tmp!r})
if (tmp / "gh-answer").exists():
    print((tmp / "gh-answer").read_text())
    sys.exit()
for path, text in json.loads((tmp / "meanwhile").read_text()).items():
    pathlib.Path(path).write_text(text)
given = dict(x.split("=", 1) for x in sys.argv if "=" in x)
says, out = json.loads((tmp / "gh-says").read_text()), {{}}
for n in range(sum(name[1:].isdecimal() and name[0] == "n" for name in given)):
    state = says.get(f"https://github.com/{{given[f'o{{n}}']}}/{{given[f'r{{n}}']}}/pull/{{given[f'n{{n}}']}}", "OPEN")
    out[f"p{{n}}"] = {{"pullRequest": {{"state": state}}}}
print(json.dumps({{"data": out}}))
"""
FAKE_ORCA = """#!{python}
import json, os, pathlib, subprocess, sys
tmp = pathlib.Path({tmp!r})
if (tmp / "orca-closed").exists():
    sys.exit(1)
if sys.argv[1:3] == ["bot", "chats"]:
    home = {{"Engineer": "home-1", "Reviewer": "home-2"}}.get(sys.argv[4])
    print(json.dumps({{"ok": bool(home), "result": {{"chats": [{{"id": "old", "home": False}}, {{"id": home, "home": True, "closed": False}}]}}}}))
    sys.exit()
with open(tmp / "sent", "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if (tmp / "while-sending").exists():
    command = (tmp / "while-sending").read_text()
    (tmp / "while-sending").unlink()
    subprocess.run(command, shell=True, timeout=15)
print(json.dumps({{"ok": True, "result": {{}}}}))
"""
CLOCK = """import re, runpy, subprocess, sys
wait = subprocess.Popen.wait
def at_once(p, timeout=None):
    takes = re.search(r"takes=([0-9]+)", p.args) if isinstance(p.args, str) else None
    if takes and timeout is not None and int(takes[1]) > timeout:
        raise subprocess.TimeoutExpired(p.args, timeout)
    return wait(p, timeout)
subprocess.Popen.wait = at_once
sys.path.insert(0, {scripts!r})
runpy.run_path({cli!r}, run_name="__main__")
"""  # konstruct, where a shell command with `takes=301` lasts 301 seconds without anybody waiting for them


class CleanBase(Base):
    """SHOP-1 is delivered and its worktree is still there. GitHub says every pull request is open until `merged`."""

    def setUp(self):
        super().setUp()
        for name, script in (("gh", FAKE_GH), ("orca", FAKE_ORCA)):
            self.tool(name, script.format(python=sys.executable, tmp=str(self.tmp)))
        self.github()
        self.while_github_answers({})
        self.intake()
        self.state = self.deliver(self.run_dir, PR)

    def github(self, **states):
        """What GitHub says of each pull request, by the name of its repo."""
        urls = {"shop": PR, "web": WEB_PR, "docs": DOCS_PR}
        (self.tmp / "gh-says").write_text(json.dumps({urls[name]: state for name, state in states.items()}))

    def while_github_answers(self, files):
        (self.tmp / "meanwhile").write_text(json.dumps({str(path): json.dumps(data) for path, data in files.items()}))

    def deliver(self, run, pr, **over):
        state = json.loads((run / "state.json").read_text())
        state.update(status="done", pr=pr, classification="safe", stages={name: {"status": "done"} for name in state["stages"]}, **over)
        (run / "state.json").write_text(json.dumps(state))
        return state

    def repo_with_run(self, name, ticket, pr):
        """Another repo with its own delivered run. Returns the repo, the run and the worktree."""
        repo = self.tmp / name
        self.git("clone", "-q", str(self.repo), str(repo))
        self.contract(repo)
        started = self.k("start", "--repo", repo, "--ticket", ticket)
        run, wt = Path(started["run"]), Path(started["state"]["worktree"])
        self.git("switch", "-qc", f"feat/{name}", cwd=wt)
        self.deliver(run, pr, branch=f"feat/{name}")
        return repo, run, wt

    def contract(self, repo, teardown=None, /, **over):
        config = {**self.config, "worktree": {**self.config["worktree"], "teardown": teardown}, **over}
        (repo / ".konstruct/config.json").write_text(json.dumps(config))
        self.accept(repo)

    def other_run(self, name, **over):
        """The same ticket in another repo, where the agents work. Returns its state.json."""
        state = {**self.state, "repo": str(self.tmp / name), "repo_name": name, "pr": None, "worktree": "/gone", "status": "running", "updated": "2020-01-01T00:00:00+00:00", **over}
        path = self.run_dir.parent.parent / f"{name}-1" / state["ticket"] / "state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state))
        return path

    def begin(self, *args):
        """Somebody starts other work: a new run the first time, and the same one after that."""
        return self.k("start", *(args or ("--ticket", "NEXT-1")))

    def while_it_goes(self, *args, graphify=None):
        """Another session is already deleting the worktree of SHOP-1 when somebody starts this. What `start` answers to each one.

        `graphify` takes its place for the second one, and says with the file `waiting` that the worktree can go."""
        going, go, waiting = (self.tmp / name for name in ("going", "go", "waiting"))
        self.contract(self.repo, f"touch {going}; while [ ! -e {go} ]; do sleep .05; done")

        def start(*args):
            p = subprocess.Popen([sys.executable, str(CLI), "start", *map(str, args)], cwd=self.repo, env=self.env, stdout=subprocess.PIPE, text=True)
            self.addCleanup(p.kill)
            return p

        def wait(what):
            end = time.monotonic() + 15
            while not what() and time.monotonic() < end:
                time.sleep(.02)

        first = start("--ticket", "NEXT-1")
        wait(going.exists)
        self.assertTrue(going.exists(), "nobody is deleting it")
        if graphify:
            self.tool("graphify", graphify.format(waiting=waiting, wt=self.wt))
        second = start(*args)
        wait(lambda: waiting.exists() or second.poll() is not None)
        go.touch()
        return [json.loads(p.communicate(timeout=60)[0]) for p in (first, second)]

    def why(self, started, wt=None):
        """The reason `start` gives for a worktree that stays, or None."""
        return next((x["why"] for x in started.get("not_cleaned") or [] if x["worktree"] == str(wt or self.wt)), None)

    def sweep(self, *args):
        """Whether the worktree of SHOP-1 is still there after `start`, and why."""
        started = self.begin(*args)
        return self.wt.exists(), self.why(started)

    def assertStays(self, words, *args):
        exists, why = self.sweep(*args)
        self.assertTrue(exists, "the worktree is gone")
        self.assertIn(words, why or "it does not say why it stays")

    def assertSaysItIsNotSound(self, why):
        """Its teardown ran, in full or in part: whoever uses the worktree next has to prepare it again."""
        self.assertIn("database may be gone", why, "it looks sound and it is not")
        self.assertIn("worktree.setup", why)
        self.assertIn("session of its repo", why, "from this session, the setup would prepare the database of another project")

    def told(self):
        sent = self.tmp / "sent"
        return sent.read_text().splitlines() if sent.exists() else []


class Goes(CleanBase):
    def both_go(self, *args):
        """Two repos, each with a delivered run whose pull request is merged."""
        web, web_run, web_wt = self.repo_with_run("web", "WEB-1", WEB_PR)
        for repo in self.repo, web:
            self.contract(repo, f"echo {repo.name} $PWD >> {self.tmp}/torn")
        self.assertEqual((self.begin(*args).get("not_cleaned") or [], self.wt.exists(), web_wt.exists()), ([], True, True))  # both are open
        kept = {run: [(run / name).read_text() for name in ("state.json", *extra)] for run, extra in ((self.run_dir, ["brief.md"]), (web_run, []))}
        self.github(shop="MERGED", web="MERGED")
        started = self.begin(*args)
        self.assertEqual((self.wt.exists(), web_wt.exists()), (False, False), "worktrees of merged pull requests are still there")
        self.assertEqual(sorted((self.tmp / "torn").read_text().splitlines()), [f"shop {self.wt}", f"web {web_wt}"])
        self.assertEqual(started["not_cleaned"], [])
        self.assertIn("feat/fee", self.git("branch"))
        self.assertIn("feat/web", self.git("branch", cwd=web))
        self.assertEqual(kept, {run: [(run / name).read_text() for name in ("state.json", *extra)] for run, extra in ((self.run_dir, ["brief.md"]), (web_run, []))})
        return started

    def test_when_a_run_begins_in_any_repo(self):
        self.assertEqual(self.both_go("--ticket", "NEXT-1")["state"]["ticket"], "NEXT-1")

    def test_when_a_fix_begins(self):
        """Also the worktree of the ticket it names: there is nothing left to fix in a merged pull request."""
        started = self.both_go("--ticket", "SHOP-1", "--fix")
        self.assertEqual(started["mode"], "resume")
        self.assertTrue(started["graph"] is None or Path(started["graph"]).exists(), "it names a graph that is gone")

    def test_only_if_it_was_merged(self):
        for state in "OPEN", "CLOSED":
            self.github(shop=state)
            self.assertEqual(self.sweep(), (True, None))
        self.github(shop="MERGED")
        self.assertEqual(self.sweep(), (False, None))

    def test_each_teardown_without_the_variables_of_the_session(self):
        """The session belongs to another project: with its DATABASE_URL, the teardown would drop the database of that one."""
        web = self.repo_with_run("web", "WEB-1", WEB_PR)[0]
        for repo in self.repo, web:
            self.contract(repo, f"env > {self.tmp}/env-{repo.name}")
        seen = lambda name: dict(line.split("=", 1) for line in (self.tmp / f"env-{name}").read_text().splitlines() if "=" in line)
        theirs = dict.fromkeys(("DATABASE_URL", "PGHOST", "AWS_PROFILE", "COMPOSE_PROJECT_NAME", "ANY_OTHER"), "of-the-session")
        needed = {name: self.env.get(name, "x") for name in ("HOME", "USER", "LOGNAME", "SHELL", "LANG", "KONSTRUCT_HOME", "SSH_AUTH_SOCK")}
        self.env.update(theirs, **needed, TMPDIR=str(self.tmp))
        self.github(shop="MERGED", web="MERGED")
        self.assertEqual(self.begin()["not_cleaned"], [])
        for name in "shop", "web":
            self.assertEqual(theirs.keys() & seen(name).keys(), set(), f"the teardown of {name} got the variables of the session")
            self.assertEqual({**needed, "TMPDIR": str(self.tmp)}.items() - seen(name).items(), set())  # what any program needs
            self.assertIn(f"{self.tmp}/tools", seen(name)["PATH"].split(":"))

    def test_no_teardown_runs_a_program_of_another_project(self):
        """`bin/rails` loads the app of its own folder wherever it is executed, and a session may have that folder in its PATH."""
        web = self.repo_with_run("web", "WEB-1", WEB_PR)[0]
        docs_wt = self.repo_with_run("docs", "DOCS-1", DOCS_PR)[2]
        (self.tmp / "link").symlink_to(self.repo)

        def program(folder, name="drop"):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(f'#!/bin/sh\necho "$0" >> {self.tmp}/ran\n')
            (folder / name).chmod(0o755)
            return str(folder)

        # The project of this session, also through a link; the main checkout of web, whose database is not the one of the worktree; and the worktree of somebody else.
        projects = [program(folder) for folder in (self.repo / "bin", self.tmp / "link/bin", self.repo / "node_modules/.bin", web / "bin", docs_wt / "bin")]
        # Worktrees that konstruct did not make, as Orca does: of a repo with runs, where this session is, and of one that konstruct never saw.
        strange, unused = self.other_repo("strange"), self.other_repo("unused")
        for repo in self.repo, strange:
            self.git("worktree", "add", "-q", "--detach", str(self.tmp / f"orca/{repo.name}-x"), cwd=repo)
            projects.append(program(self.tmp / f"orca/{repo.name}-x/bin"))
        (unused / ".konstruct").mkdir()  # its contract is there, and nobody has run a ticket
        self.contract(unused)
        projects.append(program(unused / "bin"))
        # The machine: a folder next to shop, a tool that is a clone, like Homebrew, and the home of the user, where konstruct keeps its runs.
        machine = [program(self.tmp / "tools"), program(self.tmp / "shop-tools/bin", "helper"), program(self.tmp / "brew/bin", "brewed"), program(self.tmp / "user/.local/bin", "own")]
        self.git("init", "-q", cwd=self.tmp / "brew")
        (self.tmp / "user/.konstruct/runs").mkdir(parents=True)
        closed = program(self.tmp / "closed/x/bin", "nothing")  # it cannot be read, and that stops nobody
        self.addCleanup((self.tmp / "closed").chmod, 0o755)
        (self.tmp / "closed").chmod(0)
        self.env["PATH"] = ":".join([*projects, closed, *machine[1:], self.env["PATH"]])
        self.contract(web, "drop; helper; brewed; own")
        self.github(web="MERGED")
        self.assertEqual(self.begin("--repo", self.tmp / "orca/shop-x", "--ticket", "NEXT-1")["not_cleaned"], [])
        ran = [f"{folder}/{name}" for folder, name in zip(machine, ("drop", "helper", "brewed", "own"))]
        self.assertEqual((self.tmp / "ran").read_text().splitlines(), ran, "the teardown of web ran a program of a project")

    def adopt(self, url=PR):
        """This run becomes an adopted pull request that was given no name, and maybe the address of its ticket."""
        self.run_dir = self.run_dir.rename(self.run_dir.with_name("PR-7"))
        self.state.update(ticket="PR-7", url=url, adopted=True)
        self.artifact("state.json", self.state)

    def test_another_pull_request_with_its_number_does_not_stop_it(self):
        self.adopt()
        config = self.state["config"]
        services = [{"name": "api", "run": "x", "url": "http://localhost:1"}, {"name": "docs", "repo": "../docs", "run": "x", "url": "http://localhost:2"}]
        self.other_run("api", url="https://github.com/acme/api/pull/7", pr="https://github.com/acme/api/pull/7",
                       config={**config, "qa": {"enabled": True, "services": services}, "companions": [{"repo": "../docs", "when": ["*"]}]})
        self.other_run("old", url="https://github.com/acme/old/pull/7", pr="https://github.com/acme/old/pull/7",
                       config={k: v for k, v in config.items() if k not in ("qa", "companions")})  # a contract from before they existed
        self.other_run("tracker", url="https://example.com/PR-7", adopted=False)  # a ticket with that very name
        self.github(shop="MERGED")
        self.assertEqual(self.sweep(), (False, None))

    def test_a_ticket_with_the_name_of_another_pull_request_is_not_stopped(self):
        self.adopt(url="https://example.com/PR-7")
        self.state["adopted"] = False
        self.artifact("state.json", self.state)
        api = "https://github.com/acme/api/pull/7"
        self.other_run("api", url=api, pr=api, adopted=True)
        self.github(shop="MERGED")
        self.assertEqual(self.sweep(), (False, None))


class Stays(CleanBase):
    adopt = Goes.adopt

    def setUp(self):
        super().setUp()
        self.github(shop="MERGED")

    def test_work_that_would_be_lost(self):
        (self.wt / "calc.py").write_text("mine")
        [left] = self.begin().get("not_cleaned") or [{"why": "it does not say why it stays"}]
        self.assertIn("uncommitted work", left["why"])
        self.assertEqual((left["ticket"], left["repo_name"], left["worktree"]), ("SHOP-1", "shop", str(self.wt)))
        self.assertEqual((self.wt / "calc.py").read_text(), "mine")
        self.git("checkout", "-q", "--detach", cwd=self.wt)
        self.commit()  # only the worktree has it
        self.artifact("state.json", {**self.state, "adopted": True})
        self.assertStays("was not pushed")

    def test_the_user_is_told(self):
        """`start` only answers the coordinator: its instructions must name what it brings."""
        line = (ROOT / "skills/run/references/line.md").read_text()
        for skill in "run", "fix":
            for brings in "`not_cleaned`", "`merged_not_checked`":
                self.assertIn(brings, (ROOT / f"skills/{skill}/SKILL.md").read_text() + line, f"/konstruct:{skill} does not say what stayed")

    def test_while_a_check_uses_it(self):
        for name in ".check.lock", ".qa.lock":
            with self.subTest(name), open(self.run_dir / name, "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.assertStays("still running")
                self.k("clean", refused="still running")
        self.assertEqual(self.sweep(), (False, None))

    def test_while_another_repo_of_its_ticket_is_not_finished(self):
        self.artifact("state.json", {**self.state, "status": "running"})
        self.assertEqual(self.sweep(), (True, None))  # its own correction: nobody wants to delete it
        self.artifact("state.json", self.state)
        for status in "running", "blocked":
            with self.subTest(status):
                self.other_run("web", status=status)
                self.assertStays("web")
        self.other_run("web", status="done")
        self.assertEqual(self.sweep(), (False, None))

    def test_while_a_delivered_run_of_its_ticket_works(self):
        """It says so at once instead of waiting: whoever cleans holds the locks of several runs."""
        web = self.other_run("web", status="done")
        for name in ".check.lock", ".qa.lock":
            with self.subTest(name), open(web.with_name(name), "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.assertStays("web")
        with self.subTest("it begins while GitHub answers"):
            self.while_github_answers({web: {**json.loads(web.read_text()), "status": "running"}})
            self.assertStays("web")

    def test_if_the_work_that_begins_needs_it(self):
        """The same ticket starts in another repo, whose tests read this worktree."""
        web = self.tmp / "web"
        self.git("clone", "-q", str(self.repo), str(web))
        self.contract(web)
        self.assertStays("web", "--repo", web, "--ticket", "SHOP-1")

    def test_if_that_work_begins_while_it_goes(self):
        """Its teardown takes a while, and what the new run was given must still be there afterwards."""
        web = self.tmp / "web"
        self.git("clone", "-q", str(self.repo), str(web))
        self.contract(web, companions=[{"repo": "../shop", "when": ["*"]}])
        cleans, begins = self.while_it_goes("--repo", web, "--ticket", "SHOP-1")
        self.assertEqual((cleans["mode"], begins["mode"]), ("new", "new"))
        [shop] = begins["companions"]
        self.assertTrue(Path(shop["path"]).exists(), "the new run was given a worktree that is gone")
        self.assertTrue(self.wt.exists(), "the worktree is gone")
        self.assertIn("web", self.why(cleans) or "it does not say why it stays")
        self.assertSaysItsTeardownRan(self.why(cleans))
        self.assertIn("cleanup", self.why(begins) or "it does not say why it stays")  # no check is running

    def assertSaysItsTeardownRan(self, why):
        self.assertIn("teardown already ran", why)
        self.assertSaysItIsNotSound(why)

    def test_if_git_does_not_remove_it(self):
        self.git("worktree", "lock", str(self.wt))
        why = self.why(self.begin())
        self.assertIn("locked", why)
        self.assertNotIn("teardown", why)  # there is none
        self.contract(self.repo, "true")
        why = self.why(self.begin())
        self.assertIn("locked", why)
        self.assertSaysItsTeardownRan(why)

    def test_a_commit_made_while_its_teardown_runs(self):
        self.git("checkout", "-q", "--detach", cwd=self.wt)
        self.artifact("state.json", {**self.state, "adopted": True})
        self.contract(self.repo, "git -c user.name=t -c user.email=t@example.com -c commit.gpgsign=false commit -q --allow-empty -m mine")
        self.assertStays("was not pushed")  # no branch has it: it would go with the worktree
        self.assertEqual(self.git("log", "-1", "--format=%s", cwd=self.wt), "mine")

    def assertNoTeardown(self):
        self.assertFalse((self.tmp / "torn").exists(), "the teardown ran in a folder that is not the worktree of its run")

    def test_if_its_folder_is_now_of_another_run(self):
        """Two repos with the same `worktree.root`: the folder only has the name of the ticket, and the worktree of shop was already deleted."""
        self.k("clean")
        self.config["worktree"]["root"] = str(self.wt.parent)
        self.assertEqual(self.repo_with_run("web", "SHOP-1", WEB_PR)[2], self.wt)
        self.contract(self.repo, f"pwd >> {self.tmp}/torn")
        found = self.sweep()
        self.assertNoTeardown()
        self.assertEqual(found, (True, None))  # shop has none left: there is nothing to say of it
        self.assertIsNone(self.k("clean")["removed"])  # nor by hand
        self.assertNoTeardown()
        self.assertTrue(self.wt.exists())
        self.github(shop="MERGED", web="MERGED")
        self.assertEqual(self.sweep(), (False, None))  # with its own run it goes
        self.assertNoTeardown()

    def test_if_its_git_is_gone(self):
        """Somebody closed a session that was deleting it. Inside another repo, git answers for that one instead of failing."""
        self.github()
        web_wt = self.repo_with_run("web", "WEB-1", WEB_PR)[2]
        self.contract(self.repo, f"pwd >> {self.tmp}/torn")
        self.github(shop="MERGED", web="MERGED")
        (self.wt / ".git").unlink()
        for place in "in no repo", "inside another repo":
            with self.subTest(place):
                exists, why = self.sweep()
                self.assertNoTeardown()
                self.assertTrue(exists)
                self.assertTrue(why, "it does not say why it stays")
                self.assertFalse(web_wt.exists(), "it stopped the others")
            self.git("init", "-q", cwd=self.tmp)
            (self.tmp / ".git/info").mkdir(exist_ok=True)
            (self.tmp / ".git/info/exclude").write_text("*\n")

    def test_if_a_restarted_run_works_in_it(self):
        self.k("clean")
        self.k("start", "--ticket", "SHOP-1", "--restart")  # the delivered one is history, and the new one has its worktree
        (self.wt / "calc.py").write_text("mine")
        web = self.repo_with_run("web", "WEB-1", WEB_PR)[2]
        self.github(shop="MERGED", web="MERGED")
        self.assertEqual(self.sweep(), (True, None))
        self.assertEqual(((self.wt / "calc.py").read_text(), web.exists()), ("mine", False), "nothing was cleaned")

    def test_if_a_correction_begins_while_github_answers(self):
        (self.tmp / "home/notify.json").write_text('{"bot": "Engineer"}')
        for change in {"status": "running"}, {"pr": "https://github.com/acme/shop/pull/9"}:
            with self.subTest(change):
                self.artifact("state.json", self.state)
                self.while_github_answers({self.run_dir / "state.json": {**self.state, **change}})
                self.assertEqual((*self.sweep(), self.told()), (True, None, []))
                self.assertEqual(json.loads((self.run_dir / "state.json").read_text()), {**self.state, **change})
        self.while_github_answers({})
        self.artifact("state.json", self.state)
        self.assertEqual((*self.sweep(), len(self.told())), (False, None, 1))

    def test_no_run_of_its_ticket_begins_while_it_goes(self):
        web = self.other_run("web", status="done", worktree=str(self.tmp))
        answer, why = self.tmp / "answer", self.text("x")
        self.contract(self.repo, f"{sys.executable} {CLI} repair --run {web.parent} --pr-comments --reason {why} --user-decision {why} > {answer} || true")
        self.assertEqual(self.sweep(), (False, None))
        self.assertEqual(json.loads(web.read_text())["status"], "done")
        self.assertIn("still running", json.loads(answer.read_text())["refused"])

    def test_if_a_pull_request_works_with_it(self):
        api, config = "https://github.com/acme/api/pull/7", self.state["config"]
        self.other_run("api", url=api, pr=api, adopted=True)  # filed under the name of the ticket
        self.assertStays("api")
        (self.run_dir.parent.parent / "api-1/SHOP-1/state.json").unlink()
        self.adopt(url="https://example.com/1")
        service = {"name": "shop", "repo": "../shop/web", "run": "x", "url": "http://localhost:1"}
        for name, over in {
            "the same ticket": {"url": "https://example.com/1"},
            "its browser tests use this repo": {"config": {**config, "qa": {"enabled": True, "services": [service]}}},
            "it needs this repo": {"config": {**config, "companions": [{"repo": "../shop", "when": ["*"]}]}},
        }.items():
            with self.subTest(name):
                self.other_run("api", **{"url": api, "pr": api, **over})
                self.assertStays("api")


class GoesOn(CleanBase):
    """Whatever happens with the old worktrees, the work that was asked for begins."""

    def test_one_that_fails_does_not_stop_the_others(self):
        web, _, web_wt = self.repo_with_run("web", "WEB-1", WEB_PR)
        docs_wt = self.repo_with_run("docs", "DOCS-1", DOCS_PR)[2]
        self.contract(self.repo, "echo no server; exit 3")
        (web / ".konstruct/config.json").write_text("{}")  # nothing expects this
        self.accept(web)
        for name, text in {"broken": "{", "empty": "{}", "list": "[]", "null": '{"status": "done", "pr": null, "worktree": null}'}.items():
            path = self.tmp / "home/runs" / name / "X-1/state.json"
            path.parent.mkdir(parents=True)
            path.write_text(text)
        self.github(shop="MERGED", web="MERGED", docs="MERGED")
        started = self.begin()
        self.assertEqual((started["mode"], started["state"]["ticket"]), ("new", "NEXT-1"))
        self.assertEqual((self.wt.exists(), web_wt.exists(), docs_wt.exists()), (True, True, False), "the one without problems must go, and only that one")
        self.assertIn("no server", self.why(started) or "it does not say why it stays")
        self.assertSaysItIsNotSound(self.why(started))  # what it did before failing is done
        self.assertTrue(self.why(started, web_wt), "it does not say why it stays")

    def test_one_that_cannot_be_read_does_not_stop_the_others(self):
        """Python 3.14 stopped raising for this one: without an answer nobody would know that it stays."""
        web_wt, docs_wt = self.repo_with_run("web", "WEB-1", WEB_PR)[2], self.repo_with_run("docs", "DOCS-1", DOCS_PR)[2]
        self.github(shop="MERGED", web="MERGED", docs="MERGED")
        self.addCleanup(web_wt.parent.chmod, 0o755)
        web_wt.parent.chmod(0)
        started = self.begin()
        web_wt.parent.chmod(0o755)
        self.assertEqual((self.wt.exists(), web_wt.exists(), docs_wt.exists()), (False, True, False), "one that cannot be read stopped the others")
        self.assertTrue(self.why(started, web_wt), "nobody knows that the one that cannot be read stays")

    def test_a_fix_begins_while_another_session_deletes_its_worktree(self):
        """Its graph is being built when the worktree goes: the answer is the one of a worktree that was already clean."""
        self.github(shop="MERGED")
        cleans, begins = self.while_it_goes("--ticket", "SHOP-1", "--fix", graphify="""#!/bin/sh
[ "$1" = --version ] && echo graphify 9.9 && exit
touch {waiting}
n=0; while [ -e {wt} ] && [ $n -lt 100 ]; do sleep .1; n=$((n+1)); done
cd {wt} && mkdir -p "$GRAPHIFY_OUT" && ls *.py > "$GRAPHIFY_OUT/graph.json"
""")
        self.assertEqual(cleans["mode"], "new")
        self.assertNotIn("refused", begins, "the cleanup of another session stopped the work")
        self.assertEqual(begins["mode"], "resume")
        self.assertTrue(begins["graph"] is None or Path(begins["graph"]).exists(), "it names a graph that is gone")

    def limit(self, run, seconds):
        """`limits.command_timeout` of a delivered run."""
        state = json.loads((run / "state.json").read_text())
        state["config"]["limits"]["command_timeout"] = seconds
        (run / "state.json").write_text(json.dumps(state))

    def test_a_teardown_that_hangs_holds_it_back_five_minutes_at_most(self):
        web, web_run, web_wt = self.repo_with_run("web", "WEB-1", WEB_PR)
        self.github(shop="MERGED")
        with self.subTest("a repo that waits less"):
            self.limit(self.run_dir, 1)
            self.contract(self.repo, "sleep 60")
            exists, why = self.sweep()
            self.assertTrue(exists)
            self.assertRegex(why, r"\b1 s\b")
            self.assertSaysItIsNotSound(why)
            by_hand = self.k("clean", refused="1 s")["refused"]
            for reason in why, by_hand:
                self.assertNotIn("clean --run", reason, "it sends them to do again what cannot work")  # it would have the same second
        with self.subTest("one that ends with 124 by itself, in a repo without a limit"):
            self.limit(self.run_dir, 0)
            self.contract(self.repo, "exit 124")
            self.k("clean", refused="ended with 124")
        clock = self.tmp / "clock.py"
        clock.write_text(CLOCK.format(scripts=str(CLI.parent), cli=str(CLI)))
        with mock.patch("support.base.CLI", clock):
            for run, repo, seconds in (self.run_dir, self.repo, 301), (web_run, web, 299):
                self.limit(run, 1800)
                self.contract(repo, f"true # takes={seconds}")
            self.github(shop="MERGED", web="MERGED")
            started = self.begin("--ticket", "OTHER-1")
            self.assertEqual(started["mode"], "new")
            self.assertEqual((self.wt.exists(), web_wt.exists()), (True, False), "the work waited more than five minutes for a teardown, or less")
            for words in "300 s", "clean --run", str(self.run_dir):  # what happened, and the way out
                self.assertIn(words, self.why(started))
            self.assertSaysItIsNotSound(self.why(started))
            self.k("clean")  # by hand it has the time that its repo gives
        self.assertFalse(self.wt.exists())

    def test_the_work_begins_while_another_session_deletes_a_worktree_it_would_read(self):
        """Its folder is still there, but git no longer knows it: the code is in the main checkout, as when it is gone."""
        web = self.tmp / "web"
        self.git("clone", "-q", str(self.repo), str(web))
        self.contract(web, companions=[{"repo": "../shop", "when": ["*"], "provides": "calc.py"}])
        (self.wt / ".git").unlink()
        with open(self.run_dir / ".check.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for mode in "new", "resume":
                started = self.begin("--repo", web, "--ticket", "SHOP-1")
                self.assertEqual(started["mode"], mode)
                [shop] = started["companions"]
                self.assertEqual((shop["path"], shop["own"], shop["at"], shop["contract"]), (str(self.repo), False, "main", str(self.repo / "calc.py")))

    def test_without_github_nothing_is_deleted(self):
        answer = self.tmp / "gh-answer"
        self.github(shop="MERGED")
        for name, text in {"no JSON": "<html>", "nothing": "{}", "no data": '{"data": null}', "it cannot see it": '{"data": {"p0": null}}'}.items():
            with self.subTest(name):
                answer.write_text(text)
                self.assertTrue(self.sweep()[0])
        working = (self.tmp / "tools/gh").read_text()
        self.tool("gh", "#!/bin/sh\necho error connecting to api.github.com >&2\nexit 1\n")
        for args in ("--ticket", "NEXT-1"), ("--ticket", "SHOP-1", "--fix"):
            started = self.begin(*args)
            self.assertIn("github.com: network", started["merged_not_checked"] or "it does not say that it could not look")
            self.assertEqual((self.wt.exists(), started["not_cleaned"]), (True, []))  # nobody knows if it was merged
        answer.unlink()
        self.tool("gh", working)
        started = self.begin()
        self.assertEqual((self.wt.exists(), started["not_cleaned"], started["merged_not_checked"]), (False, [], None), "GitHub answers again: it is cleaned now")

    def test_a_failure_that_nobody_expects_is_told(self):
        broken = self.tmp / "broken.py"
        broken.write_text(f"import runpy, sys\nsys.path.insert(0, {str(CLI.parent)!r})\nimport github\ngithub.pending = lambda urls: 1 / 0\nrunpy.run_path({str(CLI)!r}, run_name='__main__')\n")
        with mock.patch("support.base.CLI", broken):
            started = self.begin()
        self.assertEqual((started["mode"], started["not_cleaned"]), ("new", []))
        self.assertIn("ZeroDivisionError", started["merged_not_checked"] or "it does not say that it failed")


class ByHand(CleanBase):
    """`clean --run`: where konstruct sends whoever has a worktree that stayed, in the session of any project."""

    def setUp(self):
        super().setUp()
        self.web, self.web_run, self.web_wt = self.repo_with_run("web", "WEB-1", WEB_PR)

    def dropped(self, teardown):
        """What the teardown of each repo wrote in `ran`, with both worktrees cleaned from the session of shop."""
        for repo, run, wt in (self.repo, self.run_dir, self.wt), (self.web, self.web_run, self.web_wt):
            self.contract(repo, teardown.format(name=repo.name, ran=self.tmp / "ran"))
            self.run_dir = run
            self.assertEqual(self.k("clean")["removed"], str(wt))
        return (self.tmp / "ran").read_text().split()

    def test_the_teardown_does_not_get_the_variables_of_the_session(self):
        """As Rails does, it prefers DATABASE_URL to the name in its own files."""
        self.env["DATABASE_URL"] = "of-the-session"
        self.assertEqual(self.dropped('test -d "$HOME" && echo "${{DATABASE_URL:-{name}}}" >> {ran}'), ["shop", "web"],
                         "by hand, the teardown worked on the database of the session")

    def test_the_teardown_does_not_run_the_program_of_a_project(self):
        """Not even the one of its own main checkout, whose database is not the one of the worktree."""
        for folder, says in (self.repo / "bin", "shop"), (self.web / "bin", "web"), (self.tmp / "tools", "machine"):
            folder.mkdir(exist_ok=True)
            (folder / "drop").write_text(f"#!/bin/sh\necho {says} >> {self.tmp}/ran\n")
            (folder / "drop").chmod(0o755)
        self.env["PATH"] = f"{self.repo}/bin:{self.web}/bin:{self.env['PATH']}"
        self.assertEqual(self.dropped("drop"), ["machine", "machine"], "by hand, the teardown ran the program of a project")


class Asks(CleanBase):
    def test_no_server_gets_the_key_of_another_one(self):
        """`gh` sends these two to any GitHub Enterprise, and the pull request may be of another client than the session."""
        keys = "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"
        web_wt = self.repo_with_run("web", "WEB-1", "https://git.other.example/acme/web/pull/3")[2]
        self.tool("gh", f"""#!{sys.executable}
import json, os, sys
host = sys.argv[sys.argv.index("--hostname") + 1]
with open({str(self.tmp / "asked")!r}, "a") as f:
    f.write(json.dumps([host, sorted(os.environ.keys() & {{*{keys!r}, "GH_TOKEN"}})]) + "\\n")
if not any("p0:repository" in x for x in sys.argv):
    sys.exit("boom")
print(json.dumps({{"data": {{f"p{{n}}": {{"pullRequest": {{"state": "MERGED"}}}} for n in range(9)}}}}))
""")
        asked = lambda: [json.loads(line) for line in (self.tmp / "asked").read_text().splitlines()]
        self.env.update(dict.fromkeys((*keys, "GH_TOKEN"), "of-this-client"))
        self.begin()
        self.assertEqual(sorted(asked()), [["git.other.example", ["GH_TOKEN"]], ["github.com", ["GH_TOKEN"]]], "a server got a key that is not its own")
        self.assertFalse(web_wt.exists())
        (self.tmp / "asked").write_text("")
        self.k("comments", refused="cannot read")  # the pull request that somebody asked for, with everything the session has
        self.assertEqual(asked(), [["github.com", sorted([*keys, "GH_TOKEN"])]])


class Tells(CleanBase):
    def setUp(self):
        super().setUp()
        (self.tmp / "home/notify.json").write_text('{"bot": "Engineer"}')  # as the last version left it

    def notices(self, chat="home-1"):
        """The pull requests that a chat was told about."""
        return [pr for line in self.told() for pr in (PR, WEB_PR) if line.startswith(f"agent send orca_session_id:{chat} ") and f"{pr} " in line]

    def test_each_worktree_once(self):
        self.repo_with_run("web", "WEB-1", WEB_PR)
        self.assertEqual((*self.sweep(), self.told()), (True, None, []))  # not merged yet
        self.github(shop="MERGED", web="MERGED")
        self.begin()
        self.assertEqual(sorted(self.notices()), [PR, WEB_PR], "one message for each worktree")
        [told] = [line for line in self.told() if PR in line]
        for part in ("SHOP-1", str(self.wt), "no autoriza nada"):
            self.assertIn(part, told)
        self.assertNotIn("board", told)
        self.begin()
        self.assertEqual(len(self.told()), 2)

    def test_the_notice_waits_for_orca(self):
        (self.tmp / "orca-closed").touch()
        self.github(shop="MERGED")
        self.assertEqual((*self.sweep(), self.told()), (False, None, []))
        self.other_run("web")  # there is no worktree left to protect: only the notice waits
        (self.tmp / "orca-closed").unlink()
        self.begin()
        self.assertEqual(self.notices(), [PR])
        self.begin()
        self.assertEqual(self.notices(), [PR])

    def test_a_setting_that_cannot_be_read_does_not_stop_the_cleanup(self):
        setting = self.tmp / "home/notify.json"
        setting.unlink()
        setting.mkdir()
        self.github(shop="MERGED")
        self.assertEqual((*self.sweep(), self.told()), (False, None, []))

    def test_a_notice_that_the_last_version_left_waiting(self):
        self.k("clean")
        (self.run_dir / "notice.json").write_text("{}")
        self.github(shop="MERGED")
        self.begin()
        self.assertEqual(self.notices(), [PR])

    def test_two_sessions_at_once(self):
        """Another one starts while the worktree goes, and one more while the bot is told."""
        start = lambda n: f"{sys.executable} {CLI} start --repo {self.repo} --ticket OTHER-{n} > {self.tmp}/answer-{n}"
        self.contract(self.repo, f"mkdir {self.tmp}/torn && {start(1)}")  # a second teardown would fail
        (self.tmp / "while-sending").write_text(start(2))
        self.github(shop="MERGED")
        self.assertEqual((*self.sweep(), self.notices()), (False, None, [PR]))
        self.assertEqual([json.loads((self.tmp / f"answer-{n}").read_text())["mode"] for n in (1, 2)], ["new", "new"])
        self.begin()
        self.assertEqual(self.notices(), [PR])

    def test_the_bot_can_be_changed_or_turned_off(self):
        saved = lambda: json.loads((self.tmp / "home/notify.json").read_text())
        self.k("notify", "Nobody", refused="Nobody")
        (self.tmp / "orca-closed").touch()
        self.k("notify", "Reviewer", refused="Reviewer")
        (self.tmp / "orca-closed").unlink()
        self.assertEqual(saved(), {"bot": "Engineer"})
        self.assertEqual(self.k("notify", "Reviewer"), {"bot": "Reviewer"})
        self.github(shop="MERGED")
        self.begin()
        self.assertEqual((self.notices("home-2"), self.notices()), ([PR], []))
        self.assertEqual(self.k("notify", "off"), {"bot": None})
        web_wt = self.repo_with_run("web", "WEB-1", WEB_PR)[2]
        self.github(shop="MERGED", web="MERGED")
        self.begin()
        self.assertEqual((web_wt.exists(), len(self.told())), (False, 1))
        self.assertEqual(self.k("notify", "off"), {"bot": None})  # it already was

    def test_a_skill_offers_it(self):
        """Nobody would find a command of the script by themselves."""
        self.assertIn("konstruct.py\" notify", "".join(p.read_text() for p in (ROOT / "skills").rglob("*.md")))


if __name__ == "__main__":
    unittest.main()
