"""`check red` and `check green`: what they repeat, side by side and when they are stopped."""
import signal
import subprocess
import sys
import time
import unittest

from support.base import AC1, CLI, ROOT, Base

sys.path.insert(0, str(ROOT / "scripts"))
import konstruct


class Checks(Base):
    def setUp(self):
        super().setUp()
        self.to_review()

    def rounds(self):
        """Two criteria with a test file each, green, and back to the spec. Returns what each check ran."""
        log = self.tmp / "runs"
        (self.wt / "test_two.py").write_text((self.wt / "test_fee.py").read_text())
        self.criteria(*({"id": i, "tests": [f"{t}.py"], "guard": "it works", "run": f"echo {i} >> {log}; {sys.executable} -m unittest {t}"}
                        for i, t in (("AC1", "test_fee"), ("AC2", "test_two"))))
        self.assertTrue(self.k("check", "green")["ok"])

        def ran(kind, ok=True):
            log.write_text("")
            self.assertEqual(self.k("check", kind)["ok"], ok)
            return log.read_text().split()
        return ran

    def touch(self, name):
        path = self.wt / name
        path.write_text(path.read_text() + "# changed\n")

    def test_a_round_that_only_changes_tests_runs_each_criterion_once(self):
        ran = self.rounds()
        self.touch("test_two.py")
        self.assertEqual(ran("red"), ["AC2"])
        self.assertEqual(ran("green"), ["AC1"])  # red took it from the last green: over this code nobody had run it
        self.assertEqual(ran("red"), [])

    def test_new_code_runs_everything_again(self):
        ran = self.rounds()
        self.touch("calc.py")
        self.assertEqual(ran("red"), ["AC1", "AC2"])
        self.touch("calc.py")
        self.assertEqual(ran("green"), ["AC1", "AC2"])

    def test_a_file_that_no_criterion_names_runs_everything_again(self):
        ran = self.rounds()
        (self.wt / "helper.py").write_text("")
        self.assertEqual(ran("red"), ["AC1", "AC2"])

    def test_a_failure_or_another_command_is_never_reused(self):
        ran = self.rounds()
        (self.wt / "test_two.py").write_text("import nowhere\n")
        self.assertEqual(ran("red", ok=False), ["AC2"])
        self.assertEqual(set(ran("green", ok=False)), {"AC1", "AC2"})
        spec = (self.run_dir / "spec.json").read_text()
        self.artifact("spec.json", spec.replace("unittest test_fee", "unittest -v test_fee"))
        self.assertIn("AC1", ran("red", ok=False))

    def test_the_gate_always_runs(self):
        state = self.k("show")["config"]
        self.edit_state(config={**state, "commands": {**state["commands"], "lint": f"echo gate >> {self.tmp}/runs", "gate": ["lint"]}})
        ran = self.rounds()
        self.touch("test_two.py")
        self.touch("test_fee.py")
        self.assertEqual(ran("red"), ["AC1", "AC2"])
        self.assertEqual(ran("green"), ["gate"])

    def test_green_again_over_the_same_code_repeats_only_what_failed(self):
        up = self.tmp / "up"  # a service that both a criterion and the gate need
        state = self.k("show")["config"]
        self.edit_state(config={**state, "commands": {**state["commands"], "lint": f"echo gate >> {self.tmp}/runs; [ -f {up} ]", "gate": ["lint"]}})
        up.touch()
        ran = self.rounds()
        up.unlink()
        (self.wt / "test_two.py").write_text(f"import os, unittest\nclass T(unittest.TestCase):\n    def test_up(self):\n        self.assertTrue(os.path.exists({str(up)!r}))\n")
        self.assertEqual(ran("green", ok=False), ["AC1", "AC2", "gate"])
        self.assertEqual(ran("green", ok=False), ["AC2", "gate"])
        up.touch()
        self.assertEqual(ran("green"), ["AC2", "gate"])
        self.assertEqual(ran("green"), ["gate"])

    def test_green_takes_nothing_from_a_green_over_something_else(self):
        ran = self.rounds()
        self.touch("test_two.py")
        self.assertEqual(ran("green"), ["AC1", "AC2"])  # AC1 has not run over the code that ships
        self.touch("calc.py")
        self.assertEqual(ran("green"), ["AC1", "AC2"])
        spec = (self.run_dir / "spec.json").read_text()
        self.artifact("spec.json", spec.replace("unittest test_fee", "unittest -v test_fee"))
        self.assertIn("AC1", ran("green"))

    def test_green_takes_nothing_from_a_green_that_changed_the_code(self):
        ran = self.rounds()
        state = self.k("show")["config"]
        formatter = "grep -q formatted calc.py || echo '# formatted' >> calc.py"
        self.edit_state(config={**state, "limits": {**state["limits"], "parallel": 1}, "commands": {**state["commands"], "lint": formatter, "gate": ["lint"]}})
        self.touch("calc.py")
        self.assertEqual(ran("green", ok=False), ["AC1", "AC2"])
        self.assertEqual(ran("green"), ["AC1", "AC2"])  # they ran before the formatter changed the code

    def test_a_command_that_vanished_for_a_moment_is_tried_again(self):
        self.criteria({**AC1, "run": f"[ -f {self.tmp}/there ] || {{ touch {self.tmp}/there; exit 127; }}; {AC1['run']}"})
        self.assertTrue(self.k("check", "green")["ok"])

    def test_side_by_side_runs_them_at_once(self):
        self.edit_state(config={**self.k("show")["config"], "limits": {"repair_rounds": 1, "command_timeout": 20, "parallel": 3}})
        marks = self.tmp / "marks"
        marks.mkdir()  # each command waits for another one: alone it would never end well
        wait = f"touch {marks}/$$; for i in $(seq 100); do [ $(ls {marks} | wc -l) -gt 1 ] && break; sleep 0.1; done; [ $(ls {marks} | wc -l) -gt 1 ] || exit 3"
        self.criteria(*({**AC1, "id": i, "run": f"{wait}; {AC1['run']}"} for i in ("AC1", "AC2")))
        self.assertTrue(self.k("check", "green")["ok"])

    def test_killed_side_by_side_stops_at_once(self):
        self.edit_state(config={**self.k("show")["config"], "limits": {"repair_rounds": 1, "command_timeout": 60, "parallel": 2}})
        self.criteria({**AC1, "run": f"touch {self.tmp}/on; sleep 50"})
        p = subprocess.Popen([sys.executable, str(CLI), "check", "green", "--run", str(self.run_dir)], env=self.env, stdout=subprocess.DEVNULL)
        while not (self.tmp / "on").exists():
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=10)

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

    def test_knows_when_a_runner_ran_tests(self):
        for out in ("77 runs, 470 assertions, 1 failures, 0 errors", "49 examples, 1 failure", "Ran 1 test in 0.1s",
                    "\x1b[1mTests:\x1b[22m  \x1b[31m1 failed\x1b[39m, 3 total", "=== 2 failed in 0.1s ===", " Tests  1 failed | 2 passed (3)", "Tests:       2 passed, 2 total"):
            self.assertTrue(konstruct.tests_ran(out), out)
        for out in ("0 runs, 0 assertions", "0 examples, 0 failures, 1 error occurred outside of examples", "Rails is not currently installed",
                    "Test Suites: 1 failed, 1 total\nTests:       0 total", "Tests:       1 skipped, 1 total", " Test Files  1 failed (1)\n      Tests  no tests", "1 error in 0.1s",
                    "ERROR: calc (unittest.loader._FailedTest.calc)\nRan 1 test in 0.000s"):
            self.assertFalse(konstruct.tests_ran(out), out)

    def test_one_check_at_a_time(self):
        self.criteria({**AC1, "run": f"touch {self.tmp}/on; sleep 3; {AC1['run']}"})
        p = subprocess.Popen([sys.executable, str(CLI), "check", "green", "--run", str(self.run_dir)], env=self.env, stdout=subprocess.DEVNULL)
        self.wait_for((self.tmp / "on").exists)
        self.k("check", "red", refused="still running")
        self.k("stage", "review", "done", "--verdict", "changes", refused="still running")
        self.assertEqual(p.wait(), 0)


if __name__ == "__main__":
    unittest.main()
