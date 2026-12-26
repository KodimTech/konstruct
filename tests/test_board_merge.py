"""Merging from the board: only where the user turned it on, only what was reviewed, and never against what GitHub or the review say."""
import fcntl
import json
import subprocess
import sys
import unittest

from support.base import CLI, PR
from support.board import BOARD, BoardBase

MERGED = ({"error": None, "stop": None}, True)
HUMAN = {"classification": "human", "guide": [{}, {}], "guide_tree": "t1"}
YES = {"label": "Yes", "fix": False}
JUDGED = {"verdict": "rejected", "seen": ["c1"], "approved": False}
STACKED = {"stacked": True, "base": "feat/pay", "depends_on": "https://github.com/acme/shop/pull/6"}


def stops(why, **more):
    return {"error": None, "stop": why, **more}, False


class Merge(BoardBase):
    def setUp(self):
        super().setUp()
        self.start()
        self.calls, self.says, self.refuses = self.tmp / "gh-calls", self.tmp / "gh-says", self.tmp / "gh-refuses"
        self.tool("gh", f"""#!/bin/sh
echo "$@" | tr '\\n' ' ' >> {self.calls}; echo >> {self.calls}
case "$*" in
  *mutation*) if [ -f {self.refuses} ]; then cat {self.refuses} >&2; exit 1; fi
              echo '{{"data":{{"mergePullRequest":{{"pullRequest":{{"state":"MERGED"}}}}}}}}';;
  *) cat {self.says};;
esac
""")
        self.run_id = f"{self.run_dir.parent.name}/{self.run_dir.name}"
        self.state = {**self.k("show"), "pr": PR, "status": "done", "classification": "safe", "tree": "t1"}
        self.k("place", "--client", "Acme", "--project", "Store")
        self.k("place", "--merge", "on")

    def github_says(self, threads=(), checks="SUCCESS", tree="t1", other="OPEN", into="main", **over):
        """This pull request, ready to merge but for `over`; and the `other` one it may wait for, which goes `into` a branch."""
        nodes = [{"id": i, "isResolved": False, "comments": {"nodes": [{"id": last, "body": "x"}]}} for i, last in threads]
        pr = {"id": "PR_7", "state": "OPEN", "isDraft": False, "baseRefName": "main", "mergeStateStatus": "CLEAN", "reviewDecision": None, "reviewThreads": {"nodes": nodes},
              "commits": {"nodes": [{"commit": {"oid": "head7", "tree": {"oid": tree}, "statusCheckRollup": checks and {"state": checks}}}]}, **over}
        both = pr, {**pr, "state": other, "baseRefName": into}
        self.says.write_text(json.dumps({"data": {f"p{n}": {"viewerDefaultMergeMethod": "SQUASH", "pullRequest": x} for n, x in enumerate(both)}}))
        self.calls.write_text("")

    def needed_by_api(self, met=None):
        """The same ticket in another repo, api, whose change needs this one."""
        run = self.run_dir.parent.parent / "api-1/SHOP-1"
        run.mkdir(parents=True, exist_ok=True)
        needs = [{"repo": self.state["repo"], "name": "shop", "files": [], "met": met}]
        (run / "state.json").write_text(json.dumps({**self.state, "repo": "/api", "repo_name": "api", "pr": "https://github.com/acme/api/pull/3", "updated": "2020-01-01T00:00:00+00:00", "needs": needs}))

    def merge(self, run={}, answers={}, **pr):
        """What the board answers, and whether it asked GitHub to merge."""
        self.github_says(**pr)
        self.artifact("state.json", {**self.state, **run})
        self.artifact("answers.json", {"t1": answers})
        code = f"import sys, json; sys.path.insert(0, {str(BOARD.parent)!r}); sys.dont_write_bytecode = True; import board; print(json.dumps(board.merge({self.run_id!r})))"
        r = subprocess.run([sys.executable, "-c", code], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stderr, "")
        return json.loads(r.stdout), "mutation" in self.calls.read_text()

    def check(self, want, cases):
        for name, case in cases.items():
            with self.subTest(name):
                self.assertEqual(self.merge(**case), want)

    def test_off_until_somebody_turns_it_on(self):
        self.k("place", "--merge", "off")
        self.assertEqual(self.merge(), (None, False))
        self.assertEqual(self.k("place", "--merge", "on")["place"], {"client": "Acme", "project": "Store", "merge": True})  # it keeps the other two
        self.assertEqual(self.merge(), MERGED)
        for part in ("id=PR_7", "head=head7", "method=SQUASH", "expectedHeadOid:$head"):
            self.assertIn(part, self.calls.read_text())
        self.refuses.write_text("gh: Head branch was modified. Review and try the merge again.")
        self.assertEqual(self.merge()[0]["error"], "other")

    def test_what_can_be_merged(self):
        self.check(MERGED, {
            "no CI": {"checks": None},
            "reviewed": {"run": HUMAN, "answers": {"0": YES, "1": YES}},
            "attended": {"run": {"comments": {"T": JUDGED}}, "threads": [("T", "c1")]}})

    def test_its_review_stops_it(self):
        self.check(stops("review"), {
            "running": {"run": {"status": "running"}},
            "one step left": {"run": HUMAN, "answers": {"0": YES}},
            "asked for a change": {"run": HUMAN, "answers": {"0": YES, "1": {**YES, "fix": True}}},
            "a human review without steps": {"run": {**HUMAN, "guide": []}},
            "answers about older code": {"run": {**HUMAN, "guide_tree": "t0"}, "answers": {"0": YES, "1": YES}}})
        self.check(stops("comments"), {
            "nobody judged it": {"threads": [("T", "c1")]},
            "a new message": {"run": {"comments": {"T": JUDGED}}, "threads": [("T", "c2")]},
            "waits for a decision": {"run": {"comments": {"T": {**JUDGED, "approved": None}}}}})

    def test_github_stops_it(self):
        for name, stop, case in (
            ("somebody pushed", "changed", {"tree": "t2"}), ("no commits left", "changed", {"commits": {"nodes": []}}),
            ("closed", "closed", {"state": "CLOSED"}), ("draft", "draft", {"isDraft": True}), ("conflicts", "conflicts", {"mergeStateStatus": "DIRTY"}),
            ("red", "ci_failed", {"checks": "FAILURE"}), ("CI goes on", "ci_running", {"checks": "PENDING"}),
            ("asked in GitHub", "changes_requested", {"reviewDecision": "CHANGES_REQUESTED"}), ("rules", "rules", {"mergeStateStatus": "BLOCKED"}),
            ("behind", "behind", {"mergeStateStatus": "BEHIND"}), ("GitHub does not know yet", "unknown", {"mergeStateStatus": "UNKNOWN"}),
        ):
            self.check(stops(stop), {name: case})

    def test_a_stacked_one_waits_for_its_base(self):
        """Only once that one is merged, and into the same branch."""
        self.check(stops("stacked", base="feat/pay"), {
            "into its branch": {"run": STACKED, "baseRefName": "feat/pay"},
            "still open": {"run": STACKED},
            "closed without merging": {"run": STACKED, "other": "CLOSED"},
            "merged, but this one still goes to its branch": {"run": STACKED, "other": "MERGED", "baseRefName": "feat/pay"},
            "merged somewhere else": {"run": STACKED, "other": "MERGED", "into": "develop"},
            "nobody knows which one": {"run": {**STACKED, "depends_on": None}, "other": "MERGED"}})
        self.assertEqual(self.merge(run=STACKED, other="MERGED"), MERGED)

    def test_the_repos_of_a_ticket_in_order(self):
        self.assertEqual(self.merge(run={"needs": [{"repo": "/web", "name": "web", "files": [], "met": None}]}), stops("missing", repo="web"))
        self.needed_by_api()
        adopted = {"ticket": "PR-7"}  # another name, and the same address
        self.assertEqual(self.merge(run=adopted), stops("order", repo="api"))
        self.assertEqual(self.merge(run={**adopted, "url": "https://example.com/2"}), MERGED)
        self.needed_by_api()
        self.assertEqual(self.merge(), stops("order", repo="api"))
        self.assertEqual(self.merge(other="MERGED"), MERGED)
        self.needed_by_api(met={"waived": "no"})  # nothing was needed
        self.assertEqual(self.merge(), MERGED)

    def test_the_order_is_not_lost_with_its_run(self):
        """The run that says which repo goes first stays until its pull request is over."""
        self.needed_by_api()
        self.artifact("state.json", self.state)
        api = self.run_dir.parent.parent / "api-1/SHOP-1"
        code = f"import sys, json; sys.path.insert(0, {str(BOARD.parent)!r}); sys.dont_write_bytecode = True; import board; print(json.dumps(board.delete('api-1/SHOP-1')))"
        (api / "state.json").write_text(json.dumps({**json.loads((api / "state.json").read_text()), "worktree": "/nonexistent"}))
        delete = lambda: json.loads(subprocess.run([sys.executable, "-c", code], env=self.env, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(delete()["error"], "github")  # it does not answer: nobody knows
        self.github_says()
        self.assertEqual(delete(), {"error": "order", "repo": "shop"})
        with_pull = (api / "state.json").read_text()
        (api / "state.json").write_text(json.dumps({**json.loads(with_pull), "pr": None, "status": "running"}))  # still building
        self.assertEqual(delete(), {"error": "order", "repo": "shop"})
        (api / "state.json").write_text(with_pull)
        self.github_says(state="MERGED")
        self.assertEqual(delete(), {"error": None})
        self.assertFalse(api.exists())

    def test_only_the_boards_own_page_may_ask(self):
        self.github_says()
        self.artifact("state.json", self.state)
        self.serve()
        press, offer = f"/api/merge?run={self.run_id}", lambda: self.ask_json("/api/pending")[1][self.run_id]["merge"]
        self.assertEqual((offer()["stop"], self.ask(press, "POST")[0], self.ask("/api/merge?run=nope", "POST", **self.ours)[0]), (None, 403, 404))
        self.assertEqual(self.ask_json(press, "POST", **self.ours), (200, {"error": None, "stop": None}))
        self.k("place", "--merge", "off")
        self.assertEqual((offer(), self.ask(press, "POST", **self.ours)[0]), (None, 404))


class Merged(BoardBase):
    """What the board does with the worktree once its pull request is merged."""

    def setUp(self):
        super().setUp()
        self.intake()
        self.says, self.sent, self.closed, self.meanwhile = self.tmp / "gh-says", self.tmp / "sent", self.tmp / "orca-closed", self.tmp / "meanwhile"
        self.tool("gh", f"#!/bin/sh\n[ -f {self.meanwhile} ] && cp {self.meanwhile} {self.run_dir}/state.json\ncat {self.says}\n")
        self.tool("orca", f"""#!{sys.executable}
import json, os, sys
if os.path.exists({str(self.closed)!r}): sys.exit(1)
if sys.argv[1:3] == ["bot", "chats"]:
    print(json.dumps({{"ok": sys.argv[4] == "Engineer", "result": {{"chats": [{{"id": "old", "home": False}}, {{"id": "home-1", "home": True, "closed": False}}]}}}}))
else:
    open({str(self.sent)!r}, "a").write(" ".join(sys.argv[1:]) + "\\n")
    print(json.dumps({{"ok": True, "result": {{}}}}))
""")
        self.state = {**self.k("show"), "pr": PR, "status": "done"}
        self.artifact("state.json", self.state)
        (self.tmp / "home/notify.json").write_text('{"bot": "Engineer"}')

    def other_run(self, name, **over):
        """The same ticket in another repo, where the agents work. Returns its state.json."""
        state = {**self.state, "repo": str(self.tmp / name), "repo_name": name, "pr": None, "worktree": "/gone", "status": "running", "updated": "2020-01-01T00:00:00+00:00", **over}
        path = self.run_dir.parent.parent / f"{name}-1" / state["ticket"] / "state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state))
        return path

    def sweep(self, state="MERGED", then=()):
        """Whether the worktree is still there, why, and what the bot was told. `then`: files that change, {path: text}, before the same board looks again."""
        self.says.write_text(json.dumps({"data": {"p0": {"viewerDefaultMergeMethod": "SQUASH", "pullRequest": {
            "id": "PR_7", "state": state, "isDraft": False, "baseRefName": "main", "mergeStateStatus": "CLEAN", "reviewDecision": None,
            "reviewThreads": {"nodes": []}, "commits": {"nodes": []}}}}}))
        code = f"""import json, pathlib, sys
sys.path.insert(0, {str(BOARD.parent)!r}); sys.dont_write_bytecode = True
import board
board.clean_merged()
if then := json.loads(sys.argv[1]):
    [pathlib.Path(path).write_text(text) for path, text in then.items()]
    board.clean_merged()
print(json.dumps([r["leftover"] for r in board.runs()]))"""
        r = subprocess.run([sys.executable, "-c", code, json.dumps({str(path): text for path, text in dict(then).items()})], env=self.env, capture_output=True, text=True,
                           timeout=20)  # a lock that waits must fail here, not hang: two boards could wait for each other
        self.assertEqual(r.stderr, "")
        return self.wt.exists(), json.loads(r.stdout)[0], self.sent.read_text().splitlines() if self.sent.exists() else []

    def test_its_worktree_goes_and_the_bot_knows_once(self):
        self.assertEqual(self.sweep("OPEN"), (True, None, []))
        self.assertEqual(self.sweep("CLOSED"), (True, None, []))
        exists, why, [told] = self.sweep()
        self.assertEqual((exists, why, self.run_dir.exists()), (False, None, True))
        self.assertIn("feat/fee", self.git("branch"))
        self.assertTrue(told.startswith("agent send orca_session_id:home-1 Aviso automático"), told)
        for part in (PR, "SHOP-1", str(self.wt), "no autoriza nada"):
            self.assertIn(part, told)
        self.assertEqual(self.sweep()[2], [told])

    def test_the_notice_waits_for_orca(self):
        self.closed.touch()
        self.assertEqual(self.sweep(), (False, None, []))
        self.closed.unlink()
        self.assertEqual(len(self.sweep()[2]), 1)

    def test_without_a_bot_nobody_is_told(self):
        (self.tmp / "home/notify.json").unlink()
        self.assertEqual(self.sweep(), (False, None, []))

    def test_nothing_that_would_be_lost(self):
        (self.wt / "calc.py").write_text("mine")
        exists, why, told = self.sweep()
        self.assertEqual((exists, told, (self.wt / "calc.py").read_text()), (True, [], "mine"))
        self.assertIn("uncommitted work", why)

    def test_not_if_it_changes_while_github_answers(self):
        """A correction may begin after the board read the runs."""
        for change in {"status": "running"}, {"pr": "https://github.com/acme/shop/pull/9"}:
            with self.subTest(change):
                self.artifact("state.json", self.state)
                self.meanwhile.write_text(json.dumps({**self.state, **change}))
                self.assertEqual(self.sweep(), (True, None, []))
                now = json.loads((self.run_dir / "state.json").read_text())
                self.assertEqual((now["status"], now["pr"]), (change.get("status", "done"), change.get("pr", PR)))
                self.assertFalse((self.run_dir / "notice.json").exists())

    def test_a_correction_that_begins_forgets_the_old_reason(self):
        (self.wt / "calc.py").write_text("mine")
        waiting = self.other_run("docs", ticket="DOCS-1", url="https://example.com/2", status="done", pr="https://github.com/acme/docs/pull/8")
        (waiting.parent / "notice.json").write_text("{}")  # the board asks GitHub for this one in both rounds
        self.assertEqual(self.sweep(then={self.meanwhile: json.dumps({**self.state, "status": "running"})})[:2], (True, None))

    def test_not_while_it_is_in_use(self):
        self.artifact("state.json", {**self.state, "status": "running"})
        self.assertEqual(self.sweep(), (True, None, []))
        self.artifact("state.json", self.state)
        for status in "running", "blocked":
            with self.subTest(status):
                web = self.other_run("web", status=status)
                exists, why, told = self.sweep()
                self.assertEqual((exists, told), (True, []))
                self.assertIn("web", why or "no reason")
        self.closed.touch()
        self.assertEqual(self.sweep(then={web: json.dumps({**json.loads(web.read_text()), "status": "done"})}), (False, None, []))
        self.other_run("web")
        self.assertEqual(self.sweep()[:2], (False, None))  # only the notice waits: there is no worktree to delete

    def test_not_while_a_delivered_run_of_its_ticket_works(self):
        """It says so at once instead of waiting: whoever cleans holds the locks of several runs."""
        web = self.other_run("web", status="done")
        for name in ".check.lock", ".qa.lock":
            with self.subTest(name), open(web.with_name(name), "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                exists, why, told = self.sweep()
                self.assertEqual((exists, told), (True, []))
                self.assertIn("web", why or "no reason")
        with self.subTest("it begins while GitHub answers"):
            (self.tmp / "begun").write_text(json.dumps({**json.loads(web.read_text()), "status": "running"}))
            self.tool("gh", f"#!/bin/sh\ncp {self.tmp}/begun {web}\ncat {self.says}\n")
            self.assertTrue(self.sweep()[0])

    def test_no_run_of_its_ticket_begins_while_it_goes(self):
        web = self.other_run("web", status="done", worktree=str(self.tmp), stages={**self.state["stages"], "approve": {"status": "done"}})
        answer, why = self.tmp / "answer", self.text("x")
        self.config["worktree"]["teardown"] = f"{sys.executable} {CLI} repair --run {web.parent} --to build --pr-comments --reason {why} --user-decision {why} > {answer} || true"
        self.save_config()
        self.assertEqual(self.sweep()[:2], (False, None))
        self.assertEqual(json.loads(web.read_text())["status"], "done")
        self.assertIn("still running", json.loads(answer.read_text())["refused"])

    def test_an_old_reason_goes_when_there_is_nothing_left_to_delete(self):
        (self.tmp / "home/notify.json").unlink()  # no notice waits either
        (self.wt / "calc.py").write_text("mine")
        for name, change in {"a correction began": {"status": "running"}, "somebody deleted the worktree": {"worktree": "/gone"}}.items():
            with self.subTest(name):
                self.artifact("state.json", self.state)
                self.assertIsNone(self.sweep(then={self.run_dir / "state.json": json.dumps({**self.state, **change})})[1])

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
        self.assertEqual(self.sweep()[:2], (False, None))

    def test_a_ticket_with_the_name_of_another_pull_request_is_not_stopped(self):
        self.adopt(url="https://example.com/PR-7")
        self.state["adopted"] = False
        self.artifact("state.json", self.state)
        api = "https://github.com/acme/api/pull/7"
        self.other_run("api", url=api, pr=api, adopted=True)
        self.assertEqual(self.sweep()[:2], (False, None))

    def test_a_pull_request_that_works_with_it_stops_it(self):
        api, config = "https://github.com/acme/api/pull/7", self.state["config"]
        self.other_run("api", url=api, pr=api, adopted=True)  # filed under the name of the ticket
        self.assertTrue(self.sweep()[0])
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
                self.assertTrue(self.sweep()[0])

    def test_only_a_bot_that_exists(self):
        ask = lambda *args: subprocess.run([sys.executable, str(BOARD), "notify", *args], env=self.env, capture_output=True, text=True)
        self.assertEqual((ask("Engineer").returncode, ask("Nobody").returncode, ask().returncode), (0, 1, 2))
        self.assertEqual(json.loads((self.tmp / "home/notify.json").read_text()), {"bot": "Engineer"})
        self.assertEqual((ask("off").returncode, (self.tmp / "home/notify.json").exists()), (0, False))


if __name__ == "__main__":
    unittest.main()
