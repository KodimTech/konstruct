"""What `start` answers when it resumes a delivered run whose worktree is still there."""
import unittest

from test_clean import CleanBase


class Resume(CleanBase):
    def test_a_graph_that_fails_is_still_refused(self):
        """Only a worktree that another session deleted meanwhile excuses it."""
        self.tool("graphify", "#!/bin/sh\necho broken >&2\nexit 1\n")
        self.k("start", "--ticket", "SHOP-1", "--fix", refused="built no graph: broken")

    def test_the_run_has_its_real_name(self):
        """With the other one, `clean` would leave the worktree and say that there was none."""
        if not self.run_dir.with_name("shop-1").exists():
            self.skipTest("this disk tells shop-1 from SHOP-1, so `start` finds no run")
        started = self.k("start", "--ticket", "shop-1", "--fix")
        self.assertEqual(started["run"], str(self.run_dir))


if __name__ == "__main__":
    unittest.main()
