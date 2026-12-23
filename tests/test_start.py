"""`start`: a new run, one that goes on, and what is left of the old ones."""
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
        self.repair("build", "--pr-comments", decision="change it")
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
