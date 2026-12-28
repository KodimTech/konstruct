"""What `start --fix` cleans when the ticket has a run in two repos: the correction may test against the worktree of the other one."""
import unittest

from test_clean import WEB_PR, CleanBase


class Siblings(CleanBase):
    def setUp(self):
        super().setUp()
        _, _, self.web_wt = self.repo_with_run("web", "SHOP-1", WEB_PR)

    def fix(self, ticket="SHOP-1"):
        """Whether the worktrees of shop, which is corrected, and of web are still there, and why the second one stays."""
        started = self.begin("--ticket", ticket, "--fix")
        return self.wt.exists(), self.web_wt.exists(), self.why(started, self.web_wt)

    def in_lower_case(self):
        if not self.run_dir.with_name("shop-1").exists():
            self.skipTest("this disk tells shop-1 from SHOP-1, so `start` finds no run")
        return "shop-1"

    def test_the_one_that_the_correction_needs_stays(self):
        self.github(web="MERGED")
        mine, other, why = self.fix()
        self.assertEqual((mine, other), (True, True))
        self.assertIn("shop", why)

    def test_also_if_the_ticket_is_written_in_lower_case(self):
        """macOS opens the same run, by another path."""
        ticket = self.in_lower_case()
        self.github(web="MERGED")
        mine, other, why = self.fix(ticket)
        self.assertEqual((mine, other), (True, True), "the worktree that the correction needs is gone")
        self.assertIn("shop", why)

    def test_both_go_when_there_is_nothing_left_to_fix(self):
        self.github(shop="MERGED", web="MERGED")
        self.assertEqual(self.fix(), (False, False, None))
        self.assertEqual(self.fix(), (False, False, None))

    def test_both_go_in_lower_case_too(self):
        ticket = self.in_lower_case()
        self.github(shop="MERGED", web="MERGED")
        self.assertEqual(self.fix(ticket), (False, False, None))


if __name__ == "__main__":
    unittest.main()
