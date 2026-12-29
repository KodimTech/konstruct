"""A pull request, as scripts/github.py reads it."""
import json
import re
import subprocess
import sys
import unittest

from support import github
from support.base import PR, ROOT, Base

COPILOT = {"login": "copilot-pull-request-reviewer", "kind": "Bot"}


def said(n, body="<b>hi</b>", **over):
    return github.comment(f"c{n}", body, createdAt=f"2026-01-0{n}T00:00:00Z", **over)


def page(*threads, after=None):
    checks = {"state": "FAILURE", "contexts": {"totalCount": 3, "nodes": [
        {"name": "lint", "conclusion": "FAILURE", "detailsUrl": "https://ci/1", "id": "CR", "completedAt": "T1"}, {"context": "ci", "state": "ERROR", "targetUrl": "https://ci/2", "id": "SC", "createdAt": "T2"}, {"context": "ok", "state": "SUCCESS"}]}}
    reviews = [{**said(1, "summary 1", **COPILOT), "state": "COMMENTED"}, {**said(2, "summary 2", **COPILOT), "state": "COMMENTED"},
               {**said(3, "", login="ana"), "state": "APPROVED"}, {**said(4, "", login="luis"), "state": "COMMENTED"}]
    return github.pull("abc", [github.thread(f"t{n}", said(n, **COPILOT), resolved=n == 2, line=1) for n in threads], talk=[said(5, author=None)], after=after,
                       commits={"nodes": [{"commit": {"statusCheckRollup": checks}}]}, reviews={"nodes": reviews})


class Read(Base):
    def setUp(self):
        super().setUp()
        self.answers, self.calls = self.tmp / "gh", self.tmp / "gh-calls"
        self.answers.mkdir()
        self.tool("gh", f"""#!/bin/sh
echo "$@" | tr '\\n' ' ' >> {self.calls}; echo >> {self.calls}
cd {self.answers}
if [ -f error ]; then cat error >&2; exit 1; fi
case "$*" in
  *p0:repository*) cat states;;
  *after=*) cat page2;;
  *) cat page1;;
esac
""")
        self.github(page1=page(1, 2, after="next"), page2=page(3))

    def github(self, **answers):
        """From now on GitHub answers this, and its calls count from zero."""
        for name, text in answers.items():
            (self.answers / name).write_text(text)
        self.calls.write_text("")

    def python(self, code):
        """Runs code with scripts/github.py, where `u` is the pull request. Returns what it gives to `show`."""
        start = f"import sys, json; sys.path.insert(0, {str(ROOT / 'scripts')!r}); sys.dont_write_bytecode = True; import github; u = {PR!r}; show = lambda x: print(json.dumps(x));"
        r = subprocess.run([sys.executable, "-c", start + code], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stderr, "")
        return [json.loads(line) for line in r.stdout.splitlines()]

    def test_threads_talk_and_checks(self):
        [d] = self.python("show(github.pull(u))")
        self.assertEqual([(t["id"], t["resolved"]) for t in d["threads"]], [("t1", False), ("t2", True), ("t3", False)])  # both pages
        self.assertEqual([(c["author"], c["kind"], c["body"]) for c in d["talk"]],
                         [("copilot-pull-request-reviewer", "copilot", "summary 2"), ("ana", "person", ""), ("ghost", "person", "<b>hi</b>")])
        self.assertEqual((d["state"], d["head"], d["checks"]["failed"], d["error"]),
                         ("OPEN", "abc", [{"name": "lint", "url": "https://ci/1", "run": "CR T1"}, {"name": "ci", "url": "https://ci/2", "run": "SC T2"}], None))

    def test_the_conflicts_with_its_base(self):
        """And it asks for every field it reads: GitHub, unlike this `gh`, gives no other."""
        for says, conflicts in (("CONFLICTING", True), ("MERGEABLE", False), ("UNKNOWN", None)):
            answer = github.pull("abc", mergeable=says, baseRefName="release")
            self.github(page1=answer)
            [d] = self.python("show(github.pull(u))")
            self.assertEqual((d["conflicts"], d["base"]), (conflicts, "release"), says)
        read = json.loads(answer)["data"]["repository"]["pullRequest"].keys()
        self.assertEqual(read - set(re.findall(r"\w+", self.calls.read_text())), set(), "GitHub is not asked for them")

    def test_says_why_it_cannot(self):
        for text, kind in (("To get started with GitHub CLI, please run:  gh auth login", "auth"), ("gh: Not Found (HTTP 404)", "access"), ("boom", "other")):
            self.github(error=text)
            self.assertEqual(self.python("show(github.pull(u))"), [{"error": kind, "detail": text}])
        self.assertEqual(self.python("import os; os.environ['PATH'] = '/nowhere'; github.PLACES = []; show(github.pull(u)); show(github.pull('https://evil.example/x'))"),
                         [{"error": "missing", "detail": ""}, {"error": "access", "detail": "not a pull request URL"}])

    def test_the_state_of_many_in_one_request(self):
        """One that GitHub does not show does not hide the others."""
        one = lambda state: {"pullRequest": {"state": state}}
        self.github(states=json.dumps({"data": {"p0": one("MERGED"), "p1": None, "p2": one("OPEN")}}))
        [states, failed] = self.python("found, failed = github.pending([u, u[:-1] + '8', u[:-1] + '9', 'https://example.com/pr/1']); show({url: x['state'] for url, x in found.items()}); show(failed)")
        self.assertEqual(states, {PR: "MERGED", PR[:-1] + "9": "OPEN"})
        self.assertEqual(failed, [])
        self.assertEqual(self.calls.read_text().count("graphql"), 1)


if __name__ == "__main__":
    unittest.main()
