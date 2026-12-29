"""`start`: a new run, one that goes on, and what is left of the old ones."""
import json
import shutil
import unittest

from support.base import Base


class Start(Base):
    def test_copies_only_ignored_files_and_resumes(self):
        self.assertEqual(self.start()["copied"], [".env"])
        self.assertEqual(self.start()["mode"], "resume")

    def test_failed_start_leaves_nothing_behind(self):
        self.config["worktree"]["copy"] = ["/etc/hosts"]
        self.save_config()
        self.k("start", "--ticket", "SHOP-1", refused="worktree.copy")
        self.config["worktree"]["copy"] = []
        self.save_config()
        self.assertEqual(self.start()["mode"], "new")

    def test_each_run_has_its_own_graph(self):
        self.intake()
        graph = self.run_dir / "graph/graph.json"
        self.assertEqual(self.k("start", "--ticket", "SHOP-1")["graph"], str(graph))
        self.assertNotIn("extra.py", graph.read_text())
        self.spec()
        self.k("stage", "spec", "done")
        (self.wt / "extra.py").write_text("")
        self.build()
        self.k("stage", "build", "done")
        self.assertIn("extra.py", graph.read_text())  # reviewers see the change
        self.assertNotIn("graph", self.git("status", "--porcelain", cwd=self.wt))
        self.git("checkout", "-q", ".", cwd=self.wt)
        self.git("clean", "-fdq", cwd=self.wt)
        self.k("clean")
        self.assertFalse(graph.exists())

    def test_history_keeps_abandoned_and_restarted_runs(self):
        self.intake()
        self.k("clean")
        self.assertEqual(self.k("show")["status"], "abandoned")
        self.k("start", "--ticket", "SHOP-1", refused="--restart")
        self.k("start", "--ticket", "SHOP-1", "--restart")
        self.assertEqual(sorted(r["status"] for r in self.k("list")), ["abandoned", "running"])


class History(Base):
    """What every run leaves in ~/.konstruct, for whoever reads it later."""
    GUIDE = [{"kind": "decide", "title": "t", "why": "w", "where": ["calc.py:1"], "options": [{"label": "a", "fix": False, "recommended": True}, {"label": "b", "fix": True}]}]

    def deliver(self):
        """A run that needs a person."""
        self.to_approve()
        self.commit()
        self.artifact("guide.json", self.GUIDE)
        self.finish("human", "--pr", "https://example.com/pr/1", "--reason", self.text("mine"))

    def test_a_run_keeps_the_same_data(self):
        self.deliver()
        s = self.k("show")
        self.assertLessEqual({"ticket", "url", "title", "repo", "repo_name", "worktree", "branch", "base", "base_sha", "config", "round", "reopened", "status", "created", "updated",
                                  "stages", "events", "locked", "spec", "tree", "accepted", "pr", "classification", "reasons", "needs", "guide", "guide_tree", "delivered"}, set(s))
        self.assertEqual((s["guide"], s["guide_tree"], s["reasons"], s["pr"]), ([{"kind": "decide", "title": "t"}], s["tree"], ["mine"], "https://example.com/pr/1"))
        self.assertEqual({(x["status"], x["note"]) for x in s["stages"].values()}, {("done", "It works.")})
        self.assertLessEqual({"at", "stage", "kind", "round", "text"}, set(s["events"][-1]))
        self.assertLessEqual({"brief.md", "spec.md", "spec.json", "build.md", "security.md", "review.md", "pr.md", "guide.json", "guide-code.json", "check-red.json", "check-green.json"},
                             {p.name for p in self.run_dir.iterdir()})
        self.assertIn("return x * 10", json.loads((self.run_dir / "guide-code.json").read_text())["calc.py"])

    def test_the_old_ones_are_not_touched(self):
        self.deliver()
        self.artifact("answers.json", {"t1": {"0": {"label": "a"}}})  # what a person answered in the last version
        (self.run_dir / "qa").mkdir()
        (self.run_dir / "qa/AC1.webm").write_bytes(b"video")
        files = lambda: {p: p.read_bytes() for p in self.run_dir.rglob("*") if p.is_file() and not p.name.endswith("lock")}
        before = files()
        self.k("start", "--ticket", "SHOP-2")
        self.assertEqual(files(), before)
        self.assertEqual({(r["ticket"], r["status"], r["classification"]) for r in self.k("list")}, {("SHOP-2", "running", None), ("SHOP-1", "done", "human")})
        self.assertEqual(self.k("show")["pr"], "https://example.com/pr/1")

    def test_the_client_and_project_of_each_repo(self):
        path = self.tmp / "home/projects.json"
        path.write_text(json.dumps({"/web": {"client": "Acme", "project": "Store", "merge": True}}))
        self.assertIsNone(self.k("place")["place"])
        self.k("place", "--client", "Acme", refused="go together")
        self.k("place", "--client", "Acme", "--project", "Back")
        self.assertEqual(self.k("place")["known"], [{"client": "Acme", "project": "Back"}, {"client": "Acme", "project": "Store"}])
        self.assertEqual(json.loads(path.read_text()), {"/web": {"client": "Acme", "project": "Store", "merge": True}, str(self.repo): {"client": "Acme", "project": "Back"}})


class Fix(Base):
    """`start --fix`: only for what was delivered."""
    TICKET = ("start", "--ticket", "SHOP-1")

    def test_needs_a_delivered_run(self):
        self.k(*self.TICKET, "--fix", refused="no run here")
        self.k(*self.TICKET, "--fix", "--restart", refused="only with --pr")
        self.assertEqual((self.k("list"), len(self.git("worktree", "list").splitlines())), ([], 1))
        self.start()
        self.k(*self.TICKET, "--fix", refused="never delivered")

    def test_resumes_a_delivered_run(self):
        self.to_approve()
        self.commit()
        self.finish("safe", "--pr", "https://example.com/pr/1")
        self.k(*self.TICKET, refused="was already delivered: `/konstruct:fix SHOP-1`")
        self.assertEqual(self.k(*self.TICKET, "--fix")["mode"], "resume")
        self.repair("--pr-comments", decision="change it")
        out = self.k(*self.TICKET, "--fix")  # a correction left half way
        self.assertEqual((out["mode"], out["state"]["status"], out["state"]["ask"], out["state"]["reopened"]), ("resume", "running", False, 1))
        self.k(*self.TICKET, refused="is being corrected: `/konstruct:fix SHOP-1`")
        self.k("clean")
        self.k(*self.TICKET, "--fix", refused="use --pr 'https://example.com/pr/1' --restart")


class Remote(Base):
    def test_starts_from_the_remote_and_the_pr_is_required(self):
        mate = self.add_origin()  # a teammate moves main: the run must start from there
        self.git("commit", "-q", "--allow-empty", "-m", "newer", cwd=mate)
        self.git("push", "-q", "origin", "main", cwd=mate)
        self.config["allow"].update(push=True, pr=True)
        self.save_config()
        self.to_approve()
        self.assertEqual(self.k("show")["base_sha"], self.git("rev-parse", "HEAD", cwd=mate))
        self.commit()
        self.finish("safe", refused="--pr <url>")
        self.finish("safe", "--pr", "https://example.com/pr/1")

    def test_another_fetch_does_not_change_the_base(self):
        """Another session fetches its own branch right after ours."""
        mate, main = self.add_origin(), self.git("rev-parse", "HEAD")
        self.git("checkout", "-qb", "other", cwd=mate)
        self.git("commit", "-q", "--allow-empty", "-m", "theirs", cwd=mate)
        self.git("push", "-q", "origin", "other", cwd=mate)
        real = shutil.which("git")
        self.tool("git", f"""#!/bin/sh
{real} "$@" || exit
case "$*" in *" fetch "*) {real} -C {self.repo} fetch -q origin other;; esac
""")
        self.assertEqual(self.start()["state"]["base_sha"], main)
        self.assertEqual(self.git("for-each-ref", "refs/konstruct"), "")


if __name__ == "__main__":
    unittest.main()
