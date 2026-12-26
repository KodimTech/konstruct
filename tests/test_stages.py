"""The line from the ticket to the reviews: what each stage must prove before the next one."""
import base64
import fcntl
import hashlib
import json
import unittest

from support.base import AC1, TEST, Base


class Line(Base):
    def test_ticket_to_safe(self):
        self.to_approve()
        self.finish("safe", refused="not exactly what was reviewed")
        self.commit()
        self.finish("safe")
        s = self.k("show")
        self.assertEqual((s["status"], s["classification"], s["reasons"]), ("done", "safe", []))
        self.assertEqual(self.git("status", "--porcelain"), "")  # the main checkout was never touched
        self.k("clean")
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.k("list")[0]["ticket"], "SHOP-1")
        self.assertEqual(self.k("start", "--ticket", "SHOP-1", "--restart")["mode"], "new")  # delivered, done again

    def test_order_is_enforced(self):
        self.start()
        self.k("stage", "build", "start", refused="needs spec")
        self.k("stage", "intake", "done", refused="not running")
        self.k("stage", "intake", "start")
        for note in (None, "It works.\nAnd more.", "x" * 201):
            self.k("stage", "intake", "done", note=note, refused="one sentence")
        self.k("stage", "intake", "done", refused="brief.md")

    def test_free_text_only_from_a_file(self):
        self.start()
        self.k("stage", "intake", "start")
        self.k("stage", "intake", "blocked", "--note", "inline", refused="@<file>")
        self.k("stage", "intake", "blocked", "--note", self.text("`rm x`"))
        self.assertEqual(self.k("show")["stages"]["intake"]["note"], "`rm x`")

    def test_branch_name_is_plain(self):
        self.start()
        self.artifact("brief.md", "# T\nAC1")
        self.k("branch", "--name", "feat/$(boom)", refused="only letters")


class Spec(Base):
    def setUp(self):
        super().setUp()
        self.intake()

    def test_red_must_fail_for_the_predicted_reason(self):
        self.assertFalse(self.spec(red_match="another reason")["ok"])
        self.k("stage", "spec", "done", refused="did not pass")

    def test_missing_command_is_not_red(self):
        self.assertFalse(self.spec(run="no_such_command", red_match="no_such_command")["ok"])

    def test_already_green_is_not_red(self):
        self.assertFalse(self.spec(expected=0)["ok"])

    def test_every_brief_criterion_is_covered(self):
        self.spec()
        self.artifact("brief.md", "# x\nAC1 and AC2")
        self.k("check", "red", refused="AC2")

    def test_editing_after_the_check_makes_it_stale(self):
        self.spec()
        (self.wt / "test_fee.py").write_text(TEST.format(expected=0))
        self.k("stage", "spec", "done", refused="stale")


class Build(Base):
    def test_builder_cannot_change_the_tests(self):
        self.to_build()
        (self.wt / "test_fee.py").write_text(TEST.format(expected=0))
        self.assertTrue(self.build("def fee(x):\n    return 0\n")["ok"])
        self.k("stage", "build", "done", refused="test_fee.py")

    def test_builder_cannot_change_how_the_tests_run(self):
        self.to_build()
        self.criteria({**AC1, "run": "true"})
        self.assertTrue(self.build("def fee(x):\n    return 999\n")["ok"])
        self.k("stage", "build", "done", refused="spec.json")

    def test_gate_commands_must_pass(self):
        self.config["commands"].update(lint="exit 3", gate=["lint"])
        self.save_config()
        self.to_build()
        self.assertEqual(self.build()["failed"][0]["id"], "lint")


class Review(Base):
    def test_reviewers_cannot_touch_the_code(self):
        self.to_review()
        (self.wt / "calc.py").write_text("def fee(x):\n    return 10\n")
        self.k("stage", "review", "done", "--verdict", "approved", refused="read-only")

    def test_changes_go_back_until_the_limit(self):
        self.to_review()
        self.k("stage", "security", "done", "--verdict", "approved")
        self.k("stage", "review", "done", "--verdict", "changes")
        self.k("stage", "approve", "start", refused="needs review")
        self.assertEqual(self.repair(reason="bug")["round"], 1)
        self.assertEqual(self.k("show")["stages"]["review"]["status"], "pending")
        self.repair(reason="again", refused="ask the user")
        self.repair(reason="again", decision="one more")

    def test_the_reviews_know_how_many_repairs_are_left(self):
        def left_after(**repair):
            self.repair(**repair)
            left = self.k("stage", "spec", "start")["repairs_left"]
            self.k("stage", "spec", "blocked", "--note", self.text("x"))
            return left
        self.to_review()
        self.k("stage", "security", "done", "--verdict", "approved")
        self.assertEqual(self.k("stage", "review", "done", "--verdict", "changes")["repairs_left"], 1)
        self.assertEqual(left_after(), 0)
        self.assertEqual(left_after(decision="one more"), 0)
        self.edit_state(reopened=3)  # what people ask for on the pull request starts the count again
        self.assertEqual(left_after(), 1)

    def test_a_run_of_an_older_version_goes_on_without_its_verify_stage(self):
        self.to_review()
        self.edit_state(stages={**self.k("show")["stages"], "verify": {"status": "pending"}})
        self.approve_reviews()
        self.assertNotIn("verify", self.k("show")["stages"])
        self.start_approve()

    def test_reopening_a_review_needs_the_user(self):
        self.to_review()
        self.k("stage", "review", "done", "--verdict", "changes")
        self.k("stage", "review", "start", refused="--user-decision")
        self.k("stage", "review", "start", "--user-decision", self.text("it is fine"))


class OlderVersion(Base):
    """A run that began when the line still had `verify`, the stage that broke the code on purpose."""

    def setUp(self):
        super().setUp()
        self.to_review()
        self.calc, self.journal = self.wt / "calc.py", self.run_dir / "mutating.json"

    def killed_check(self):
        """What `check mutate` left when it was killed: the code broken, and how it was in a journal."""
        original = self.calc.read_bytes()
        broken = original.replace(b"* 10", b"* 11")
        self.assertNotEqual(broken, original)
        self.calc.write_bytes(broken)
        self.artifact("mutating.json", {"path": str(self.calc), "original": base64.b64encode(original).decode(),
                                        "mutated": hashlib.sha256(broken).hexdigest()})

    def verify(self, status):
        """Leaves `verify` like this, in its old place: before `approve`."""
        stages = self.k("show")["stages"]
        approve = stages.pop("approve")
        self.edit_state(stages={**stages, "verify": {"status": status, "note": "It noticed 3 of 3."}, "approve": approve})

    def test_a_stage_puts_back_the_code_that_a_killed_check_left_broken(self):
        self.killed_check()
        self.k("stage", "security", "done", "--verdict", "approved")
        self.assertEqual(self.calc.read_text(), "def fee(x):\n    return x * 10 // 100\n")
        self.assertFalse(self.journal.exists())

    def test_a_repair_puts_back_the_code_that_a_killed_check_left_broken(self):
        self.k("stage", "security", "done", "--verdict", "approved")
        self.k("stage", "review", "done", "--verdict", "changes")
        self.killed_check()
        self.repair()
        self.assertEqual(self.calc.read_text(), "def fee(x):\n    return x * 10 // 100\n")

    def test_what_someone_did_after_the_killed_check_is_never_undone(self):
        self.k("stage", "security", "done", "--verdict", "approved")
        self.k("stage", "review", "done", "--verdict", "changes")
        self.killed_check()
        self.calc.write_text("def fee(x):\n    return x * 10 // 100 + 1\n")
        self.repair()
        self.assertEqual(self.calc.read_text(), "def fee(x):\n    return x * 10 // 100 + 1\n")
        self.assertFalse(self.journal.exists(), "the journal would undo a later change")
        self.killed_check()
        self.calc.unlink()
        self.k("stage", "spec", "start")
        self.assertFalse(self.calc.exists())
        self.assertFalse(self.journal.exists(), "the journal would undo a later change")

    def test_start_puts_back_the_code_that_a_killed_check_left_broken(self):
        self.approve_reviews()
        self.killed_check()
        self.start()  # what comes next may be to show the code to the user, which takes no lock
        self.assertEqual(self.calc.read_text(), "def fee(x):\n    return x * 10 // 100\n")
        self.assertFalse(self.journal.exists())

    def test_start_answers_and_touches_nothing_while_a_check_is_alive(self):
        self.killed_check()
        broken = self.calc.read_text()
        with open(self.run_dir / ".check.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.start()["mode"], "resume")
        self.assertEqual(self.calc.read_text(), broken)
        self.assertTrue(self.journal.exists())

    def test_start_goes_on_by_a_stage_that_still_exists(self):
        self.approve_reviews()
        for status in ("pending", "running", "blocked"):
            self.verify(status)
            stages = self.start()["state"]["stages"]
            self.assertEqual([n for n, x in stages.items() if x["status"] != "done"], ["approve"])

    def test_repair_does_not_wait_for_a_stage_that_nobody_can_finish(self):
        self.k("stage", "security", "done", "--verdict", "approved")
        self.k("stage", "review", "done", "--verdict", "changes")
        self.verify("running")
        self.assertEqual(self.repair()["next"], "spec")
        self.assertNotIn("verify", self.k("show")["stages"])

    def test_a_verify_that_asked_for_changes_is_kept_until_a_repair(self):
        self.verify("changes")
        self.approve_reviews()
        stages = self.start()["state"]["stages"]
        self.assertEqual([n for n, x in stages.items() if x["status"] != "done"], ["verify", "approve"])
        self.assertEqual(self.repair()["next"], "spec")
        self.assertNotIn("verify", self.k("show")["stages"])

    def test_a_finished_verify_is_kept_until_a_repair(self):
        self.verify("done")
        self.assertEqual(self.start()["state"]["stages"]["verify"]["note"], "It noticed 3 of 3.")
        self.approve_reviews()
        self.assertEqual(self.k("show")["stages"]["verify"]["note"], "It noticed 3 of 3.")
        self.repair()
        self.assertNotIn("verify", self.k("show")["stages"])  # pending again, nobody could finish it

    def test_approve_waits_for_the_repair_of_a_verify_that_asked_for_changes(self):
        self.verify("changes")
        self.approve_reviews()
        self.k("stage", "approve", "start", refused="approve needs verify done first")
        self.repair()
        self.rebuild("def fee(x):\n    return x * 10 // 100  # repaired\n")
        self.start_approve()

    def test_the_push_is_not_decided_with_a_verify_that_asked_for_changes(self):
        self.verify("changes")
        self.approve_reviews()
        self.edit_state(ask=True)  # as in a round that comes from comments
        self.decide("yes", refused="verify must be done first")

    def test_a_finished_verify_lets_approve_start(self):
        self.verify("done")
        self.approve_reviews()
        self.start_approve()


class Risk(Base):
    """What makes a person review it."""

    def test_default_sensitive_paths(self):
        self.to_review()
        self.assertFalse(self.k("risk")["must_be_human"])
        files = ["src/PaymentService.ts", "app/AuthController.php", "src/auth.py", "auth/login.py", "db/structure.sql", "db/migrate/1_a.rb", "Gemfile.lock"]
        for f in files:
            (self.wt / f).parent.mkdir(parents=True, exist_ok=True)
            (self.wt / f).write_text("x\n")
        reasons = " ".join(self.k("risk")["reasons"])
        self.assertEqual([f for f in files if f not in reasons], [])

    def test_run_cannot_loosen_its_own_config(self):
        self.config["human_review"]["paths"] = ["**/calc.py"]
        self.save_config()
        self.to_approve()
        self.config["human_review"]["paths"] = []
        self.save_config()
        self.assertTrue(self.k("risk")["must_be_human"])


class Guide(Base):
    """The steps the approver prepares for the person who reviews."""
    DECIDE = {"kind": "decide", "title": "t", "why": "w", "where": ["calc.py:1-2"],
              "options": [{"label": "a", "fix": True, "recommended": True}, {"label": "b", "fix": False}]}

    def setUp(self):
        super().setUp()
        self.config["human_review"].update(paths=["**/calc.py"], max_lines=1)
        self.save_config()
        self.to_approve()
        self.commit()
        self.human = ("human", "--reason", self.text("mine\nyours"))

    def test_sensitive_or_big_needs_a_complete_guide(self):
        out = self.finish("safe", refused="sensitive path: calc.py")
        self.assertIn("over the limit", out["refused"])
        self.finish(*self.human, refused="missing")
        options = self.DECIDE["options"]
        for change, why in (({"kind": "think"}, "decide, try or read"), ({"why": ""}, "needs `why`"),
                            ({"where": ["calc.py:99"]}, "not a line"), ({"where": ["calc.py"]}, "not a line"),
                            ({"options": options[:1]}, "two options"), ({"options": [options[1]] * 2}, "recommended"),
                            ({"kind": "try"}, "needs `steps`")):
            self.artifact("guide.json", [{**self.DECIDE, **change}])
            self.finish(*self.human, refused=why)

    def test_keeps_its_steps_with_their_code(self):
        self.artifact("guide.json", [self.DECIDE, {"kind": "read", "title": "r", "why": "w", "where": ["calc.py:1", ".gitignore:2"]}])
        self.finish(*self.human)
        self.assertEqual(self.k("show")["guide"], [{"kind": "decide", "title": "t"}, {"kind": "read", "title": "r"}])
        self.assertEqual(self.k("show")["reasons"][-2:], ["mine", "yours"])
        self.k("guide")  # prepared later: it says better what the approver had listed
        self.assertEqual(len(self.k("show")["reasons"]), 2)
        # The code goes whole and with the change marked: the board cannot read the repo.
        code = json.loads((self.run_dir / "guide-code.json").read_text())
        self.assertEqual(list(code), [".gitignore", "calc.py"])
        self.assertIn("-    return 0\n+", code["calc.py"])
        self.assertTrue(code[".gitignore"].startswith("@@ -1 +1 @@\n __pycache__/\n .env\n"))
        self.repair("--pr-comments", refused="no comment has something")
        self.repair("--pr-comments", decision="change the label")


if __name__ == "__main__":
    unittest.main()
