"""A change here that needs another repo, and the other way round."""
import json
import unittest

from support.base import AC1, TEST, Base


class Companions(Base):
    def setUp(self):
        super().setUp()
        self.web = self.other_repo("web")
        self.config["companions"] = [{"repo": "../web", "when": ["calc.py"], "same_branch": True, "provides": "schema.graphql", "env": "SCHEMA"}]
        self.save_config()

    def web_run(self, branch="feat/fee", pr=None):
        """The same ticket in the other repo, as its own run leaves it. Returns its worktree."""
        run, wt = self.tmp / "home/runs/web-1/SHOP-1", self.tmp / "web-wt"
        run.mkdir(parents=True)
        self.git("worktree", "add", "-q", "-b", "feat/fee", str(wt), cwd=self.web)
        (run / "state.json").write_text(json.dumps({"repo": str(self.web), "ticket": "shop-1", "status": "running", "updated": "2026", "branch": branch, "pr": pr, "worktree": str(wt)}))
        return wt

    def test_change_that_needs_the_other_repo(self):
        self.assertEqual(self.start()["companions"][0]["contract"], str(self.web / "schema.graphql"))
        self.to_approve()
        need = self.k("risk")["needs"][0]
        self.assertEqual((need["name"], need["branch"], need["files"]), ("web", "feat/fee", ["calc.py"]))
        self.web_run()
        self.assertEqual(len(self.k("risk")["needs"]), 1)  # started, still without a pull request
        self.k("companion", "--name", "web", refused="one of")
        self.k("companion", "--name", "api", "--pr", "https://x", refused="needs nothing from api")
        self.k("companion", "--name", "web", "--user-decision", self.text("only comments changed"))
        self.assertEqual(self.k("risk")["needs"], [])
        self.commit()
        self.finish("safe")

    def test_a_pull_request_there_settles_it(self):
        self.to_approve()
        self.web_run(pr="https://github.com/a/web/pull/1")
        self.assertEqual(self.k("risk")["needs"], [])

    def test_uses_the_code_of_the_same_ticket(self):
        wt = self.web_run(branch="feat/other")
        there = self.start()["companions"][0]
        self.assertEqual((there["contract"], there["at"], there["run"]["branch"]), (str(wt / "schema.graphql"), "feat/fee", "feat/other"))
        self.k("stage", "intake", "start")
        self.artifact("brief.md", "# T\nAC1")
        self.k("branch", "--name", "feat/fee", refused="branch feat/other")
        self.k("branch", "--name", "feat/other")
        self.k("stage", "intake", "done")
        self.k("stage", "spec", "start")
        (self.wt / "test_fee.py").write_text(TEST.format(expected=10))
        self.criteria({**AC1, "run": f'echo "$SCHEMA"; {AC1["run"]}', "red_match": str(wt)})
        self.assertTrue(self.k("check", "red")["ok"])  # its commands read that contract

    def test_green_runs_again_when_the_contract_changes(self):
        log = self.tmp / "runs"
        self.to_build(run=f"echo AC1 >> {log}; {AC1['run']}")
        self.assertTrue(self.build()["ok"])
        (self.web / "schema.graphql").write_text("type Query { b: Int }\n")
        log.write_text("")
        self.assertTrue(self.k("check", "green")["ok"])
        self.assertEqual(log.read_text().split(), ["AC1"])

    def test_teammate_without_the_other_repo(self):
        self.config["companions"][0]["repo"] = "../gone"
        self.save_config()
        self.assertIsNone(self.start()["companions"][0]["path"])
        self.config["companions"] = [{"repo": "../web"}]
        self.save_config()
        self.k("config", refused="`when` or `provides`")


if __name__ == "__main__":
    unittest.main()
