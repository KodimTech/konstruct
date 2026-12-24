"""The board's JavaScript, run by node without a browser, and the runs it draws."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from support.base import ROOT

FAKE_PAGE = Path(__file__).with_name("fake_page.js").read_text()
# `show` draws one page and returns its text. The page is short: `showAll` also reads what its rows open.
DRAW = """
const { state } = await import('./model/state.js'), { draw } = await import('./page.js')
const { report } = await import('./views/report.js'), { results } = await import('./views/results.js')
localStorage['review:r:abc'] = '{"0":{"label":"Yes","fix":true}}'
const show = (runs, pulls = {}, hash = '#run=r') => { Object.assign(state, { runs, pulls }); location.hash = hash; draw(); return byId.main.text }
const showAll = run => [show([run]), textOf(results(run)), textOf(report(run))].join(' ')
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class PageBase(unittest.TestCase):
    def js(self, script, *args):
        """Runs a script next to the board's modules and returns what it gives to `answer`. It finds the arguments in `args`."""
        r = subprocess.run(["node", "--input-type=module", "-e", f"{FAKE_PAGE}\n{script}", "--", *map(json.dumps, args)],
                           cwd=ROOT / "scripts/web/js", capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stderr, "")
        return json.loads(r.stdout)

    def draw(self, script, *args):
        return self.js(DRAW + script, *args)

    def assertShows(self, shown, *texts):
        for text in texts:
            self.assertIn(text, shown)

    def assertHides(self, shown, *texts):
        for text in texts:
            self.assertNotIn(text, shown)


# --- runs, as the board gives them to the page

def events(round, *passes):
    return [{"round": round, "stage": stage, "kind": kind, "text": text, "at": f"2026-01-01T00:{round}{i}:00Z"} for i, (stage, kind, text) in enumerate(passes)]


def stages(status, **others):
    return {name: {"status": status} for name in ("intake", "spec", "build", "verify", "security", "review", "approve")} | others


FIRST_ROUND = events(0, ("intake", "running", ""), ("intake", "done", ""), ("verify", "running", ""), ("verify", "check:mutate", "1/2 FAILED"), ("verify", "changes", ""))
SECOND_ROUND = events(1, ("spec", "repair", "a test is missing"), ("spec", "running", ""), ("approve", "running", ""), ("approve", "done", ""))


def a_run(status, events):
    """A run in one of its four states: `running`, `blocked`, `done` (it waits for a human review) or `abandoned`."""
    is_done = status == "done"
    return {"id": "r", "repo": "/x", "repo_name": "x", "title": "Title", "ticket": "T-1", "created": "2026-01-01T00:00:00Z", "updated": "2026-01-01T00:00:00Z",
            "reasons": ["why"], "files": ["brief.md", "check-mutate.json", "odd.md"], "round": events[-1]["round"] if events else 0, "events": events,
            "status": status, "stages": stages("pending" if status == "abandoned" else status),
            "pr": "https://github.com/a/b/pull/1" if is_done else None, "classification": "human" if is_done else None,
            "guide_tree": "abc" if events else "old", "guide": [{"kind": "decide", "title": "Which one?"}, {"kind": "try", "title": "Run it"}] if is_done else None}


STARTED = a_run("running", [])
DELIVERED = a_run("done", FIRST_ROUND + SECOND_ROUND)
# Delivered, and one comment of its pull request was fixed after that; then, while it is being fixed.
JUDGED = {"verdict": "applies", "approved": None, "round": 1, "seen": ["a"], "reason": "r"}
ATTENDED = {**DELIVERED, "tree": "b", "round": 1, "reopened": 1}
FIXING = {**ATTENDED, "status": "running", "ask": True, "permit": None, "classification": None, "stages": stages("done", approve={"status": "pending"}), "comments": {"T1": JUDGED}}
LESSON = {"round": 1, "comments": ["T1"], "stage": "review", "cause": "c", "approved": None}
