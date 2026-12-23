"""A run that starts from the branch of another pull request (`start --base`)."""
import unittest

from support import github
from support.base import Base


class Stacked(Base):
    def setUp(self):
        super().setUp()
        self.mate = self.add_origin()  # the blocking ticket is only on the remote
        self.git("checkout", "-qb", "feat/pay", cwd=self.mate)
        (self.mate / "pay.py").write_text("x = 1\n")
        self.git("add", "-A", cwd=self.mate)
        self.git("commit", "-qm", "pay", cwd=self.mate)
        self.git("push", "-q", "origin", "feat/pay", cwd=self.mate)
        self.config["human_review"]["paths"] = ["**/pay.py"]
        self.save_config()

    def start_on(self, base, *flags, refused=None):
        return self.k("start", "--ticket", "SHOP-1", "--base", base, *flags, refused=refused)

    def test_needs_a_branch_of_the_remote(self):
        for missing in ("feat/nope", "feat/*", "pay", ""):
            self.start_on(missing, refused=f"`{missing}` is not a branch of origin")
        self.k("start", "--pr", "https://github.com/acme/shop/pull/7", "--base", "feat/pay", refused="--base is for a ticket")
        self.config["repo"]["remote"] = None
        self.save_config()
        self.start_on("feat/pay", refused="needs `repo.remote`")
        self.assertEqual((self.k("list"), self.git("worktree", "list").count("\n"), self.git("for-each-ref", "refs/konstruct")), ([], 0, ""))

    def test_starts_from_that_branch(self):
        s = self.enter(self.start_on("feat/pay"))["state"]
        self.assertEqual((s["base"], s["base_sha"], s["stacked"]), ("feat/pay", self.git("rev-parse", "HEAD", cwd=self.mate), True))
        self.assertTrue((self.wt / "pay.py").exists())
        self.assertEqual(self.start_on("feat/pay")["mode"], "resume")
        self.start_on("main", refused="starts from `feat/pay`, not from `main`")
        self.artifact("brief.md", "# T\nAC1")
        self.k("branch", "--name", "feat/pay", refused="is the base of this run")

    def test_the_pr_says_which_one_it_depends_on(self):
        self.start_on("feat/pay")
        self.to_approve()  # resumes it without --base
        self.assertEqual(self.k("risk")["reasons"], [])  # pay.py is of the other pull request
        self.commit()
        self.finish("safe", refused="must start with the line `Depends on <PR URL>`")
        for wrong in ("[#6](https://github.com/acme/shop/pull/6)", "`main`", "https://github.com/acme/shop/pull/6 and more"):
            self.artifact("pr.md", f"Depends on {wrong}\n\nx")
            self.finish("safe", refused="must start with the line `Depends on <PR URL>`")
        self.artifact("pr.md", "Depends on https://github.com/acme/shop/pull/6\n\nx")
        self.finish("safe", refused="is not of this repo")  # the remote is a folder

        self.git("remote", "set-url", "origin", "https://github.com/acme/shop.git")
        self.git("config", f"url.{self.bare}.insteadOf", "https://github.com/acme/shop.git")
        self.tool("gh", f"""#!/bin/sh
case "$*" in
  *viewerPermission*) cat {self.tmp}/origin.json;;
  *"repos/acme/shop") echo '{{"full_name": "acme/shop"}}';;
  *) echo 'gh: Not Found (HTTP 404)' >&2; exit 1;;
esac
""")
        self.artifact("pr.md", "Depends on https://github.com/acme/api/pull/6\n\nx")
        self.finish("safe", refused="is not of this repo")
        self.artifact("pr.md", "Depends on https://github.com/acme/shop/pull/6\n\nx")
        for branch, fork, why in (("feat/other", False, "is not the pull request of `feat/pay`"), ("feat/pay", True, "is not the pull request of `feat/pay`"),
                                  (None, False, "cannot read"), ("feat/pay", False, None)):
            (self.tmp / "origin.json").write_text(github.origin(branch, title="Pay", state="MERGED", fork=fork))
            self.finish("safe", refused=why)
        self.assertEqual(self.k("show")["depends_on"], "https://github.com/acme/shop/pull/6")

    def test_restart_forgets_the_branch(self):
        self.enter(self.start_on("feat/pay"))
        self.k("clean")
        self.start_on("feat/nope", "--restart", refused="is not a branch of origin")
        self.assertEqual(self.k("show")["status"], "abandoned")  # the old run is still in its place
        s = self.k("start", "--ticket", "SHOP-1", "--restart")["state"]
        self.assertEqual((s["base"], s["base_sha"], s.get("stacked")), ("main", self.git("rev-parse", "main"), None))


if __name__ == "__main__":
    unittest.main()
