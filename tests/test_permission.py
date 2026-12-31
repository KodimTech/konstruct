"""After fixing the comments: the user sees the code and what was learned, and says yes once, before the push. Unless every comment is Copilot's and the repo lets those out."""
import os
import sys
import unittest
from unittest import mock

from support.base import ROOT, Base

sys.path.insert(0, str(ROOT / "scripts"))
import konstruct

RULE = {"file": "conventions.md", "text": "- Round down.", "under": "## Money"}
OTHER_RULE = {"file": "conventions.md", "text": "- Use whole cents.", "under": None, "replaces": "- Use cents."}
CONTRACT = "# Conventions\n\n## Money\n\n- Use cents.\n\n## Git\n"
LEARNED = CONTRACT.replace("- Use cents.\n", "- Use whole cents.\n- Round down.\n")
FIXED = "def fee(x):\n    return x * 10 // 100  # fixed\n"


def lesson(*comments, **over):
    return {"comments": list(comments), "stage": "review", "cause": "c", "rule": RULE, **over}


class Judged(Base):
    def judged(self, *verdicts, tracked=False, push=False):
        """A run delivered without a PR, whose comments came in a file, one line each. Returns their ids."""
        self.config["limits"]["repair_rounds"] = 2
        self.config["allow"]["push"] = push
        self.conventions = self.repo / ".konstruct/conventions.md"
        self.conventions.write_text(CONTRACT)
        if tracked:
            self.git("add", "-A")
            self.git("commit", "-qm", "contract")
        self.add_origin() if push else self.save_config()
        self.to_delivered()
        return self.bring(*verdicts)

    def bring(self, *verdicts, about="comment"):
        lines = [f"{about} number {n}" for n in range(len(verdicts))]
        (self.tmp / "notes.md").write_text("Review by Ana\n\n" + "\n".join(f"- {x}" for x in lines))
        self.artifact("pieces.json", [{"text": x} for x in lines])
        ids = [c["id"] for c in self.k("comments", "--file", self.tmp / "notes.md", "--pieces", self.run_dir / "pieces.json")["pending"]]
        about = {"reason": "r", "evidence": ["calc.py:2"], "fix": "f", "reply": "no"}
        self.artifact("verdicts.json", [{"id": i, "verdict": v, **about} for i, v in zip(ids, verdicts)])
        self.k("verdicts")
        return ids

    def fix(self, *lessons):
        self.learn(*lessons)
        self.repair("--pr-comments", reason="fix")
        self.rebuild(FIXED)

    def learn(self, *lessons, refused=None):
        self.artifact("retro.json", lessons)
        return self.k("lessons", refused=refused)

    def deliver(self):
        self.start_approve()
        self.commit()
        self.finish("safe")


class Permission(Judged):
    def test_the_push_waits_for_the_code_and_the_retro(self):
        one, two, scope, no = self.judged("applies", "other_fix", "scope", "rejected")
        self.repair("--pr-comments", refused=f"the retro has not looked at {', '.join(sorted((one, two)))}")
        self.teach(one, refused="exactly one lesson")
        self.teach(one, two)
        self.repair("--pr-comments", reason="fix")
        s = self.k("show")["comments"]
        self.assertEqual([s[i].get("round") for i in (one, two, scope, no)], [1, 1, None, None])  # nobody codes a scope alone
        self.decide("yes", "--fix", one, two, refused="must be done first")
        self.rebuild(FIXED)
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.assertEqual(self.compared_with, self.git("rev-parse", "HEAD", cwd=self.wt))  # the reviews look at the round, not at all of the PR again
        self.assertNotEqual(self.compared_with, self.k("show")["base_sha"])
        self.edit_state(lessons=[])  # a round that an older version started, with the retro at the end
        self.decide("yes", "--fix", one, two, refused="retro of this round is missing")
        self.teach(one, two)
        self.assertTrue(self.decide("yes", "--fix", one, two)["push"])

    def test_lessons_are_proposed_not_written(self):
        one, two = self.judged("applies", "other_fix")
        for change, why in (({"comments": [one]}, "exactly one lesson"), ({"stage": "approve"}, "must be one of"), ({"cause": ""}, "needs `cause`"), ({"check": "lint"}, "only one of"),
                            ({"also": "calc.py:1"}, "must be a list"), ({"also": ["calc.py:99"]}, "not a line"), ({"also": ["calc.py"]}, "not a line"), ({"repeats": 1}, "there is none"),
                            ({"rule": {**RULE, "file": "../../CLAUDE.md"}}, "rule.file"), ({"rule": {**RULE, "text": "a\nb"}}, "one line"), ({"rule": {**RULE, "text": "a\rb"}}, "one line"),
                            ({"rule": {**RULE, "under": "## Nope"}}, "exactly one line"), ({"rule": {**RULE, "under": "- Use cents."}}, "a heading"),
                            ({"rule": {**RULE, "replaces": "- Use cents."}}, "needs `under`")):
            self.learn({**lesson(one, two), **change}, refused=why)
        before = self.conventions.read_text()
        self.learn(lesson(one), lesson(two, rule=OTHER_RULE))
        self.assertEqual(self.conventions.read_text(), before)

    def test_another_selection_goes_back_to_the_code(self):
        """They reject one and ask for another: that needs their yes again."""
        one, two, scope, no = self.judged("applies", "other_fix", "scope", "rejected")
        self.fix(lesson(one), lesson(two, rule=OTHER_RULE))
        out = self.decide("not the second; do the third", "--fix", one, scope)
        self.assertEqual((out["push"], out["add"], out["undo"]), (False, [scope], [two]))
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.repair(reason="undo one, add one", decision="not the second; do the third", refused=f"has not looked at {scope}")
        self.learn(lesson(one), lesson(scope, rule=OTHER_RULE))
        self.repair(reason="undo one, add one", decision="not the second; do the third")
        self.rebuild("def fee(x):\n    return x * 10 // 100  # first and third\n")
        out = self.decide("yes", "--fix", one, scope, "--push")  # nobody chooses among the rules: both are written
        self.assertEqual((out["push"], len(out["learned"]), out["answer_only"]), (True, 2, []))
        self.assertEqual((self.conventions.read_text(), out["rules_in"]), (LEARNED, [str(self.conventions)]))  # not tracked, not pushed
        self.deliver()
        s = self.k("show")
        self.assertEqual({i: c["approved"] for i, c in s["comments"].items()}, {one: True, two: False, scope: True, no: False})
        self.assertEqual([x["approved"] for x in s["lessons"]], [True, True])
        self.k("lessons", refused="no comment is waiting for the retro")

    def test_the_yes_is_only_for_the_code_they_saw(self):
        [one] = self.judged("applies")
        self.fix(lesson(one))
        yes = ("yes", "--fix", one)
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
        self.fix(lesson(one))
        self.assertEqual(self.decide("no")["undo"], [one])
        self.repair(reason="undo", decision="no")
        self.assertEqual(self.k("show")["lessons"], [])  # nobody codes it again from there
        self.rebuild("def fee(x):\n    return x * 10 // 100\n")
        self.assertFalse(self.decide("still no")["push"], "a no with nothing left to undo pushes the rest")
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.assertTrue(self.decide("now yes", "--push")["push"])
        self.assertEqual(self.conventions.read_text(), CONTRACT)  # nor is its rule written
        self.k("stage", "approve", "start")

    def test_a_change_no_comment_asked_for_needs_its_own_yes(self):
        """The judge rejected the only comment, and the user asks for something else."""
        self.judged("rejected")
        self.repair("--pr-comments", decision="rename it")
        self.rebuild("def fee(x):\n    return x * 10 // 100  # renamed\n")
        no = self.decide("No, do not push this")
        self.assertFalse(no["push"], "a no to their own change pushes it")
        self.assertTrue(no["unapproved"])
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.assertTrue(self.decide("yes", "--push")["push"])
        self.k("stage", "approve", "start")

    def only_with_its_own_yes(self, *fixed):
        """They accept the fixes and not what they asked for themselves, and then all of it."""
        no = self.decide("the fix, but do not push the new name", "--fix", *fixed)
        self.assertFalse(no["push"], "the yes to the fix pushes the change they rejected")
        self.assertIn("asked for", no["unapproved"])
        self.assertEqual(self.conventions.read_text(), CONTRACT)
        self.k("stage", "approve", "start", refused="has not seen this code")
        yes = self.decide("all of it, then", "--fix", *fixed, "--push")
        self.assertEqual((yes["push"], yes["unapproved"]), (True, None))

    def test_a_yes_to_the_fix_is_not_a_yes_to_what_they_asked_for_on_seeing_it(self):
        [one] = self.judged("applies")
        self.fix(lesson(one))
        self.repair(reason="a new name", decision="the fix is fine; rename it too")
        self.rebuild(FIXED + "# renamed\n")
        self.repair(reason="a review found something")  # without their words: what they asked for is still there
        self.rebuild(FIXED + "# renamed, reviewed\n")
        self.only_with_its_own_yes(one)
        self.deliver()
        [two] = self.bring("applies", about="a later")
        self.fix(lesson(two, rule=None))
        self.assertTrue(self.decide("yes", "--fix", two)["push"])  # it was of the round before

    def test_a_yes_to_the_fix_is_not_a_yes_to_what_their_review_asked_for(self):
        """The comment was still waiting for them when they asked for something else."""
        [one] = self.judged("applies")
        self.learn(lesson(one))
        self.repair("--pr-comments", decision="rename it")
        self.rebuild(FIXED + "# renamed\n")
        self.only_with_its_own_yes(one)

    def test_words_that_undo_a_fix_may_ask_for_something_else(self):
        one, two = self.judged("applies", "applies")
        self.fix(lesson(one, two))
        words = "not the second, and rename it"
        self.assertEqual(self.decide(words, "--fix", one)["undo"], [two])
        self.repair(reason="undo one, a new name", decision=words)
        self.rebuild(FIXED + "# renamed\n")
        self.only_with_its_own_yes(one)

    def test_a_yes_to_the_fix_is_not_a_yes_to_what_they_asked_for_when_a_stage_stopped(self):
        [one] = self.judged("applies")
        self.learn(lesson(one))
        self.repair("--pr-comments", reason="fix")
        self.rebuild(FIXED + "# renamed\n", answer="round down, and rename it")
        self.assertFalse(self.decide("the fix, but do not push the new name", "--fix", one)["push"], "the yes to the fix pushes what they asked for in their answer")
        self.repair(reason="a review found something")  # without their words: what they asked for is still there
        self.rebuild(FIXED + "# renamed, reviewed\n")
        self.only_with_its_own_yes(one)
        self.k("stage", "approve", "start")

    def answer_the_approver(self, words):
        """They said yes, the push failed, and this is what they answer. Returns the comment that was fixed."""
        [one] = self.judged("applies")
        self.fix(lesson(one, rule=None))
        self.assertTrue(self.decide("yes", "--fix", one)["push"])
        self.stop("approve")
        self.k("stage", "approve", "start", "--user-decision", self.text(words), refused="`decide`")
        self.k("stage", "approve", "start", refused="has not seen this code")  # nor without their words: the run knows what they said
        return one

    def test_a_no_to_an_approver_that_stopped_takes_their_yes_back(self):
        words = "do not push that fix, take it out"
        one = self.answer_the_approver(words)
        self.assertEqual(self.decide(words)["undo"], [one])
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.repair(reason="undo it")

    def test_what_they_ask_of_an_approver_that_stopped_needs_its_own_yes(self):
        one = self.answer_the_approver("try again, and rename it")
        self.only_with_its_own_yes(one)
        self.k("stage", "approve", "start")

    def test_an_answer_to_the_approver_of_a_ticket_starts_it_again(self):
        """There is nothing to `decide` in a run that no comment opened."""
        self.to_approve()
        self.stop("approve", answer="I signed in, try again")
        self.artifact("pr.md")  # each start asks for its own
        self.commit()
        self.finish("safe")

    def test_the_coordinator_passes_on_the_answer_to_a_conflict(self):
        """Without it, the yes to the merge lets out what they asked for: `decide` names only the merge."""
        round_of_comments = (ROOT / "skills/fix/SKILL.md").read_text().split("\n## Comments on a delivered PR\n")[1]
        fixing = round_of_comments.split("\n5. ")[1].split("\n6. ")[0]
        self.assertRegex(fixing, r"stage [^`]+ start --user-decision @", "their answer to a conflict stays only in the brief")

    def test_the_coordinator_passes_on_the_answer_to_a_stage_that_stopped(self):
        """Only its instructions make their words reach the run."""
        when_to_ask = (ROOT / "skills/run/references/line.md").read_text().split("\n## When to stop and ask\n")[1].split("\n## ")[0]
        self.assertRegex(when_to_ask, r"stage [^`]+ start --user-decision @", "their answer starts the stage again without their words")

    def test_a_no_to_the_push_holds_wherever_the_line_goes_on_to_the_approver(self):
        """`K` cannot tell a no from a "try again": only its instructions stop the coordinator. They say it once, and each place that leads to `approve` names it."""
        line, fix, run = ((ROOT / "skills" / name).read_text() for name in ("run/references/line.md", "fix/SKILL.md", "run/SKILL.md"))
        when_to_ask = line.partition("\n## When to stop and ask\n")[2].partition("\n## ")[0]
        rule = when_to_ask.partition("\n**A no to the push.**")[2].partition("\n\n")[0]
        for words in "`approve`", "`decisions`", "resum":
            with self.subTest(rule=words):
                self.assertIn(words, rule.lower(), "a no to the push has no rule, or it lacks this")
        for place, text in {
            "any stage stopped, and the line goes on": when_to_ask.partition("\n- ")[0],
            "their answer starts the stage again": when_to_ask.partition("\nRecord it as `blocked`")[2].partition("\n\n")[0],
            "a ticket is resumed": run.partition("- `mode: resume` →")[2].partition("\n")[0],
            "a correction is resumed": fix.partition("- A correction left half way")[2].partition("\n")[0],
            "their answer to the result": fix.partition("\n7. **Wait for the answer.**")[2].partition("\n8. ")[0],
            "nobody is asked": fix.partition("\n**Only Copilot wrote.**")[2].partition("\nA run left at this point")[0],
            "a round where nobody is asked is resumed": fix.partition("\nA run left at this point")[2].partition("\n\n")[0].partition("`--push` is needed here too")[2],
            "their own review": fix.partition("\n## The user's own review\n")[2].partition("\n## ")[0],
        }.items():
            with self.subTest(place=place):
                self.assertIn("`A no to the push`", text, "it goes on to the push after a no")

    def test_an_approver_that_stopped_is_asked_about_on_resume(self):
        """Its `permit` is the one of before it stopped, and in a round of Copilot's a plain `decide` gives it again."""
        fix = (ROOT / "skills/fix/SKILL.md").read_text()
        resume = fix.partition("\nA run left at this point says so on resume:")[2].partition("\n\n")[0]
        for shortcut in "do not ask again", "`unasked` true":
            with self.subTest(before=shortcut):
                self.assertIn("`blocked`", resume.partition(shortcut)[0], "it pushes without the answer they still owe")
        self.assertIn("`pending`", resume.partition("do not ask again")[0], "the yes they gave counts for an `approve` that already stopped")

    def test_what_they_say_on_undoing_a_fix_is_known_without_the_repair(self):
        """The coordinator left their words in --reason."""
        one, two = self.judged("applies", "applies")
        self.fix(lesson(one, two))
        words = "not the second, and rename it"
        self.assertEqual(self.decide(words, "--fix", one)["undo"], [two])
        self.repair(reason=words)
        self.rebuild(FIXED + "# renamed\n")
        self.only_with_its_own_yes(one)
        self.k("stage", "approve", "start")

    def test_what_they_say_on_adding_a_fix_is_known_without_the_repair(self):
        """The round is open, they want one comment more, and the coordinator left their words in --reason."""
        one, scope = self.judged("applies", "scope")
        self.fix(lesson(one))
        words = "do the second too, and rename it"
        out = self.decide(words, "--fix", one, scope)
        self.assertEqual((out["add"], out["undo"]), ([scope], []))
        self.learn(lesson(one, scope))
        self.repair(reason=words)
        self.rebuild(FIXED + "# both, renamed\n")
        self.only_with_its_own_yes(one, scope)
        self.k("stage", "approve", "start")

    def test_a_stage_that_stopped_without_their_words_asks_nothing_new(self):
        """A session was cut off, and another one starts its stage again."""
        [one] = self.judged("applies")
        self.learn(lesson(one))
        self.repair("--pr-comments", reason="fix")
        self.stop()
        self.rebuild(FIXED)
        out = self.decide("yes", "--fix", one)
        self.assertEqual((out["push"], out["unapproved"]), (True, None))

    def test_a_yes_to_the_fixes_is_not_a_request(self):
        """The approver could not commit, and the fix changes once more without their words."""
        [one] = self.judged("applies")
        self.fix(lesson(one))
        self.assertTrue(self.decide("yes", "--fix", one)["push"])
        self.stop("approve")
        self.stop("approve")  # tried again without a word of theirs: their yes still holds
        self.repair(reason="what the hook asks for")
        self.rebuild(FIXED + "# hook\n")
        self.assertTrue(self.decide("yes", "--fix", one)["push"])

    def test_what_they_asked_for_is_only_of_its_round(self):
        one, two = self.judged("applies", "applies")
        self.learn(lesson(one, two))
        self.repair("--pr-comments", reason="fix")
        self.rebuild(FIXED, answer="round down, and rename it")
        self.decide("not the second", "--fix", one)
        self.repair(reason="undo")
        self.rebuild(FIXED + "# renamed\n")
        self.assertTrue(self.decide("all of it", "--fix", one, "--push")["push"])
        self.deliver()
        [later] = self.bring("applies", about="a later")
        self.fix(lesson(later, rule=None))
        self.assertTrue(self.decide("yes", "--fix", later)["push"])

    def test_an_answer_while_the_ticket_was_built_is_not_of_its_fix(self):
        self.intake()
        self.stop(answer="10%, and rename it")  # it went out with the ticket
        self.spec()
        self.k("stage", "spec", "done")
        self.build_to_review()
        self.approve_reviews()
        self.start_approve()
        self.commit()
        self.finish("safe")
        [one] = self.bring("applies")
        self.fix(lesson(one, rule=None))
        self.assertTrue(self.decide("yes", "--fix", one)["push"])

    def test_a_round_that_an_older_version_started_goes_on(self):
        [one] = self.judged("applies")
        known = {*self.k("show"), "ask", "unasked", "permit", "reopened", "reopened_at", "lessons"}  # all it wrote until here
        self.fix(lesson(one))
        self.artifact("state.json", {k: v for k, v in self.k("show").items() if k in known})
        self.repair(reason="a review found something")
        self.rebuild(FIXED + "# reviewed\n")
        self.artifact("state.json", {k: v for k, v in self.k("show").items() if k in known})
        self.assertTrue(self.decide("yes", "--fix", one)["push"])

    def test_undoing_one_leaves_the_rest_of_its_lesson(self):
        one, two = self.judged("applies", "applies")
        self.fix(lesson(one, two))
        self.decide("not the second", "--fix", one)
        self.repair(reason="undo", decision="not the second")
        self.assertEqual([x["comments"] for x in self.k("show")["lessons"]], [[one]])

    def test_the_reviews_see_the_whole_round_after_a_commit(self):
        """The approver committed and could not deliver, and the line runs again."""
        [one] = self.judged("applies")
        before = self.git("rev-parse", "HEAD", cwd=self.wt)
        self.fix(lesson(one))
        self.decide("yes", "--fix", one)
        self.start_approve()
        self.commit()
        self.k("stage", "approve", "blocked", "--note", self.text("a hook changed a file"))
        self.repair(reason="what the hook changed")
        self.rebuild(FIXED + "# hook\n")
        self.assertEqual(self.compared_with, before)

    def test_only_a_scope_goes_back_to_the_line(self):
        [one] = self.judged("scope")
        out = self.decide("do it", "--fix", one)
        self.assertEqual((out["push"], out["add"]), (False, [one]))
        self.repair(decision="do it", refused="--pr-comments reopens it")  # nothing was fixed yet: it is still delivered
        self.teach(one)
        self.repair("--pr-comments", decision="do it")
        self.assertEqual(self.k("show")["comments"][one]["round"], 1)


class TheCauseComesBack(Judged):
    """A second delivery of the same pull request, with a comment of the cause that the first one blamed."""

    def setUp(self):
        super().setUp()
        [one] = self.judged("applies")
        self.fix(lesson(one))
        self.decide("yes", "--fix", one)
        self.deliver()
        [self.again] = self.bring("applies", about="the same")

    def test_another_text_does_not_stop_it(self):
        clearer = {"file": "conventions.md", "text": "- Always round down.", "replaces": "- Round down."}
        for change, why in (({"repeats": 1, "rule": OTHER_RULE}, "another text will not stop it"), ({"repeats": 1, "rule": None}, "another text will not stop it"),
                            ({"rule": clearer}, "another text will not stop it"), ({"repeats": 5, "rule": None, "check": "c"}, "earlier lesson of this pull request: 1")):
            self.learn(lesson(self.again, **change), refused=why)
        self.fix(lesson(self.again, repeats=1, rule=None, check="A test that goes through every fee.", also=["calc.py:2"]))
        self.assertEqual(self.k("show")["lessons"][-1]["also"], ["calc.py:2"])
        self.assertTrue(self.decide("yes", "--fix", self.again)["push"])

    def test_each_cause_that_came_back_brings_its_check(self):
        """Three proposals at most is for the new ones."""
        ids = self.bring(*["applies"] * 4, about="one more of the same")
        self.learn(*(lesson(i, rule=None, check="c") for i in ids), refused="three rules or checks at most")
        self.learn(*(lesson(i, repeats=1, rule=None, check="c") for i in ids))
        self.repair("--pr-comments", reason="fix")

    def test_a_change_of_design_is_asked_once_before_the_fix(self):
        out = self.learn(lesson(self.again, repeats=1, rule=None, design="One function for every fee."))
        self.assertEqual(out["ask"], ["One function for every fee."])
        self.repair("--pr-comments", refused="ask the user")
        self.repair("--pr-comments", decision="only these cases")
        self.rebuild(FIXED + "# again\n")
        self.repair(reason="a review found something")
        self.rebuild(FIXED + "# and again\n")
        self.assertTrue(self.decide("yes", "--fix", self.again, "--push")["push"])

    def test_new_verdicts_need_their_own_retro(self):
        """The round never started, and the user brings one more."""
        self.teach(self.again)
        both = self.bring("applies", "rejected", about="the same")
        self.assertIn(self.again, both)
        self.repair("--pr-comments", refused="has not looked at")


class RulesInTheBranch(Judged):
    """git tracks .konstruct/ and the delivery pushes: the rule goes with the fix."""

    def learned(self, code=FIXED, **how):
        """The user said yes to a fix, and its two rules were written."""
        one, two = self.judged("applies", "other_fix", **how)
        self.learn(lesson(one), lesson(two, rule=OTHER_RULE))
        self.repair("--pr-comments", reason="fix")
        self.rebuild(code)
        self.ours = self.wt / ".konstruct/conventions.md"
        return self.decide("yes", "--fix", one, two)

    def test_it_is_pushed_and_the_main_checkout_can_pull(self):
        out = self.learned(tracked=True, push=True)
        self.assertEqual((out["push"], out["rules_in"], self.ours.read_text()), (True, [str(self.ours)], LEARNED))
        self.assertEqual(self.conventions.read_text(), CONTRACT)
        self.deliver()  # safe: the user was shown those lines
        self.assertEqual(self.git("diff", "--name-only", "HEAD~1", cwd=self.wt).split(), [".konstruct/conventions.md", "calc.py"])
        self.git("push", "-q", "origin", "HEAD:main", cwd=self.wt)  # merged
        self.git("pull", "-q", "--ff-only", "origin", "main")
        self.assertEqual(self.conventions.read_text(), LEARNED)

    def test_it_is_pushed_also_when_the_code_did_not_change(self):
        self.learned("def fee(x):\n    return x * 10 // 100\n", tracked=True, push=True)
        self.deliver()
        self.assertEqual(self.git("diff", "--name-only", "HEAD~1", cwd=self.wt), ".konstruct/conventions.md")

    def test_the_yes_covers_nothing_but_the_rule(self):
        self.learned(tracked=True, push=True)
        for path, text in ((self.wt / "calc.py", "late\n"), (self.ours, LEARNED + "- Late.\n")):
            before = path.read_text()
            path.write_text(text)
            self.k("stage", "approve", "start", refused="not the code they approved")
            path.write_text(before)
        self.start_approve()
        self.ours.write_text(LEARNED + "- Late.\n")
        self.assertIn("sensitive path: .konstruct/conventions.md", self.k("risk")["reasons"][0])
        self.commit()
        self.finish("safe", refused="not exactly what was reviewed")

    def ready(self):
        """Everything reviewed, and the state as `decide` finds it."""
        [one] = self.judged("applies", tracked=True, push=True)
        self.fix(lesson(one, rule=None))
        self.ours = self.wt / ".konstruct/conventions.md"
        return self.k("show")

    def write(self, s, late=lambda: None, just_before=lambda: None):
        """Write a rule while somebody else works: `just_before` happens after the last check, and `late` once the rule is in its file."""
        texts, tree, turns = {}, konstruct.tree, iter(((lambda: None, just_before), (late, lambda: None)))
        konstruct.add_rule(s, RULE, texts)

        def busy(wt):
            before, after = next(turns)
            before()
            found = tree(wt)
            after()
            return found
        with mock.patch.object(konstruct, "tree", busy):
            konstruct.write_rules(s, texts)

    def test_what_somebody_changes_meanwhile_is_never_approved(self):
        s = self.ready()
        late, reviewed = CONTRACT + "- Late.\n", s["tree"]
        for path, text in ((self.wt / "calc.py", "late\n"), (self.ours, late)):  # before it is written
            before = path.read_text()
            path.write_text(text)
            with self.assertRaisesRegex(konstruct.Refused, "not the code they approved"):
                self.write(s)
            self.assertEqual((path.read_text(), s["tree"]), (text, reviewed))
            path.write_text(before)
        for change in (lambda: self.ours.chmod(0o755), lambda: (self.wt / "calc.py").write_text("late\n")):  # and after
            with self.assertRaisesRegex(konstruct.Refused, "not the code they approved"):
                self.write(s, change)
            self.assertEqual((self.ours.read_text(), s["tree"]), (CONTRACT, reviewed))  # the rule is taken back
            self.ours.chmod(0o644)
            (self.wt / "calc.py").write_text(FIXED)
        with self.assertRaisesRegex(konstruct.Refused, "not the code they approved"):
            self.write(s, lambda: self.ours.write_text(late + "- Round down.\n"))
        self.assertEqual((self.ours.read_text(), s["tree"]), (late + "- Round down.\n", reviewed))  # their work stays
        self.ours.write_text(CONTRACT)
        self.write(s)
        self.assertEqual(s["tree"], konstruct.tree(self.wt))

    def test_a_link_put_meanwhile_is_never_followed(self):
        s = self.ready()
        outside, ruled = self.tmp / "outside.md", CONTRACT.replace("- Use cents.\n", "- Use cents.\n- Round down.\n")

        def link():
            self.ours.unlink()
            self.ours.symlink_to(outside)
        outside.write_text(ruled)  # the same text as the rule's file: only then it is taken back
        with self.assertRaisesRegex(konstruct.Refused, "not the code they approved"):
            self.write(s, late=link)
        self.assertEqual((outside.read_text(), self.ours.is_symlink(), self.ours.read_text()), (ruled, False, CONTRACT))
        outside.write_text("mine\n")
        self.write(s, just_before=link)
        self.assertEqual((outside.read_text(), self.ours.is_symlink(), self.ours.read_text()), ("mine\n", False, ruled))
        self.assertEqual(sorted(p.name for p in self.ours.parent.iterdir()), ["config.json", "conventions.md"])  # nothing temporary stays

    def test_the_temporary_file_is_always_new_and_never_stays(self):
        s = self.ready()
        outside, planted = self.tmp / "outside.md", self.ours.with_name(f"conventions.md.{os.getpid()}.tmp")
        outside.write_text("mine\n")
        planted.symlink_to(outside)
        (self.repo / ".git/info/exclude").write_text("*.tmp\n")  # git does not show it
        files = sorted(self.ours.parent.iterdir())
        with mock.patch.object(konstruct.os, "replace", side_effect=OSError("disk full")), self.assertRaisesRegex(OSError, "disk full"):
            self.write(s)
        self.assertEqual((outside.read_text(), self.ours.read_text(), sorted(self.ours.parent.iterdir())), ("mine\n", CONTRACT, files))
        self.write(s)
        self.assertEqual((outside.read_text(), self.ours.is_symlink(), sorted(self.ours.parent.iterdir())), ("mine\n", False, files))
        self.assertIn("- Round down.", self.ours.read_text())

    def test_a_link_put_in_place_of_the_temporary_file_is_never_followed(self):
        s = self.ready()
        outside, new_file = self.tmp / "outside.md", konstruct.tempfile.mkstemp
        outside.write_text("mine\n")
        outside.chmod(0o600)

        def swapped(**how):
            fd, name = new_file(**how)
            os.unlink(name)
            os.symlink(outside, name)
            return fd, name
        with mock.patch.object(konstruct.tempfile, "mkstemp", swapped), self.assertRaisesRegex(konstruct.Refused, "not the code they approved"):
            self.write(s)
        self.assertEqual((outside.read_text(), outside.stat().st_mode & 0o777), ("mine\n", 0o600))

    def test_a_write_that_fails_halfway_takes_back_the_first_rule(self):
        folder = self.repo / ".konstruct"
        files = [folder / "conventions.md", folder / "testing.md"]
        for path in files:
            path.write_text(CONTRACT)
        s, texts, replace = {"worktree": str(self.repo), "tree": konstruct.tree(self.repo), "config": {"allow": {"push": True}}}, {}, os.replace
        for path in files:
            konstruct.add_rule(s, {**RULE, "file": path.name}, texts)
        reviewed = s["tree"]

        def fails_once(meanwhile):
            turns = iter((None, meanwhile))

            def busy(tmp, path):
                if change := next(turns, None):
                    change()
                    raise OSError("disk full")
                replace(tmp, path)
            return mock.patch.object(konstruct.os, "replace", busy)
        for theirs in (CONTRACT, "somebody else's\n"):  # what another process writes meanwhile stays
            with fails_once(lambda: theirs == CONTRACT or files[0].write_text(theirs)), self.assertRaisesRegex(OSError, "disk full"):
                konstruct.write_rules(s, texts)
            self.assertEqual(([path.read_text() for path in files], s["tree"]), ([theirs, CONTRACT], reviewed))
        files[0].write_text(CONTRACT)
        konstruct.write_rules(s, texts)  # and it can be tried again
        self.assertTrue(all("- Round down." in path.read_text() for path in files))

    def test_the_mode_of_the_file_and_a_link_of_the_users_checkout_stay(self):
        real = self.tmp / "real.md"
        real.write_text(CONTRACT)
        real.chmod(0o755)
        ours = self.repo / ".konstruct/conventions.md"
        ours.symlink_to(real)
        s, texts = {"repo": str(self.repo), "worktree": str(self.repo), "tree": konstruct.tree(self.repo), "config": {"allow": {"push": False}}}, {}
        konstruct.add_rule(s, RULE, texts)
        konstruct.write_rules(s, texts)
        self.assertIn("- Round down.", real.read_text())
        self.assertEqual((ours.is_symlink(), real.stat().st_mode & 0o777), (True, 0o755))

    def test_only_the_approved_lines_are_exempt_from_human_review(self):
        self.learned(tracked=True, push=True)
        self.assertEqual(self.k("risk")["reasons"], [])
        human = lambda: self.assertIn("sensitive path: .konstruct/conventions.md", " ".join(self.k("risk")["reasons"]))
        self.ours.chmod(0o755)
        human()
        self.ours.write_text(CONTRACT)  # only the mode
        human()
        self.ours.chmod(0o644)
        for text in (LEARNED + "- Late.\n", LEARNED.replace("- Use whole cents.\n", ""), LEARNED + "- Round down.\n", LEARNED.replace("\n", "\r\n")):
            self.ours.write_text(text, newline="")
            human()
        (self.wt / ".gitattributes").write_text(".konstruct/* -diff\n")  # git shows no lines of it
        human()
        self.ours.unlink()
        self.ours.symlink_to("../calc.py")
        human()

    def test_it_stays_approved_if_the_line_runs_again(self):
        self.learned(tracked=True, push=True)
        self.repair(reason="a hook failed")
        self.rebuild(FIXED + "# again\n")
        one, two = self.k("show")["comments"]
        self.k("lessons", refused="no comment is waiting for the retro")
        self.assertEqual(self.decide("yes", "--fix", one, two)["rules_in"], [])
        self.deliver()
        self.assertEqual(self.ours.read_text(), LEARNED)

    def test_without_a_push_it_goes_to_the_main_checkout(self):
        out = self.learned(tracked=True)
        self.assertEqual((out["rules_in"], self.conventions.read_text(), self.ours.read_text()), ([str(self.conventions)], LEARNED, CONTRACT))
        self.deliver()

    def test_a_contract_that_git_does_not_track_is_never_pushed(self):
        out = self.learned(push=True)
        self.assertEqual((out["rules_in"], self.conventions.read_text(), self.ours.exists()), ([str(self.conventions)], LEARNED, False))
        self.deliver()

    def test_it_is_never_written_through_a_link(self):
        for n, target in enumerate((self.repo / ".konstruct/conventions.md", "../calc.py")):
            with self.subTest(target=target):
                if not n:
                    [one] = self.judged("applies", tracked=True, push=True)
                    self.learn(lesson(one))
                    self.repair("--pr-comments", reason="fix")
                else:
                    self.repair(reason="again", decision="again")
                ours = self.wt / ".konstruct/conventions.md"
                ours.unlink()
                ours.symlink_to(target)
                self.rebuild(FIXED)
                self.decide("yes", "--fix", one, "--push", refused="is a link in this branch")

    def test_the_ends_of_line_of_the_file_stay(self):
        crlf = CONTRACT.replace("\n", "\r\n")
        out = konstruct.with_rule(crlf, RULE, "conventions.md")
        self.assertEqual(out, crlf.replace("- Use cents.\r\n", "- Use cents.\r\n- Round down.\r\n"))
        self.ours = self.repo / ".konstruct/conventions.md"
        self.ours.write_text(crlf, newline="")
        s = {"worktree": str(self.repo), "tree": konstruct.tree(self.repo), "config": {"allow": {"push": True}}}
        with self.assertRaisesRegex(konstruct.Refused, "not the code they approved"):
            self.write(s, lambda: (self.repo / "calc.py").write_text("late\n"))
        self.assertEqual(self.ours.read_bytes(), crlf.encode())  # also when the rule is taken back


if __name__ == "__main__":
    unittest.main()
