"""`trial`: what init runs to prove that a new worktree works. And `clean`, which undoes it."""
import http.client
import subprocess
import sys
import unittest

from support.base import Base

SERVER = f"{sys.executable} -m http.server --bind 127.0.0.1"


class WithSetup(Base):
    """A repo whose worktrees need a setup and a teardown."""

    def setUp(self):
        super().setUp()
        self.config["worktree"].update(setup="test -f .env && echo x > .env.local", teardown=f"cat .env.local > {self.tmp}/dropped")
        self.config["commands"]["test_one"] = f"{sys.executable} {{path}}"
        self.save_config()
        (self.repo / ".gitignore").write_text("__pycache__/\n.env\n.env.local\n")
        self.git("commit", "-qam", "ignore")


class Trial(WithSetup):
    def trial(self, *services, refused=None):
        self.config["qa"] = {"enabled": True, "services": services}
        self.save_config()
        out = self.k("trial", "--test", "calc.py", refused=refused)
        self.assertFalse((self.tmp / "worktrees/shop/konstruct-trial").exists())
        self.assertEqual(self.git("worktree", "list").count("\n"), 0)
        return out

    def test_prepares_tests_serves_and_undoes(self):
        self.other_repo("api")
        out = self.trial({"name": "api", "repo": "../api", "run": f"pwd > {self.tmp}/api-ran; {SERVER} {{api}}", "url": "http://localhost:{api}/"},
                         {"name": "web", "run": f"echo {{api}} {{web}} > {self.tmp}/web-ran; {SERVER} {{web}}", "url": "http://127.0.0.1:{web}/calc.py"})
        self.assertTrue(out["ok"], out)
        self.assertEqual([x["step"] for x in out["steps"]], ["setup", "test_one", "services", "browser", "teardown"])
        self.assertEqual((self.tmp / "api-ran").read_text().strip(), str(self.tmp / "api"))
        api, web = (self.tmp / "web-ran").read_text().split()  # one service can point to another
        self.assertNotEqual(api, web)
        self.assertTrue((self.tmp / "dropped").exists())
        for port in (api, web):  # nothing stays running
            with self.assertRaises(OSError):
                http.client.HTTPConnection("127.0.0.1", int(port), timeout=1).connect()

    def test_says_what_failed(self):
        self.config["worktree"]["setup"] = "echo no database; exit 3"
        out = self.trial({"name": "web", "run": "touch never", "url": "http://localhost:{web}"})
        self.assertEqual((out["ok"], out["steps"][0]["exit"], out["steps"][0]["output"]), (False, 3, "no database\n"))
        self.assertEqual([x["step"] for x in out["steps"]], ["setup", "teardown"])
        self.config["worktree"]["setup"] = "echo 1 > .env.local; echo '#' >> calc.py"  # would end in every PR
        out = self.trial({"name": "web", "run": "echo boom; exit 4", "url": "http://localhost:{web}"})
        self.assertEqual(out["changed_files"], ["M calc.py"])
        self.assertIn("ended with 4\nboom", out["steps"][2]["output"])

    def test_the_teardown_is_proven_as_the_cleanup_will_run_it(self):
        """With what only this session has, it would work here and leave its database behind when the pull request is merged."""
        drop = self.repo / "bin/drop-db"
        drop.parent.mkdir()
        drop.write_text(f"#!/bin/sh\ntouch {self.tmp}/ran\n")
        drop.chmod(0o755)
        self.env.update(APP_DB="shop_dev", PATH=f"{drop.parent}:{self.env['PATH']}")
        self.config["worktree"]["setup"] = 'echo "$APP_DB" > .env.local'  # it does run in the session of whoever works there
        for teardown, works in {'test -n "$APP_DB"': False, "drop-db": False, 'test "$(cat .env.local)" = shop_dev && test -d "$HOME"': True}.items():
            with self.subTest(teardown):
                self.config["worktree"]["teardown"] = teardown
                self.save_config()
                out = self.k("trial")
                self.assertEqual([(x["step"], x["ok"]) for x in out["steps"]], [("setup", True), ("teardown", works)], "init proves another teardown than the one of the cleanup")
                self.assertEqual(out["ok"], works)
        self.assertFalse((self.tmp / "ran").exists(), "it ran the program of the main checkout, on its database")

    def test_a_taken_port_is_never_taken_for_the_worktree(self):
        server = "import http.server as h; s = h.HTTPServer(('127.0.0.1', 0), h.SimpleHTTPRequestHandler); print(s.server_port, flush=True); s.serve_forever()"
        other = subprocess.Popen([sys.executable, "-c", server], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=self.tmp)
        self.addCleanup(lambda: (other.kill(), other.wait(), other.stdout.close()))
        web = {"name": "web", "run": "true", "url": f"http://127.0.0.1:{other.stdout.readline().strip()}"}
        self.assertIn("Stop it first", self.trial(web)["steps"][2]["output"])
        self.other_repo("api")
        out = self.trial({**web, "repo": "../api"})  # another repo's service may be the one the user already runs
        self.assertTrue(out["steps"][2]["up"][0]["already_running"])
        self.assertIsNone(other.poll())

    def test_services_are_checked(self):
        self.trial({"name": "web", "run": "x", "url": "https://staging.example.com"}, refused="url must be local")
        self.trial({"name": "web", "run": "x"}, refused="needs name, run and url")
        self.config["qa"] = {"enabled": True}
        self.save_config()
        self.k("config", refused="qa.enabled needs qa.services")


class SetupAndClean(WithSetup):
    def test_clean_runs_teardown_and_keeps_unsaved_work(self):
        self.start()
        (self.wt / ".env.local").write_text("db_shop_1")
        (self.wt / "new.py").write_text("")
        self.k("clean", refused="uncommitted work")
        self.assertFalse((self.tmp / "dropped").exists())
        (self.wt / "new.py").unlink()
        self.config["worktree"]["teardown"], good = "echo no server; exit 1", self.config["worktree"]["teardown"]
        self.save_config()
        self.accept()
        self.k("clean", refused="no server")
        self.assertTrue(self.wt.exists())
        self.config["worktree"]["teardown"] = good
        self.save_config()
        self.accept()
        self.k("clean")
        self.assertEqual((self.tmp / "dropped").read_text(), "db_shop_1")
        self.assertFalse(self.wt.exists())

    def test_a_failed_setup_can_be_fixed_and_resumed(self):
        self.start()
        self.config["worktree"]["setup"] = "true"
        self.save_config()
        out = self.start()
        self.assertEqual((out["mode"], out["setup"], self.k("show")["config"]["worktree"]["setup"]), ("resume", "true", "true"))
        self.k("stage", "intake", "start")
        self.assertIsNone(self.start()["setup"])


if __name__ == "__main__":
    unittest.main()
