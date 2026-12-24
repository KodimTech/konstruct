"""`check mutate`: it breaks the code on purpose, and always puts it back."""
import signal
import subprocess
import sys
import time
import unittest

from support.base import AC1, CLI, ROOT, Base

sys.path.insert(0, str(ROOT / "scripts"))
import konstruct


class Mutations(Base):
    def setUp(self):
        super().setUp()
        self.to_verify()
        self.calc = self.wt / "calc.py"
        self.before = self.calc.read_text()

    def test_surviving_mutation_blocks_and_code_is_restored(self):
        out = self.mutate(old="// 100", new="/ 100")  # 10.0 == 10: the test does not notice
        self.assertIn("survived", out["failed"][0]["why"])
        self.assertEqual(self.calc.read_text(), self.before)
        self.k("stage", "verify", "done", "--verdict", "approved", refused="did not pass")

    def test_cannot_mutate_the_test_or_leave_the_worktree(self):
        for file, why in (("test_fee.py", "not the test"), ("./test_fee.py", "not the test"), ("../../shop/calc.py", "outside")):
            self.artifact("mutations.json", [{"ac": "AC1", "file": file, "old": "10", "new": "11"}])
            self.k("check", "mutate", refused=why)

    def test_bad_mutations_are_refused(self):
        (self.wt / "latin.py").write_bytes(b"a = '\xe9'\n")
        self.artifact("mutations.json", [{"ac": "AC1", "file": "latin.py", "old": "a", "new": "b"}])
        self.k("check", "mutate", refused="not UTF-8")
        self.artifact("mutations.json", [{"ac": "AC1", "file": "calc.py"}])
        self.k("check", "mutate", refused="needs `file`")

    # --- without running anything twice

    def count_runs(self, script=""):
        """The criterion's command leaves a line per run. `script`: what it does before the tests."""
        log = self.tmp / "runs"
        self.criteria({**AC1, "run": f"echo x >> {log}; {script} {AC1['run']}"})
        return lambda: len(log.read_text().splitlines())

    def test_noticed_mutations_are_not_repeated(self):
        runs = self.count_runs()
        self.assertEqual(self.mutate()["reused"], 0)
        first = runs()
        self.assertEqual(self.mutate()["reused"], 1)
        self.assertEqual(runs(), first)
        test = self.wt / "test_fee.py"
        test.write_text(test.read_text() + "# changed\n")
        self.assertEqual(self.mutate()["reused"], 0)
        self.calc.write_text(self.before + "# changed\n")
        self.assertEqual(self.mutate()["reused"], 0)

    def test_survivors_are_repeated(self):
        self.mutate(old="// 100", new="/ 100")
        self.assertEqual(self.mutate(old="// 100", new="/ 100")["reused"], 0)

    def test_failing_before_any_test_is_not_noticing(self):
        self.count_runs("grep -q 'x \\* 10 ' calc.py || exit 1;")  # the app does not start with the code broken
        out = self.mutate()
        self.assertFalse(out["ok"])
        self.assertIn("before running any test", out["failed"][0]["why"])

    def test_fresh_green_leaves_one_run_before_mutating(self):
        log = self.tmp / "runs"
        two = [{**AC1, "id": i, "run": f"echo {i} >> {log}; {AC1['run']}"} for i in ("AC1", "AC2")]
        self.criteria(*two)
        self.artifact("mutations.json", [{"ac": i, "file": "calc.py", "old": "* 10", "new": "* 11"} for i in ("AC1", "AC2")])
        self.assertTrue(self.k("check", "green")["ok"])
        log.unlink()
        self.assertTrue(self.k("check", "mutate")["ok"])
        self.assertEqual(log.read_text().split(), ["AC1", "AC1", "AC2"])
        self.calc.write_text(self.before + "# changed\n")
        log.unlink()
        self.assertTrue(self.k("check", "mutate")["ok"])
        self.assertEqual(log.read_text().split(), ["AC1", "AC2", "AC1", "AC2"])

    def test_a_command_that_vanished_for_a_moment_is_tried_again(self):
        self.criteria({**AC1, "run": f"[ -f {self.tmp}/there ] || {{ touch {self.tmp}/there; exit 127; }}; {AC1['run']}"})
        self.assertTrue(self.k("check", "green")["ok"])
        (self.tmp / "there").unlink()
        self.assertTrue(self.mutate()["ok"])

    def test_side_by_side_breaks_copies(self):
        self.edit_state(config={**self.k("show")["config"], "limits": {"repair_rounds": 1, "command_timeout": 20, "parallel": 3}})
        marks = self.tmp / "marks"
        marks.mkdir()  # each command waits for another one: alone it would never end well
        wait = f"touch {marks}/$$; for i in $(seq 100); do [ $(ls {marks} | wc -l) -gt 1 ] && break; sleep 0.1; done; [ $(ls {marks} | wc -l) -gt 1 ] || exit 3"
        self.criteria(*({**AC1, "id": i, "run": f"{wait}; {AC1['run']}"} for i in ("AC1", "AC2")))
        self.assertTrue(self.k("check", "green")["ok"])
        for mark in marks.iterdir():
            mark.unlink()
        self.artifact("mutations.json", [{"ac": i, "file": "calc.py", "old": old, "new": new} for i, old, new in (("AC1", "* 10", "* 11"), ("AC2", "// 100", "/ 100"), ("AC2", "* 10", "* 12"))])
        (marks / "first").touch()  # the run with the code intact goes alone
        out = self.k("check", "mutate")
        self.assertEqual((out["passed"], out["total"], out["failed"][0]["old"]), (2, 3, "// 100"))
        self.assertEqual(self.calc.read_text(), self.before)

    def test_killed_side_by_side_stops_at_once(self):
        self.edit_state(config={**self.k("show")["config"], "limits": {"repair_rounds": 1, "command_timeout": 60, "parallel": 2}})
        self.criteria({**AC1, "run": f"touch {self.tmp}/on; sleep 50"})
        p = subprocess.Popen([sys.executable, str(CLI), "check", "green", "--run", str(self.run_dir)], env=self.env, stdout=subprocess.DEVNULL)
        while not (self.tmp / "on").exists():
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=10)

    def test_code_that_does_not_load_is_not_noticed(self):
        out = self.mutate(old="def fee", new="import nowhere\ndef fee")
        self.assertIn("before running any test", out["failed"][0]["why"])

    def side_by_side(self, kind):
        self.edit_state(config={**self.k("show")["config"], "limits": {"repair_rounds": 1, "command_timeout": 60, "parallel": 2}})
        return subprocess.Popen([sys.executable, str(CLI), "check", kind, "--run", str(self.run_dir)], env=self.env, stdout=subprocess.DEVNULL)

    def wait_for(self, condition):
        for _ in range(300):
            if condition():
                return
            time.sleep(0.05)
        self.fail("it never happened")

    def test_nothing_starts_after_stopping(self):
        self.criteria({**AC1, "run": f"[ -f {self.tmp}/on ] && sleep 50; touch {self.tmp}/on; exit 127"})
        p = self.side_by_side("green")
        self.wait_for((self.tmp / "on").exists)
        time.sleep(0.5)  # now it waits to try again
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=10)

    def test_what_finishes_first_is_kept_first(self):
        slow = {"ac": "AC1", "file": "calc.py", "old": "return", "new": "__import__('time').sleep(40)\n    return"}
        self.artifact("mutations.json", [slow, {"ac": "AC1", "file": "calc.py", "old": "* 10", "new": "* 11"}])
        p = self.side_by_side("mutate")
        try:
            self.wait_for((self.run_dir / "check-mutate.json").exists)
            self.assertIn("* 11", (self.run_dir / "check-mutate.json").read_text())
        finally:
            p.send_signal(signal.SIGTERM)
            p.wait(timeout=10)

    def test_a_killed_check_goes_on_where_it_was(self):
        slow = {"ac": "AC1", "file": "calc.py", "old": "return", "new": "__import__('time').sleep(9)\n    return"}
        fast = {"ac": "AC1", "file": "calc.py", "old": "* 10", "new": "* 11"}
        self.artifact("mutations.json", [fast, slow])
        p = subprocess.Popen([sys.executable, str(CLI), "check", "mutate", "--run", str(self.run_dir)], env=self.env, stdout=subprocess.DEVNULL)
        while "sleep" not in self.calc.read_text():
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        p.wait()
        self.k("stage", "verify", "done", "--verdict", "approved", refused="did not pass")
        self.artifact("mutations.json", [fast])
        self.assertEqual(self.k("check", "mutate")["reused"], 1)

    def test_knows_when_a_runner_ran_tests(self):
        for out in ("77 runs, 470 assertions, 1 failures, 0 errors", "49 examples, 1 failure", "Ran 1 test in 0.1s",
                    "\x1b[1mTests:\x1b[22m  \x1b[31m1 failed\x1b[39m, 3 total", "=== 2 failed in 0.1s ===", " Tests  1 failed | 2 passed (3)", "Tests:       2 passed, 2 total"):
            self.assertTrue(konstruct.tests_ran(out), out)
        for out in ("0 runs, 0 assertions", "0 examples, 0 failures, 1 error occurred outside of examples", "Rails is not currently installed",
                    "Test Suites: 1 failed, 1 total\nTests:       0 total", "Tests:       1 skipped, 1 total", " Test Files  1 failed (1)\n      Tests  no tests", "1 error in 0.1s",
                    "ERROR: calc (unittest.loader._FailedTest.calc)\nRan 1 test in 0.000s"):
            self.assertFalse(konstruct.tests_ran(out), out)

    # --- while the file is broken

    def slow_check(self):
        """Starts a mutation check and returns it once the file is broken."""
        self.artifact("mutations.json", [{"ac": "AC1", "file": "calc.py", "old": "return", "new": "__import__('time').sleep(3)\n    return"}])
        p = subprocess.Popen([sys.executable, str(CLI), "check", "mutate", "--run", str(self.run_dir)], env=self.env, stdout=subprocess.DEVNULL)
        for _ in range(200):
            if self.calc.read_text() != self.before:
                return p
            time.sleep(0.05)
        self.fail("the mutation was never applied")

    def stop_check(self, sig):
        p = self.slow_check()
        p.send_signal(sig)
        p.wait()

    def test_one_check_at_a_time(self):
        p = self.slow_check()
        self.k("check", "green", refused="still running")
        self.k("stage", "verify", "done", "--verdict", "changes", refused="still running")
        p.wait()
        self.assertEqual(self.calc.read_text(), self.before)

    def test_leftover_mutation_never_eats_later_work(self):
        self.stop_check(signal.SIGKILL)
        self.k("stage", "verify", "done", "--verdict", "changes")  # restored here, before the builder starts
        self.assertEqual(self.calc.read_text(), self.before)
        self.repair("build")
        self.assertTrue(self.build("def fee(x):\n    return x // 10  # new work\n")["ok"])
        self.assertIn("new work", self.calc.read_text())

    def test_edited_file_is_not_restored(self):
        self.stop_check(signal.SIGKILL)
        self.calc.write_text("mine")
        self.k("stage", "verify", "done", "--verdict", "changes", refused="read-only")
        self.assertEqual(self.calc.read_text(), "mine")

    def test_killed_check_restores_the_file(self):
        for sig in (signal.SIGTERM, signal.SIGHUP):
            self.stop_check(sig)
            self.assertEqual(self.calc.read_text(), self.before)


if __name__ == "__main__":
    unittest.main()
