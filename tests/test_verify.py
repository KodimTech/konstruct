"""`check mutate`: it breaks the code on purpose, and always puts it back."""
import signal
import subprocess
import sys
import time
import unittest

from support.base import CLI, Base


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
