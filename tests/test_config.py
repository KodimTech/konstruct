"""`config`: what is checked before any work."""
import unittest

from support.base import Base


class Config(Base):
    def test_push_needs_a_remote_and_paths_are_required(self):
        self.config["allow"]["push"] = True
        self.config["human_review"] = {"max_lines": 400, "path": []}
        self.save_config()
        out = self.k("config", refused="`push` needs `repo.remote`")["refused"]
        self.assertIn("human_review.paths", out)

    def test_every_permission_needs_an_answer(self):
        self.config["allow"]["thread_replies"] = None  # as in the template: never asked
        del self.config["allow"]["issue_create"]
        self.save_config()
        self.k("config", refused="thread_replies, issue_create must be true or false")
        self.config["allow"] = ["push"]
        self.save_config()
        self.k("config", refused="must be true or false")

    def test_unknown_permissions_and_commands(self):
        self.config["allow"].update(pr=True, merge=True)
        self.config["commands"]["gate"] = ["lint"]
        self.save_config()
        out = self.k("config", refused="unknown ['merge']")["refused"]
        self.assertIn("`pr` needs `push`", out)
        self.assertIn("`lint`, which has no command", out)

    def test_copilot_fixes_is_ask_or_allowed_and_may_be_missing(self):
        self.config["rules"]["copilot_fixes"] = "always"
        self.save_config()
        self.k("config", refused="rules.copilot_fixes must be `ask` or `allowed`")
        del self.config["rules"]  # a contract written before it existed
        self.save_config()
        self.k("config")

    def test_folders_the_team_does_not_want_stay_out_of_git(self):
        self.config["repo"]["local_only"] = [".kickoff"]
        self.save_config()
        (self.repo / ".kickoff").mkdir()
        (self.repo / ".kickoff/prd.md").write_text("x")
        self.k("config")
        self.k("config")
        self.assertNotIn(".kickoff", self.git("status", "--porcelain"))
        self.assertEqual((self.repo / ".git/info/exclude").read_text().count("/.kickoff/"), 1)
        self.config["repo"]["local_only"] = ["src"]
        self.save_config()
        self.k("config", refused="valid folders")


class Graphify(Base):
    def test_is_upgraded_and_builds_the_graph_once(self):
        graph = self.repo / "graphify-out/graph.json"
        out = self.k("config")
        self.assertEqual((out["graph"], out["graphify"]), (str(graph), {"version": "9.9", "not_upgraded": None}))
        self.assertEqual((self.tmp / "upgrades").read_text(), "tool upgrade graphifyy\n")
        self.k("config")
        self.assertEqual(graph.read_text(), "calc.py\n")  # present: checking does not rebuild it
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual((self.repo / ".git/info/exclude").read_text().count("graphify-out"), 1)
        for name in ("uv", "pipx"):
            self.tool(name, "#!/bin/sh\necho offline >&2; exit 1\n")
        self.assertEqual(self.k("config")["graphify"]["not_upgraded"], "offline")  # never stops the work

    def test_is_required(self):
        self.tool("graphify", "#!/bin/sh\necho broken >&2; exit 1\n")
        self.k("start", "--ticket", "SHOP-3", refused="built no graph: broken")
        self.assertEqual(self.git("worktree", "list").count("\n"), 0)
        self.graphify.unlink()
        self.env["PATH"] = "/usr/bin:/bin"
        self.k("config", refused="graphify is not installed")


if __name__ == "__main__":
    unittest.main()
