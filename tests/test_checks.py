"""`check red` and `check green`: what they repeat, side by side and when they are stopped."""
import json
import shlex
import signal
import subprocess
import sys
import time
import unittest

from support.base import AC1, CLI, ROOT, TEST, Base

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
            self.assertEqual(self.k("check", kind)["ok"], ok, f"check {kind}")
            return log.read_text().split()
        return ran

    def touch(self, name):
        path = self.wt / name
        path.write_text(path.read_text() + "# changed\n")

    def test_a_round_that_only_changes_tests_runs_each_criterion_once(self):
        ran = self.rounds()
        self.touch("test_two.py")
        self.assertEqual(ran("red"), ["AC2"])
        self.assertEqual(ran("green"), ["AC1"])  # AC1 may depend on the file that changed, whoever names it
        self.assertEqual(ran("red"), [])

    def test_a_criterion_that_uses_the_test_file_of_another_one_runs_again(self):
        ran = self.rounds()
        fee, two = self.wt / "test_fee.py", self.wt / "test_two.py"
        fee.write_text("from test_two import TEN\n" + fee.read_text())
        two.write_text("TEN = 10\n" + two.read_text())
        self.assertEqual(ran("green"), ["AC1", "AC2"])
        two.write_text(two.read_text().replace("TEN = 10\n", ""))
        self.assertEqual(ran("red"), ["AC2"])  # red may miss it
        self.assertEqual(set(ran("green", ok=False)), {"AC1"})  # green may not

    def ignored_test(self):
        """`rounds`, with the test of AC2 in a file that git ignores: changing it leaves the same tree."""
        ignore = self.wt / ".gitignore"
        ignore.write_text(ignore.read_text() + "test_two.py\n")
        return self.rounds()

    def test_a_test_that_git_ignores_runs_again_when_it_changes(self):
        for kind in ("red", "green"):
            ran = self.ignored_test()
            self.assertEqual(ran(kind), [])
            (self.wt / "test_two.py").write_text(TEST.format(expected=999))
            self.assertEqual(ran(kind, ok=False), ["AC2"] if kind == "red" else ["AC1", "AC2"])

    def test_a_test_that_git_ignores_and_changes_after_red_runs_in_green(self):
        ran = self.ignored_test()
        self.touch("calc.py")
        self.touch("test_two.py")
        self.assertEqual(ran("red"), ["AC2"])
        (self.wt / "test_two.py").write_text(TEST.format(expected=999))
        self.assertEqual(ran("green", ok=False), ["AC1", "AC2"])

    def test_a_test_that_git_ignores_and_the_check_itself_changed_runs_again(self):
        ran = self.ignored_test()
        state = self.k("show")["config"]
        generator = "grep -q generated test_two.py || echo '# generated' >> test_two.py"
        self.edit_state(config={**state, "commands": {**state["commands"], "lint": generator, "gate": ["lint"]}})
        self.touch("calc.py")
        self.assertEqual(ran("green"), ["AC1", "AC2"])
        self.assertEqual(ran("green"), ["AC1", "AC2"])  # they ran before the gate changed the test
        self.assertEqual(ran("green"), [])

    def test_new_code_runs_everything_again_in_green(self):
        ran = self.rounds()
        self.touch("calc.py")
        self.assertEqual(ran("red"), [])
        self.touch("calc.py")
        self.assertEqual(ran("green"), ["AC1", "AC2"])

    def test_a_file_that_no_criterion_names_runs_everything_again_in_green(self):
        ran = self.rounds()
        (self.wt / "helper.py").write_text("")
        self.assertEqual(ran("red"), [])
        self.assertEqual(ran("green"), ["AC1", "AC2"])

    def test_a_failure_or_another_command_is_never_reused(self):
        ran = self.rounds()
        (self.wt / "test_two.py").write_text("import nowhere\n")
        self.assertEqual(ran("red", ok=False), ["AC2"])
        self.assertEqual(set(ran("green", ok=False)), {"AC1", "AC2"})  # red did not run AC1 over this code
        spec = (self.run_dir / "spec.json").read_text()
        self.artifact("spec.json", spec.replace("unittest test_fee", "unittest -v test_fee"))
        self.assertIn("AC1", ran("red", ok=False))

    def test_red_does_not_take_from_green_what_must_fail(self):
        self.assertFalse(self.k("check", "red")["ok"])  # green passed it over this code, and it is not a `guard`
        self.touch("calc.py")
        self.assertFalse(self.k("check", "red")["ok"])
        self.assertTrue(self.k("check", "green")["ok"])  # what red refused for passing is what green asks for

    def test_green_does_not_take_as_passed_what_red_saw_fail_as_expected(self):
        (self.wt / "calc.py").write_text("def fee(x):\n    return 0\n")
        self.criteria(AC1)
        self.assertTrue(self.k("check", "red")["ok"])
        self.assertFalse(self.k("check", "green")["ok"])  # nothing was built yet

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
        self.criteria(*({**AC1, "id": i, "run": f"{wait}; echo {i}; {AC1['run']}"} for i in ("AC1", "AC2")))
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

    def results(self, kind):
        return {r["id"]: r for r in json.loads((self.run_dir / f"check-{kind}.json").read_text())["results"]}

    def test_a_run_of_zero_tests_is_not_a_pass(self):
        for summary in ("0 examples, 0 failures", "0 runs, 0 assertions, 0 failures", "Ran 0 tests in 0.000s", "Tests:       5 skipped, 5 total",
                        " Tests  5 skipped (5)", "      Tests  no tests", "No tests found, exiting with code 0",
                        "No test files found, exiting with code 0", "?   \tshop\t[no test files]",
                        "Run options: include {full_description: /after 3 failed attempts/}\n\n0 examples, 0 failures",
                        '> jest -t after 3 failed attempts\nTests:       1 skipped, 1 total\nRan all test suites with tests matching "after 3 failed attempts".',
                        "ok  \tshop\t0.1s [no tests to run]", "  0 passing (2ms)", "\x1b[32m0 examples, 0 failures\x1b[0m",
                        "Tests:       0 total", "web:test: Tests:       5 skipped, 5 total", "web test:       Tests  no tests", "web:test:   0 passing (2ms)"):
            self.criteria({**AC1, "guard": "it works", "run": f"printf '%b\\n' {shlex.quote(summary.encode('unicode_escape').decode())}"})
            for kind in ("red", "green", "green"):  # the second green: nothing is reused from such a result
                out = self.k("check", kind)
                self.assertEqual((out["ok"], out["reused"]), (False, 0), summary)
                self.assertIn("ran no test", out["failed"][0]["why"], summary)

    def test_a_runner_without_tests_next_to_another_that_ran_some_is_a_pass(self):
        for summary in ("3 examples, 0 failures", "1 runs, 1 assertions, 0 failures, 0 errors, 0 skips", "OK (3 tests, 5 assertions)", "Ran 1 test in 0.001s",
                        "== 2 passed, 1 skipped in 0.12s ==", "web:test: Tests:       1 skipped, 2 passed, 3 total", "      Tests  1 skipped | 2 passed (3)",
                        "ok  \tshop\t0.1s", "  3 passing (5ms)"):
            for empty in ("No tests found, exiting with code 0", "0 examples, 0 failures"):
                self.assertFalse(konstruct.ran_none(f"{empty}\n{summary}\n"), summary)

    def test_a_run_of_zero_tests_is_not_a_pass_later_when_its_summary_is_far_from_the_end(self):
        run = "echo '0 examples, 0 failures'; seq 2000"  # stopping the app writes more than what a result keeps
        for criterion in ({**AC1, "run": run}, {**AC1, "run": run, "guard": "it works"}):
            self.criteria(criterion)
            for kind in ("red", "green", "green", "red"):
                self.assertFalse(self.k("check", kind)["ok"], kind)

    def test_a_command_without_a_summary_or_with_some_tests_still_passes(self):
        for command in ("grep -q fee calc.py", "echo '3 examples, 0 failures, 2 pending'", "echo 'Tests:       1 skipped, 2 passed, 3 total'",
                        "printf 'ok  \\ta\\t0.1s [no tests to run]\\nok  \\tb\\t0.1s\\n'", "printf '?   \\ta\\t[no test files]\\nok  \\tb\\t0.1s\\n'",
                        "printf 'api:test: ?   \\ta\\t[no test files]\\napi:test: ok  \\tb\\t0.1s\\n'", "echo 'Unit Tests (3)'"):
            self.criteria({**AC1, "guard": "it works", "run": command})
            self.assertTrue(self.k("check", "red")["ok"], command)
            self.touch("calc.py")
            self.assertTrue(self.k("check", "green")["ok"], command)

    def test_the_same_command_runs_once_and_each_criterion_has_its_result(self):
        log = self.tmp / "runs"
        run = f"echo x >> {log}; {AC1['run']}"
        self.criteria(*({**AC1, "id": i, "guard": "it works", "run": run} for i in ("AC1", "AC2")))
        self.assertTrue(self.k("check", "red")["ok"])
        self.assertEqual(log.read_text().split(), ["x"])
        self.assertEqual(list(self.results("red")), ["AC1", "AC2"])
        self.assertIsInstance(self.results("red")["AC2"]["seconds"], int)

    def test_a_gate_equal_to_a_criterion_runs_once_and_the_criterion_takes_its_result(self):
        log, says = self.tmp / "runs", self.tmp / "says"  # outside the worktree: the checks do not notice that it changes
        run = f"echo x >> {log}; cat {says}"
        state = self.k("show")["config"]
        self.edit_state(config={**state, "commands": {**state["commands"], "lint": run, "gate": ["lint"]}})
        self.criteria({**AC1, "run": run})
        for summary, failed in (("3 examples, 0 failures", []), ("0 examples, 0 failures", ["AC1"])):
            log.write_text("")
            says.write_text(summary)
            self.assertEqual([f["id"] for f in self.k("check", "green")["failed"]], failed)
            self.assertEqual(log.read_text().split(), ["x"])

    def test_a_criterion_that_must_fail_does_not_share_its_command(self):
        (self.wt / "test_fee.py").write_text(TEST.format(expected=999) + "    def test_nothing(self):\n        pass\n")
        empty = {**AC1, "id": "AC2", "red_match": "AssertionError"}  # its test proves nothing, but the other one fails with that text
        self.criteria({**AC1, "red_match": "0 != 999"}, empty)
        self.k("check", "red", refused="AC1, AC2: one that must fail needs a `run` of its own")
        self.criteria({**AC1, "guard": "it works"}, empty)
        self.k("check", "red", refused="AC2: one that must fail")
        (self.wt / "test_fee.py").write_text(TEST.format(expected=10))
        self.assertTrue(self.k("check", "green")["ok"])  # a run with its spec already locked must be able to end
        self.k("risk")

    def test_red_marks_what_it_inherits_and_green_runs_it(self):
        ran = self.rounds()
        self.touch("calc.py")
        out = self.k("check", "red")
        self.assertEqual((out["reused"], [r.get("inherited") for r in self.results("red").values()]), (2, [True, True]))
        self.assertEqual(ran("green"), ["AC1", "AC2"])

    def test_red_inherits_nothing_from_a_green_that_does_not_prove_it(self):
        ran = self.rounds()
        green = json.loads((self.run_dir / "check-green.json").read_text())
        failed = [{**r, "ok": False} for r in green["results"]]
        older = {k: v for k, v in green.items() if k not in ("tests", "contracts")}
        empty = [{**{k: v for k, v in r.items() if k != "none_ran"}, "output": "0 examples, 0 failures"} for r in green["results"]]  # 0.24 took it for a pass
        self.touch("calc.py")
        for last in ({**green, "tree_changed": True}, {**green, "results": failed}, {**green, "contracts": {"SCHEMA": "x"}}, older, {**green, "results": empty}):
            self.artifact("check-green.json", last)
            self.assertEqual(ran("red"), ["AC1", "AC2"])

    def test_one_check_at_a_time(self):
        self.criteria({**AC1, "run": f"touch {self.tmp}/on; sleep 3; {AC1['run']}"})
        p = subprocess.Popen([sys.executable, str(CLI), "check", "green", "--run", str(self.run_dir)], env=self.env, stdout=subprocess.DEVNULL)
        self.wait_for((self.tmp / "on").exists)
        self.k("check", "red", refused="still running")
        self.k("stage", "review", "done", "--verdict", "changes", refused="still running")
        self.assertEqual(p.wait(), 0)


if __name__ == "__main__":
    unittest.main()
