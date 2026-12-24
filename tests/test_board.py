"""The board's server: what it serves, what it keeps, and what it never gives away."""
import fcntl
import json
import re
import subprocess
import sys
import unittest

from support.board import ROOT, WEB, BoardBase


class Serves(BoardBase):
    def setUp(self):
        super().setUp()
        self.intake()
        self.serve()

    def test_the_page_and_nothing_else_of_its_folder(self):
        page = self.ask("/", Host=f"localhost:{self.port}")[1].decode()
        for path in re.findall(r'(?:href|src)="(/[^"]+)"', page):
            self.assertEqual(self.ask(path), (200, (WEB / path[1:]).read_bytes()))
        for path in ("/../board.py", "/js/../../board.py", "/board.py", "/js", "/js/nope.js"):
            self.assertEqual(self.ask(path)[0], 404)
        self.assertEqual(self.ask("/api/runs", Host=f"evil.example:{self.port}")[0], 403)

    def test_runs_by_client_and_project(self):
        board = self.ask_json("/api/runs")[1]
        self.assertEqual((board["runs"][0]["client"], board["repos"][0]["project"]), (None, None))
        self.k("place", "--client", "Acme", refused="go together")
        self.k("place", "--client", "Acme", "--project", "Store")
        self.assertEqual(self.k("place")["known"], [{"client": "Acme", "project": "Store"}])
        board = self.ask_json("/api/runs")[1]  # past runs follow their repo
        self.assertEqual((board["runs"][0]["client"], board["runs"][0]["project"]), ("Acme", "Store"))
        self.assertEqual([(x["name"], x["client"]) for x in board["repos"]], [("shop", "Acme")])

    def test_a_run_in_the_words_of_its_agents(self):
        run = self.shown()
        self.assertEqual((run["title"], run["files"]), ("Add `fee` $(boom)", ["brief.md"]))
        self.assertNotIn("config", run)
        self.assertEqual((run["goal"], run["summary"], run["criteria"]), (None, None, None))  # they have not written it yet
        self.assertEqual((run["stages"]["intake"]["note"], run["events"][-1]["text"]), ("It works.", "It works."))  # what the stage said it got
        self.artifact("brief.md", "# Fee\n\n## Problem\n\nNone.\n\n## Goal\n\nCharge a fee,\nonce.\n\n## What to do\n\n- AC1")
        self.artifact("pr.md", "Orders pay a fee.\n\n## Changes\n")
        self.criteria({"id": "AC1", "run": "x"}, {"id": "AC2", "manual": "by hand"}, {"id": "AC3", "manual": "too"})
        run = self.shown()
        self.assertEqual((run["goal"], run["summary"], run["criteria"]), ("Charge a fee,\nonce.", "Orders pay a fee.", {"tested": 1, "manual": 2}))
        self.artifact("spec.json", ["not what the script expects"])
        self.assertIsNone(self.shown()["criteria"])

    def test_on_another_pr_its_first_line_is_not_what_it_delivered(self):
        for text, summary in (("Depends on https://github.com/acme/shop/pull/6\n\nOrders pay.\n\n## Changes", "Orders pay."), ("Depends on `feat/pay`\nOrders pay.", "Orders pay."),
                              ("Depends on `feat/pay`\n", None), ("Depends on the plan, orders pay.", "Depends on the plan, orders pay.")):
            self.artifact("pr.md", text)
            self.assertEqual(self.shown()["summary"], summary)

    def test_only_the_artifacts_and_videos_of_a_run(self):
        run = self.shown()["id"]
        self.assertIn(b"AC1", self.ask(f"/api/file?run={run}&name=brief.md")[1])
        for name in ("state.json", "../../../../shop/.env", "/etc/passwd"):
            self.assertEqual(self.ask(f"/api/file?run={run}&name={name}")[0], 404)
        self.assertEqual(self.ask("/api/file?run=../..&name=brief.md")[0], 404)
        (self.run_dir / "qa").mkdir()
        (self.run_dir / "qa/AC1.webm").write_bytes(b"0123456789")
        (self.run_dir / "qa/checks.js").write_text("secret")
        video = f"/api/media?run={run}&name=AC1.webm"
        self.assertEqual(self.ask(video), (200, b"0123456789"))
        for asked, want in (("bytes=2-4", (206, b"234")), ("bytes=7-", (206, b"789")), ("bytes=-2", (206, b"89")), ("bytes=50-", (416, b""))):
            self.assertEqual(self.ask(video, Range=asked), want)
        for name in ("checks.js", "../state.json", "../brief.md"):
            self.assertEqual(self.ask(f"/api/media?run={run}&name={name}")[0], 404)


class Answers(BoardBase):
    """What the person answers to the guide of a review lives with the run."""
    PUBLIC = {"Host": "localhost", "Origin": "https://board.example", "Sec_Fetch_Site": "same-origin"}  # what a tunnel lets through
    YES, WORKS = {"label": "Sí", "fix": True, "note": "ñ"}, {"label": "Works"}

    def setUp(self):
        super().setUp()
        self.start()
        self.edit_state(guide_tree="abc", guide=[{"kind": "decide", "title": "A"}, {"kind": "try", "title": "B"}])
        self.serve()
        self.run_id = self.shown()["id"]

    def put(self, step, given, tree="abc", headers=PUBLIC):
        return self.ask_json(f"/api/answer?run={self.run_id}&tree={tree}&step={step}", "POST", json.dumps(given), **headers)[0]

    def test_are_kept_for_the_code_they_are_about(self):
        self.assertEqual((self.shown()["answers"], self.put(0, {"label": "No"}), self.put(1, self.WORKS), self.put(0, self.YES)), ({}, 200, 200, 200))
        self.board("stop")
        self.board("start")
        self.assertEqual(self.shown()["answers"], {"0": self.YES, "1": self.WORKS})
        self.assertNotIn("answers.json", self.shown()["files"])
        self.edit_state(guide_tree="new")  # other code: the review starts again
        self.assertEqual(self.shown()["answers"], {})

    def test_only_from_the_boards_own_page(self):
        self.put(0, self.YES)
        for headers in ({"Origin": "https://evil.example"}, {"Origin": "https://evil.example", "Sec_Fetch_Site": "cross-site"},
                        {"Origin": "http://localhost:3000", "Sec_Fetch_Site": "same-site"}, {**self.PUBLIC, "Host": "evil.example"}):
            self.assertEqual(self.put(0, self.WORKS, headers={"Host": "localhost", **headers}), 403)
        self.assertEqual(self.shown()["answers"], {"0": self.YES})

    def test_only_to_a_step_of_the_guide(self):
        self.put(0, self.YES)
        for step, given in ((2, self.WORKS), (-1, self.WORKS), ("x", self.WORKS), (0, [1]), (0, {"label": 1}), (0, {"other": "x"}), (0, {"note": "x" * 70000})):
            self.assertEqual(self.put(step, given), 400)
        self.assertEqual(self.put(0, self.WORKS, tree="old"), 400)
        self.assertEqual(self.ask("/api/answer?run=../..&tree=abc&step=0", "POST", "{}", **self.PUBLIC)[0], 400)
        self.assertEqual(self.shown()["answers"], {"0": self.YES})


class Deletes(BoardBase):
    def setUp(self):
        super().setUp()
        self.intake()
        self.serve()
        self.path = f"/api/delete?run={self.shown()['id']}"

    def test_a_run_and_its_worktree_but_not_its_branch(self):
        self.assertEqual(self.ask_json(self.path, "POST", **self.ours), (200, {"error": None}))
        self.assertEqual((self.run_dir.exists(), self.wt.exists(), self.ask_json("/api/runs")[1]["runs"]), (False, False, []))
        self.assertIn("feat/fee", self.git("branch"))
        self.assertEqual(self.ask(self.path, "POST", **self.ours)[0], 404)

    def test_nothing_that_would_be_lost(self):
        (self.wt / "calc.py").write_text("mine")
        self.assertEqual(self.ask_json(self.path, "POST", **self.ours)[1], {"error": "unsaved", "worktree": str(self.wt), "files": ["calc.py"]})
        self.assertEqual((self.shown()["status"], (self.wt / "calc.py").read_text()), ("running", "mine"))

    def test_an_archived_run_leaves_the_worktree_to_the_new_one(self):
        self.k("clean")
        self.k("start", "--ticket", "SHOP-1", "--restart")
        [old] = [p for p in self.run_dir.parent.iterdir() if p != self.run_dir]
        (self.wt / "calc.py").write_text("mine")  # the new run is at work
        self.assertEqual(self.ask_json(f"/api/delete?run={old.parent.name}/{old.name}", "POST", **self.ours)[1], {"error": None})
        self.assertEqual((old.exists(), self.run_dir.exists(), (self.wt / "calc.py").read_text()), (False, True, "mine"))

    def test_not_while_a_check_uses_it(self):
        for name in (".check.lock", ".qa.lock"):
            with open(self.run_dir / name, "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.assertIn("still running", self.ask_json(self.path, "POST", **self.ours)[1]["detail"])
                self.k("clean", refused="still running")
        self.assertTrue(self.wt.exists())

    def test_never_waits_forever(self):
        self.tool("git", "#!/bin/sh\nexec sleep 30\n")
        id = f"{self.run_dir.parent.name}/{self.run_dir.name}"
        code = f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); sys.dont_write_bytecode = True; import board; board.konstruct.GIT_SECONDS = 0.2; print(board.delete({id!r}))"
        r = subprocess.run([sys.executable, "-c", code], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual((r.stdout.strip(), r.stderr, self.wt.exists()), ("{'error': 'stuck'}", "", True))

    def test_only_a_run_and_only_from_the_page(self):
        self.assertEqual(self.ask(self.path, "POST", Origin="https://evil.example")[0], 403)
        for id in ("../..", "", self.run_dir.parent.name):
            self.assertEqual(self.ask(f"/api/delete?run={id}", "POST", **self.ours)[0], 404)
        self.assertTrue(self.run_dir.exists() and self.wt.exists())


@unittest.skipUnless(sys.platform == "darwin", "launchd")
class Always(BoardBase):
    def test_survives_plugin_updates(self):
        """With a fake launchctl that starts what the plist says: never touches the real launchd."""
        self.tool("launchctl", f"""#!{sys.executable}
import plistlib, subprocess, sys
open("{self.tmp}/calls", "a").write(sys.argv[1] + "\\n")
if sys.argv[1] == "bootstrap":
    p = plistlib.load(open(sys.argv[3], "rb"))
    subprocess.run(["pkill", "-f", p["ProgramArguments"][1]])
    subprocess.Popen(p["ProgramArguments"], env=p["EnvironmentVariables"], start_new_session=True,
                     stdin=-3, stdout=-3, stderr=-3)
""")
        self.env["HOME"] = str(self.tmp)
        plist, index = self.tmp / "Library/LaunchAgents/tech.kodim.konstruct.board.plist", self.tmp / "home/board/web/index.html"
        loads = lambda: (self.tmp / "calls").read_text().split().count("bootstrap")
        self.addCleanup(self.board, "stop")
        self.board("always")
        self.assertNotIn(str(ROOT), plist.read_text())  # nothing points at the versioned plugin folder
        self.board("start")
        self.assertEqual(loads(), 1)  # already running and up to date
        index.write_text("old version")
        self.board("start")
        self.assertEqual(loads(), 2)
        self.assertNotEqual(index.read_text(), "old version")
        self.assertEqual(self.board("stop"), "stopped")
        self.assertFalse(plist.exists())
        self.assertEqual(self.board("stop"), "not running")


if __name__ == "__main__":
    unittest.main()
