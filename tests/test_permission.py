"""After fixing the comments: the user sees the code and what was learned, and says yes once, before the push."""
import unittest

from support.base import Base

RULE = {"file": "conventions.md", "text": "- Round down.", "under": "## Money"}
OTHER_RULE = {"file": "conventions.md", "text": "- Use whole cents.", "under": None, "replaces": "- Use cents."}
FIXED = "def fee(x):\n    return x * 10 // 100  # fixed\n"


def lesson(*comments, **over):
    return {"comments": list(comments), "stage": "review", "cause": "c", "rule": RULE, **over}


class Permission(Base):
    def judged(self, *verdicts):
        """A run delivered without a PR, whose comments came in a file, one line each. Returns their ids."""
        self.config["limits"]["repair_rounds"] = 2
        self.save_config()
        self.conventions = self.repo / ".konstruct/conventions.md"
        self.conventions.write_text("# Conventions\n\n## Money\n\n- Use cents.\n\n## Git\n")
        self.to_delivered()
        lines = [f"comment number {n}" for n in range(len(verdicts))]
        (self.tmp / "notes.md").write_text("Review by Ana\n\n" + "\n".join(f"- {x}" for x in lines))
        self.artifact("pieces.json", [{"text": x} for x in lines])
        ids = [c["id"] for c in self.k("comments", "--file", self.tmp / "notes.md", "--pieces", self.run_dir / "pieces.json")["pending"]]
        about = {"reason": "r", "evidence": ["calc.py:2"], "fix": "f", "to": "build", "reply": "no"}
        self.artifact("verdicts.json", [{"id": i, "verdict": v, **about} for i, v in zip(ids, verdicts)])
        self.k("verdicts")
        return ids

    def fix(self):
        self.repair("build", "--pr-comments", reason="fix")
        self.rebuild(FIXED)

    def learn(self, *lessons, refused=None):
        self.artifact("retro.json", lessons)
        return self.k("lessons", refused=refused)

    def test_the_push_waits_for_the_code_and_the_retro(self):
        one, two, scope, no = self.judged("applies", "other_fix", "scope", "rejected")
        self.repair("build", "--pr-comments", reason="fix")
        s = self.k("show")["comments"]
        self.assertEqual([s[i].get("round") for i in (one, two, scope, no)], [1, 1, None, None])  # nobody codes a scope alone
        self.decide("yes", "--fix", one, two, refused="must be done first")
        self.rebuild(FIXED)
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.decide("yes", "--fix", one, two, refused="retro of this round is missing")

    def test_lessons_are_proposed_not_written(self):
        one, two = self.judged("applies", "other_fix")
        self.fix()
        for change, why in (({"comments": [one]}, "exactly one lesson"), ({"stage": "approve"}, "must be one of"), ({"cause": ""}, "needs `cause`"), ({"check": "lint"}, "not both"),
                            ({"rule": {**RULE, "file": "../../CLAUDE.md"}}, "rule.file"), ({"rule": {**RULE, "text": "a\nb"}}, "one line"),
                            ({"rule": {**RULE, "under": "## Nope"}}, "exactly one line"), ({"rule": {**RULE, "under": "- Use cents."}}, "a heading"),
                            ({"rule": {**RULE, "replaces": "- Use cents."}}, "needs `under`")):
            self.learn({**lesson(one, two), **change}, refused=why)
        before = self.conventions.read_text()
        self.learn(lesson(one), lesson(two, rule=OTHER_RULE))
        self.assertEqual(self.conventions.read_text(), before)

    def test_another_selection_goes_back_to_the_code(self):
        """They reject one and ask for another: that needs their yes again."""
        one, two, scope, no = self.judged("applies", "other_fix", "scope", "rejected")
        self.fix()
        self.learn(lesson(one), lesson(two, rule=OTHER_RULE))
        self.decide("x", "--fix", one, "--learn", "1", refused="the code changes first")
        out = self.decide("not the second; do the third", "--fix", one, scope)
        self.assertEqual((out["push"], out["add"], out["undo"]), (False, [scope], [two]))
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.repair("build", reason="undo one, add one", decision="not the second; do the third")
        self.rebuild("def fee(x):\n    return x * 10 // 100  # first and third\n")
        self.learn(lesson(one), lesson(scope, rule=OTHER_RULE))
        self.decide("yes", "--fix", one, scope, "--learn", "3", refused="propose nothing")
        out = self.decide("yes", "--fix", one, scope, "--learn", "1", "2")
        self.assertEqual((out["push"], len(out["learned"]), out["answer_only"]), (True, 2, []))
        self.assertEqual(self.conventions.read_text(), "# Conventions\n\n## Money\n\n- Use whole cents.\n- Round down.\n\n## Git\n")
        self.start_approve()
        self.commit()
        self.finish("safe")
        s = self.k("show")
        self.assertEqual({i: c["approved"] for i, c in s["comments"].items()}, {one: True, two: False, scope: True, no: False})
        self.assertEqual([x["approved"] for x in s["lessons"]], [True, True])
        self.k("lessons", refused="no comment was fixed")

    def test_the_yes_is_only_for_the_code_they_saw(self):
        [one] = self.judged("applies")
        self.fix()
        self.learn(lesson(one))
        yes = ("yes", "--fix", one, "--learn", "1")
        (self.wt / "calc.py").write_text("late\n")
        self.decide(*yes, refused="not the code they approved")
        (self.wt / "calc.py").write_text(FIXED)
        self.assertTrue(self.decide(*yes)["push"])
        s = self.k("start", "--ticket", "SHOP-1", "--fix")["state"]  # resumed here: the yes still holds
        self.assertEqual((s["ask"], s["permit"]), (True, s["tree"]))
        (self.wt / "calc.py").write_text("late\n")
        self.k("stage", "approve", "start", refused="not the code they approved")
        (self.wt / "calc.py").write_text(FIXED)
        self.k("stage", "approve", "start")

    def test_every_fix_can_be_undone(self):
        [one] = self.judged("applies")
        self.fix()
        self.assertEqual(self.decide("no")["undo"], [one])
        self.repair("build", reason="undo", decision="no")
        self.rebuild("def fee(x):\n    return x * 10 // 100\n")
        self.assertTrue(self.decide("now yes")["push"])
        self.k("stage", "approve", "start")

    def test_only_a_scope_goes_back_to_the_line(self):
        [one] = self.judged("scope")
        out = self.decide("do it", "--fix", one)
        self.assertEqual((out["push"], out["add"]), (False, [one]))
        self.repair("build", decision="do it", refused="--pr-comments reopens it")  # nothing was fixed yet: it is still delivered
        self.repair("build", "--pr-comments", decision="do it")
        self.assertEqual(self.k("show")["comments"][one]["round"], 1)


if __name__ == "__main__":
    unittest.main()
