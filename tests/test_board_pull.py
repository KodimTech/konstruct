"""The pull request of a run, as the board reads it from GitHub."""
import json
import subprocess
import sys
import unittest

from support import github
from support.base import PR, ROOT
from support.board import BoardBase

COPILOT = {"login": "copilot-pull-request-reviewer", "kind": "Bot"}
PENDING = {"state": "OPEN", "draft": True, "open": 1, "last": {"t1": "c1"}}


def said(n, body="<b>hi</b>", **over):
    return github.comment(f"c{n}", body, createdAt=f"2026-01-0{n}T00:00:00Z", **over)


def page(*threads, after=None):
    checks = {"state": "FAILURE", "contexts": {"totalCount": 3, "nodes": [
        {"name": "lint", "conclusion": "FAILURE", "detailsUrl": "https://ci/1", "id": "CR", "completedAt": "T1"}, {"context": "ci", "state": "ERROR", "targetUrl": "https://ci/2", "id": "SC", "createdAt": "T2"}, {"context": "ok", "state": "SUCCESS"}]}}
    reviews = [{**said(1, "summary 1", **COPILOT), "state": "COMMENTED"}, {**said(2, "summary 2", **COPILOT), "state": "COMMENTED"},
               {**said(3, "", login="ana"), "state": "APPROVED"}, {**said(4, "", login="luis"), "state": "COMMENTED"}]
    return github.pull("abc", [github.thread(f"t{n}", said(n, **COPILOT), resolved=n == 2, line=1) for n in threads], talk=[said(5, author=None)], after=after,
                       mergeable="CONFLICTING", commits={"nodes": [{"commit": {"statusCheckRollup": checks}}]}, reviews={"nodes": reviews})


def counts(state="OPEN"):
    """What is asked of every pull request on the list."""
    commit = {"oid": "abc", "tree": {"oid": "def"}, "statusCheckRollup": None}
    threads = [{"id": "t2", "isResolved": True, "comments": {"nodes": [{"id": "c2", "body": "x"}]}},
               {"id": "t1", "isResolved": False, "comments": {"nodes": [
                   {"id": "c0", "body": "x"}, {"id": "c1", "body": "written while it was being fixed"}, {"id": "r", "body": "Done.\n<!-- konstruct -->\n"}]}}]
    return json.dumps({"data": {"p0": {"viewerDefaultMergeMethod": "MERGE", "pullRequest": {
        "id": "PR_7", "state": state, "isDraft": True, "baseRefName": "main", "mergeStateStatus": "BLOCKED", "reviewDecision": None,
        "commits": {"nodes": [{"commit": commit}]}, "reviewThreads": {"nodes": threads}}}}})


class PullBase(BoardBase):
    def setUp(self):
        super().setUp()
        self.start()
        self.edit_state(pr=PR)
        self.answers, self.calls = self.tmp / "gh", self.tmp / "gh-calls"
        self.answers.mkdir()
        self.tool("gh", f"""#!/bin/sh
echo "$@" | tr '\\n' ' ' >> {self.calls}; echo >> {self.calls}
cd {self.answers}
if [ -f error ]; then cat error >&2; exit 1; fi
case "$*" in
  *pulls/7/files*) cat files;;
  *p0:repository*) cat counts;;
  *mutation*) echo '{{"data":{{"markPullRequestReadyForReview":{{}}}}}}';;
  *"{{id isDraft}}"*) cat draft;;
  *after=*) cat page2;;
  *) cat page1;;
esac
""")
        self.github(page1=page(1, 2, after="next"), page2=page(3), counts=counts(), files=json.dumps([
            [{"filename": "calc.py", "status": "modified", "additions": 1, "deletions": 0, "patch": "@@ -1 +1 @@\n+x"}],
            [{"filename": "logo.png", "status": "added", "additions": 0, "deletions": 0}]]))

    def github(self, **answers):
        """From now on GitHub answers this, and its calls count from zero."""
        for name, text in answers.items():
            (self.answers / name).write_text(text)
        self.calls.write_text("")

    def called(self, words):
        return self.calls.read_text().count(words)


class Read(PullBase):
    def python(self, code):
        """Runs code with scripts/github.py, where `u` is the pull request. Returns what it gives to `show`."""
        start = f"import sys, json; sys.path.insert(0, {str(ROOT / 'scripts')!r}); sys.dont_write_bytecode = True; import github; u = {PR!r}; show = lambda x: print(json.dumps(x));"
        r = subprocess.run([sys.executable, "-c", start + code], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stderr, "")
        return [json.loads(line) for line in r.stdout.splitlines()]

    def test_threads_talk_checks_and_files(self):
        [d] = self.python("show(github.pull(u))")
        self.assertEqual([(t["id"], t["resolved"]) for t in d["threads"]], [("t1", False), ("t2", True), ("t3", False)])  # both pages
        self.assertEqual([(c["author"], c["kind"], c["body"]) for c in d["talk"]],
                         [("copilot-pull-request-reviewer", "copilot", "summary 2"), ("ana", "person", ""), ("ghost", "person", "<b>hi</b>")])
        self.assertEqual((d["checks"]["failed"], d["conflicts"], [f["patch"] for f in d["files"]], d["error"]), ([{"name": "lint", "url": "https://ci/1", "run": "CR T1"}, {"name": "ci", "url": "https://ci/2", "run": "SC T2"}], True, ["@@ -1 +1 @@\n+x", None], None))

    def test_keeps_the_last_copy(self):
        """Same commit: the diff is not asked again. GitHub down: the last copy, and why."""
        down = f"open({str(self.answers / 'error')!r}, 'w').write('error connecting to api.github.com');"
        _, again, down = self.python(f"show(github.pull(u)); show(github.pull(u, 0)); {down} show(github.pull(u, 0))")
        self.assertEqual(self.called("/files"), 1)
        self.assertEqual((again["error"], down["error"], down["threads"], down["at"]), (None, "network", again["threads"], again["at"]))

    def test_says_why_it_cannot(self):
        for text, kind in (("To get started with GitHub CLI, please run:  gh auth login", "auth"), ("gh: Not Found (HTTP 404)", "access"), ("boom", "other")):
            self.github(error=text)
            self.assertEqual(self.python("show(github.pull(u))"), [{"error": kind, "detail": text}])
        self.assertEqual(self.python("import os; os.environ['PATH'] = '/nowhere'; github.PLACES = []; show(github.pull(u)); show(github.pull('https://evil.example/x'))"),
                         [{"error": "missing", "detail": ""}, {"error": "access", "detail": "not a pull request URL"}])

    def test_pending_is_asked_once(self):
        merge = {"id": "PR_7", "head": "abc", "tree": "def", "base": "main", "method": "MERGE", "checks": None, "stop": "draft"}
        self.assertEqual(self.python("show(github.pending([u])); show(github.pending([u]))"), [{PR: {**PENDING, "merge": merge}}] * 2)
        self.assertEqual(self.called("graphql"), 1)
        # One closed can be opened again, so it is asked again. One merged is not.
        for state, times in (("CLOSED", 2), ("MERGED", 1)):
            self.github(counts=counts(state))
            self.python("github.pending([u], 0); github.pending([u], 0)")
            self.assertEqual(self.called("graphql"), times, state)


class Through(PullBase):
    """Through the board, for its page."""

    def setUp(self):
        super().setUp()
        self.serve()
        self.run_id = self.shown()["id"]

    def draft(self, is_draft):
        self.github(draft=json.dumps({"data": {"repository": {"pullRequest": {"id": "PR_7", "isDraft": is_draft}}}}))

    def test_only_a_runs_own_pull_request_can_be_read(self):
        self.assertEqual(self.ask_json(f"/api/pr?run={self.run_id}")[1]["name"], "acme/shop#7")
        self.assertEqual(self.ask_json("/api/pending")[1], {self.run_id: {**PENDING, "merge": None}})
        self.assertEqual(self.ask(f"/api/pr?run={PR}")[0], 404)

    def test_approving_takes_it_out_of_draft_once(self):
        self.ask("/api/pending")
        self.draft(True)
        press = lambda: self.ask_json(f"/api/ready?run={self.run_id}", "POST", **self.ours)
        self.assertEqual(press(), (200, {"error": None}))
        self.assertEqual(self.called("id=PR_7"), 1)
        self.assertEqual(self.ask_json("/api/pending")[1], {self.run_id: {**PENDING, "draft": False, "merge": None}})
        self.assertEqual(self.called("mutation"), 1)
        self.draft(False)
        self.assertEqual(press(), (200, {"error": None}))
        self.assertEqual(self.called("mutation"), 0)
        self.github(error="gh auth login")
        self.assertEqual(press()[1]["error"], "auth")

    def test_approving_only_from_the_boards_own_page(self):
        self.draft(True)
        press = f"/api/ready?run={self.run_id}"
        for headers in ({}, {"Origin": "https://evil.example"}, {"Origin": "http://127.0.0.1:3000"},
                        {"Origin": f"http://evil.example:{self.port}", "Host": f"evil.example:{self.port}"}):
            self.assertEqual(self.ask(press, "POST", **headers)[0], 403)
        self.assertEqual(self.ask(f"/api/ready?run={PR}", "POST", **self.ours)[0], 404)
        self.assertEqual(self.ask(press)[0], 404)  # a link cannot do it
        self.assertEqual(self.calls.read_text(), "")


if __name__ == "__main__":
    unittest.main()
