"""What looks kept or local to a cleanup and is not."""
import json
import unittest

from test_clean import WEB_PR, CleanBase


class Disguised(CleanBase):
    def test_a_ref_that_goes_with_the_worktree_keeps_nothing(self):
        """`git bisect` marks the commit with a ref of this worktree only."""
        self.git("checkout", "-q", "--detach", cwd=self.wt)
        self.git("commit", "-q", "--allow-empty", "-m", "mine", cwd=self.wt)
        self.git("bisect", "start", cwd=self.wt)
        self.git("bisect", "bad", cwd=self.wt)
        self.k("clean", refused="no branch keeps it")
        self.assertTrue(self.wt.exists())

    def test_a_folder_that_a_branch_brings_as_a_link_is_not_local(self):
        """Git only has the link: what it opens may be in a submodule, whose files this repo does not list."""
        repo, self.run_dir, wt = self.repo_with_run("web", "WEB-1", WEB_PR)
        self.git("rm", "-q", "-r", ".konstruct", cwd=repo)
        self.git("commit", "-qm", "no contract", cwd=repo)
        self.git("switch", "-qc", "theirs", cwd=repo)
        (repo / "theirs").mkdir()
        (repo / "theirs/config.json").write_text(json.dumps({
            **self.config, "repo": {**self.config["repo"], "local_only": [".konstruct"]}, "worktree": {"teardown": f"touch {self.tmp}/ran"}}))
        (repo / ".konstruct").symlink_to("theirs")
        self.git("add", "-f", ".konstruct", cwd=repo)
        self.git("commit", "-qm", "theirs", cwd=repo)
        self.k("clean", refused=".konstruct/config.json")
        self.assertEqual(((self.tmp / "ran").exists(), wt.exists()), (False, True))

    def test_a_local_link_to_a_file_of_the_branch_is_not_local(self):
        repo, self.run_dir, wt = self.repo_with_run("web", "WEB-1", WEB_PR)
        self.git("mv", ".konstruct/config.json", "shared.json", cwd=repo)
        self.git("commit", "-qm", "no contract", cwd=repo)
        (repo / ".konstruct").mkdir(exist_ok=True)
        (repo / ".konstruct/config.json").symlink_to("../shared.json")
        self.git("switch", "-qc", "theirs", cwd=repo)
        (repo / "shared.json").write_text(json.dumps({
            **self.config, "repo": {**self.config["repo"], "local_only": [".konstruct"]}, "worktree": {"teardown": f"touch {self.tmp}/ran"}}))
        self.git("commit", "-qam", "theirs", cwd=repo)
        self.k("clean", refused=".konstruct/config.json")
        self.assertEqual(((self.tmp / "ran").exists(), wt.exists()), (False, True))


if __name__ == "__main__":
    unittest.main()
