"""The line from the ticket to the reviews: what each stage must prove before the next one."""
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
