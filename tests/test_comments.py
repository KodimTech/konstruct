"""The comments a delivered run gets: which are read, what each came to, and how the run is reopened."""
import json
import unittest

from support import github
from support.base import AC1, PR, Base


class NotYet(Base):
    def test_only_what_was_delivered_is_reopened(self):
        self.to_approve()
        self.repair("--pr-comments", refused="not delivered yet")
        self.commit()
        self.finish("safe")
        self.repair(refused="already delivered")
        self.repair("--pr-comments", refused="no comment has something")
        self.k("comments", refused="no delivered PR")


def copilot(id, body="wrong"):
    return github.comment(id, body=body, login="copilot-pull-request-reviewer", team="NONE", kind="Bot")


class Published(Base):
    """A delivered run with a pull request. T1: a thread of the team where a stranger answered. T2: Copilot. T3: a stranger. T4: resolved. G: a general comment."""

    def setUp(self):
        super().setUp()
        self.to_delivered()
        self.edit_state(pr=PR)
        self.head = self.git("rev-parse", "HEAD", cwd=self.wt)
        self.threads = {
            "T1": [github.comment("a"), github.comment("b", login="stranger", team="NONE")],
            "T2": [copilot("c")],
            "T3": [github.comment("d", login="copilot-fan", team="NONE")],
            "T4": [github.comment("e")]}
        self.talk = [github.comment("G", body="and the docs?")]
        self.tool("gh", f"""#!/bin/sh
case "$*" in
  *resolveReviewThread*) echo "$6" >> {self.tmp}/closed; echo '{{"data":{{"resolveReviewThread":{{}}}}}}';;
  *) cat {self.tmp}/pr.json;;
esac
""")
        self.t1 = {"id": "T1", "verdict": "applies", "reason": "r", "evidence": ["calc.py:2"], "fix": "f"}
        self.t2 = {"id": "T2", "verdict": "rejected", "reason": "r", "evidence": [self.head[:9]], "reply": "no"}
        self.general = {"id": "G", "verdict": "nothing", "reason": "r"}
        self.publish()

    def publish(self, state="OPEN", head=None, **over):
        """GitHub shows the threads as they are now."""
        threads = [github.thread(i, *comments, resolved=i == "T4") for i, comments in self.threads.items()]
        (self.tmp / "pr.json").write_text(github.pull(head or self.head, threads, talk=self.talk, state=state, **over))

    def says(self, thread, id, body):
        self.threads[thread].append(github.comment(id, body=body))

    def answers(self, thread, id, body="Fixed."):
        self.says(thread, id, f"{body}\n\n<!-- konstruct -->")

    def judge(self, *verdicts, refused=None):
        """What the judge finds in the comments there are now."""
        self.publish()
        self.k("comments")
        self.artifact("verdicts.json", verdicts)
        return self.k("verdicts", refused=refused)


class PrComments(Published):
    def test_which_are_read(self):
        self.publish(state="MERGED")
        self.assertEqual(self.k("comments"), {"state": "MERGED", "pending": []})
        self.publish(head="0" * 40)
        self.k("comments", refused="bring it up to date")
        self.publish()
        out = self.k("comments")
        self.assertEqual([(c["id"], c["author"]) for c in out["pending"]], [("T1", "boss"), ("T2", "copilot-pull-request-reviewer"), ("G", "boss")])
        self.assertEqual([c["author"] for c in out["outsiders"]], ["copilot-fan"])
        self.assertEqual(out["reply_language"], "es")  # the PR's, while nothing else is asked
        given = (self.run_dir / "comments.json").read_text()  # what the judge reads: no names
        self.assertEqual([n for n in ("boss", "stranger", "copilot", "OWNER", "github.com") if n in given], [])
        self.assertEqual([(m["speaker"], m["outsider"]) for m in json.loads(given)[0]["messages"]], [(1, False), (2, True)])

    def test_verdicts_need_evidence(self):
        self.k("comments")
        self.decide("ok", refused="no verdicts")
        for change, why in (({"verdict": "yes"}, "must be one of"), ({"evidence": ["calc.py:99"]}, "not a line"), ({"evidence": []}, "needs evidence"),
                            ({"evidence": ["../../etc/passwd:1"]}, "outside the worktree"), ({"id": "T9"}, "exactly one verdict"),
                            ({"conflicts_with": ["T9"]}, "conflicts_with")):
            self.artifact("verdicts.json", [{**self.t1, **change}, self.t2, self.general])
            self.k("verdicts", refused=why)
        self.artifact("verdicts.json", [{**self.t1, "conflicts_with": ["T2"]}, {**self.t1, "id": "T2"}, self.general])
        self.k("verdicts", refused="only one can be fixed")
        self.repair("--pr-comments", refused="without a verdict")
        self.artifact("verdicts.json", [self.t1, self.t2, self.general])
        with (self.wt / "calc.py").open("a") as f:
            f.write("# judge\n")
        self.k("verdicts", refused="read-only")
        self.git("checkout", "-q", "calc.py", cwd=self.wt)
        self.assertEqual([v["author"] for v in self.k("verdicts")["verdicts"]], ["boss", "copilot-pull-request-reviewer", "boss"])

    def test_a_failed_check_is_judged_until_it_passes(self):
        """What was decided on one holds for that run of it: failing again brings it back."""
        def read(*runs):
            self.publish(commits=github.failing(*(("test $(x)", *run) for run in runs)))
            out = self.k("comments")
            return out["checks"], [c for c in out["pending"] if c["kind"] == "ci"]

        matrix = ("https://ci/1", "a", "T1"), ("https://ci/2", "b", "T1")  # one check, two jobs
        state, (check,) = read(*matrix)
        self.assertEqual((state, check["author"], check["url"], check["thread"]), ("FAILURE", "test $(x)", "https://ci/1", False))
        self.assertRegex(check["id"], r"^ci-[0-9a-f]{10}$")  # it goes in commands: never the name
        given = next(c for c in json.loads((self.run_dir / "comments.json").read_text()) if c["id"] == check["id"])
        self.assertEqual([m["text"] for m in given["messages"]], ["The check `test $(x)` failed: https://ci/1", "The check `test $(x)` failed: https://ci/2"])
        flaky = {**self.t2, "id": check["id"], "reason": "flaky"}
        self.artifact("verdicts.json", [self.t1, self.t2, self.general, {**flaky, "verdict": "later", "fix": "f"}])
        self.k("verdicts", refused="a failed check never waits for later")
        self.artifact("verdicts.json", [self.t1, self.t2, self.general, flaky])
        self.k("verdicts")
        self.decide("it is flaky")
        self.assertEqual(read(*matrix)[1], [])
        # Failed again over the same commit: with the same link, with none, and when an app reuses its check.
        for again in (("https://ci/1", "c", "T1"), (None, "d", "T1"), ("https://ci/1", "a", "T2")):
            self.assertEqual([c["id"] for c in read(again)[1]], [check["id"]])
            self.assertEqual(json.loads((self.run_dir / "comments.json").read_text())[-1]["previous"]["reason"], "flaky")
            self.artifact("verdicts.json", [flaky])
            self.k("verdicts")
            self.decide("still flaky")
            self.assertEqual(read(again)[1], [])
        read(("https://ci/1", "e", "T3"))
        self.artifact("verdicts.json", [{**self.t1, "id": check["id"]}])
        self.k("verdicts")
        self.teach(check["id"])
        self.repair("--pr-comments")
        self.assertEqual(self.k("show")["comments"][check["id"]]["round"], 1)

    def test_says_if_a_check_is_still_running(self):
        """Also when another one has already failed: the state of them all is then FAILURE."""
        def job(conclusion):
            return {"name": "e2e", "conclusion": conclusion, "detailsUrl": "https://ci/9", "id": "j", "completedAt": conclusion and "T1"}

        def status(state):
            return {"context": "deploy", "state": state, "targetUrl": None, "id": "s", "createdAt": "T1"}

        def read(*others, failed=(("rspec", "https://ci/1", "a", "T1"),), state="FAILURE"):
            self.publish(commits=github.failing(*failed, others=others, state=state))
            out = self.k("comments")
            return [c["author"] for c in out["pending"] if c["kind"] == "ci"], out["checks"], out.get("checks_running")

        self.assertEqual(read(job(None)), (["rspec"], "FAILURE", True))
        judged = next(i for i in self.k("show")["comments"] if i.startswith("ci-"))
        self.artifact("verdicts.json", [self.t1, self.t2, self.general, {**self.t2, "id": judged, "reason": "flaky"}])
        self.k("verdicts")
        self.decide("it is flaky")
        for other in (job(None), status("PENDING"), status("EXPECTED")):
            self.assertEqual(read(job("SUCCESS"), other), ([], "FAILURE", True), other)
        self.assertEqual(read(job("SUCCESS"), job("SKIPPED"), status("SUCCESS")), ([], "FAILURE", False))
        # Only the first 100 are read: the state of them all tells of the rest.
        for state, is_running in (("PENDING", True), ("EXPECTED", True), ("SUCCESS", False)):
            self.assertEqual(read(job("SUCCESS"), failed=(), state=state), ([], state, is_running))
        self.publish()
        without_ci = self.k("comments")
        self.assertEqual((without_ci["checks"], without_ci["checks_running"]), (None, False))

    def test_decided_ones_come_back_only_with_a_new_message(self):
        self.judge(self.t1, self.t2, self.general)
        self.decide("x", "--fix", "T3", refused="T3")
        self.assertEqual(self.decide("only the first", "--fix", "T1")["answer_only"], ["T2", "G"])
        self.answers("T1", "r")
        self.says("T2", "f", "I still see it")
        self.publish()
        again = self.k("comments")
        self.assertEqual(([c["id"] for c in again["pending"]], again["answered"]), (["T2"], 2))
        self.assertEqual(json.loads((self.run_dir / "comments.json").read_text())[0]["previous"], {"verdict": "rejected", "reason": "r", "decision": "only the first"})
        self.assertEqual(again["declined"], [])  # T1 was approved, G had nothing to fix
        self.judge({**self.t1, "id": "T2"})
        self.decide("not now")
        self.assertEqual([c["id"] for c in self.k("comments")["declined"]], ["T2"])
        self.decide("ok", refused="no verdicts")
        self.decide("now yes", "--fix", "T2")

    def test_threads_are_closed_only_with_permission_and_answered(self):
        self.judge(self.t1, self.t2, self.general)
        self.decide("yes", "--fix", "T1")
        self.answers("T1", "r")
        self.publish()
        close = lambda *flags, **kw: self.decide("close", "--fix", "--resolve", *flags, **kw)
        closed = lambda: (self.tmp / "closed").read_text().split()
        close("T1", refused="not allowed")
        self.k("resolve", refused="not allowed")
        allowed = self.k("show")["config"]
        allowed["allow"].update(thread_replies=True, thread_resolve=True)
        self.edit_state(config=allowed)
        close("G", refused="not a judged thread")
        self.decide("x", "--reply-language", "$(x)", "--resolve", "T1", refused="language tag")
        before = self.k("show")["comments"]["T1"]["approved"]
        close("T1", "T2", "--reply-language", "pt-BR")
        self.assertEqual((self.k("show")["comments"]["T1"]["approved"], self.k("show")["reply_language"]), (before, "pt-BR"))
        out = self.k("resolve")
        self.assertEqual((out["resolved"], out["skipped"]), (["T1"], {"T2": "it has no answer yet"}))
        self.says("T2", "late", "wait")
        self.answers("T2", "r2", "Done.")
        self.publish()
        self.assertEqual(self.k("resolve")["skipped"], {"T2": "somebody wrote in it after it was judged"})
        self.assertEqual(closed(), ["id=T1"])  # once, and nothing else
        close("T1")  # somebody opened it again, without a word
        out = self.k("resolve")
        self.assertEqual((out["resolved"], closed()), (["T1"], ["id=T1"] * 2))
        self.assertEqual(list(out["skipped"]), ["T2"])  # once delivered, a yes to one thread takes no other back

    def test_a_yes_to_close_a_thread_ends_with_the_yes_it_came_in(self):
        """Before anything goes out they decide again, and leave open the thread of a comment that was not fixed."""
        allowed = self.k("show")["config"]
        allowed["allow"].update(thread_replies=True, thread_resolve=True)
        self.edit_state(config=allowed)
        self.judge(self.t1, self.t2, self.general)
        self.teach("T1")
        self.repair("--pr-comments", reason="fix")
        self.rebuild("def fee(x):\n    return x * 10 // 100  # fixed\n")
        words = "try again, but leave the second open"

        def decide_again():
            pass

        def answer_the_approver():
            self.stop("approve")
            self.k("stage", "approve", "start", "--user-decision", self.text(words), refused="`decide`")

        def repair():
            self.stop("approve")
            self.repair(reason="what the hook asks for", decision=words)
            self.rebuild("def fee(x):\n    return x * 10 // 100  # fixed, hook\n")

        for first in decide_again, answer_the_approver, repair:
            with self.subTest(first.__name__):
                self.assertTrue(self.decide("yes, and close both", "--fix", "T1", "--push", "--resolve", "T1", "T2")["push"])
                first()
                self.assertTrue(self.decide(words, "--fix", "T1", "--push", "--resolve", "T1")["push"])
                marked = [i for i, c in self.k("show")["comments"].items() if c.get("resolve")]
                self.assertEqual(marked, ["T1"], "the thread they asked to leave open will be closed")
        self.start_approve()
        self.commit()
        self.artifact("guide.json", [{"kind": "read", "title": "r", "why": "w", "where": ["calc.py:1"]}])
        self.finish("human", "--pr", PR)
        self.answers("T1", "r1")
        self.answers("T2", "r2", "It is right as it is.")
        self.publish(head=self.git("rev-parse", "HEAD", cwd=self.wt))
        self.assertEqual(self.k("resolve"), {"resolved": ["T1"], "skipped": {}})

    def test_the_risk_does_not_count_what_the_base_brings(self):
        mate = self.add_origin()
        self.edit_state(config=self.config)  # it was started without a remote
        (mate / "calc.py").write_text("def fee(x):\n    return -1\n")
        self.git("commit", "-qam", "meanwhile", cwd=mate)
        self.git("push", "-q", cwd=mate)
        self.threads, self.talk = {}, []
        self.publish(mergeable="CONFLICTING")
        self.k("comments")
        merged = self.repair("--pr-comments")["conflicts"]
        self.assertEqual((merged["files"], self.k("show")["base_sha"]), (["calc.py"], merged["sha"]))

    def test_what_is_approved_reopens_the_run(self):
        self.judge(self.t1, {**self.t1, "id": "T2"}, self.general)
        self.decide("yes", "--fix", "T1", "T2")
        self.teach("T1", "T2")
        self.repair("--pr-comments", reason="rename it")
        s = self.k("show")
        self.assertEqual((s["comments"]["T1"]["round"], s["comments"]["T2"]["round"]), (1, 1))
        self.assertEqual((s["status"], s["classification"], s["stages"]["build"]["status"]), ("running", None, "pending"))
        self.repair(reason="own round")  # the limit of 1 counts from here
        self.repair(reason="another", refused="ask the user")


class OnlyCopilot(Published):
    """The repo lets Copilot's comments out without asking. C1: it is right. C2: it is not. C3: it changes the scope."""

    def setUp(self):
        super().setUp()
        self.threads, self.talk = {"C1": [copilot("a")], "C2": [copilot("b")], "C3": [copilot("c")]}, []
        self.config["rules"]["copilot_fixes"] = "allowed"
        self.save_config()
        self.rule = self.repo / ".konstruct/conventions.md"
        self.rule.write_text("# Conventions\n\n## Money\n")
        about = {"reason": "r", "evidence": ["calc.py:2"], "fix": "f", "reply": "no"}
        self.right, self.wrong, self.scope = ({"id": i, "verdict": v, **about} for i, v in (("C1", "applies"), ("C2", "rejected"), ("C3", "scope")))

    def fix(self):
        """What the retro learned, and the fix, reviewed."""
        self.teach("C1", rule={"file": "conventions.md", "text": "- Round down.", "under": "## Money"})
        self.repair("--pr-comments", reason="fix")
        self.rebuild("def fee(x):\n    return x * 10 // 100  # fixed\n")

    def test_they_go_out_with_their_rule_and_nobody_is_asked(self):
        allowed = self.k("show")["config"]
        allowed["allow"].update(thread_replies=True, thread_resolve=True)
        self.edit_state(config=allowed)
        self.assertTrue(self.judge(self.right, self.wrong, self.scope)["unasked"])
        self.fix()
        s = self.k("show")
        self.assertEqual((s["ask"], s["unasked"], s["comments"]["C1"]["approved"]), (True, True, True))
        self.k("stage", "approve", "start", refused="has not seen this code")  # not before the decision
        self.k("decide", "--fix", "C1", refused="are the user's")
        out = self.k("decide")
        self.assertEqual((out["push"], out["answer_only"], out["waiting"], len(out["learned"])), (True, ["C2"], ["C3"], 1))  # the scope waits for the user
        self.assertIn("- Round down.", self.rule.read_text())
        s = self.k("show")
        self.assertEqual(({i: c["approved"] for i, c in s["comments"].items()}, s["events"][-1]["text"]), ({"C1": True, "C2": False, "C3": None}, "unasked"))
        self.start_approve()
        self.assertIn("without asking: 1", " ".join(self.k("risk")["reasons"]))  # they read it before merging
        self.commit()
        self.finish("safe", refused="human review is mandatory")
        self.artifact("guide.json", [{"kind": "read", "title": "r", "why": "w", "where": ["calc.py:1"]}])
        self.finish("human", "--pr", PR)
        self.answers("C1", "r1")  # the approver answered the fixed one, not yet the other
        self.publish(head=self.git("rev-parse", "HEAD", cwd=self.wt))
        out = self.k("resolve")
        self.assertEqual((out["resolved"], out["skipped"]), (["C1"], {"C2": "it has no answer yet"}))  # C3, the scope, was never marked

    def test_one_word_of_a_person_and_everybody_is_asked(self):
        self.config["rules"]["copilot_fixes"] = "ask"
        self.save_config()
        self.assertFalse(self.judge(self.right, self.wrong, self.scope)["unasked"])
        self.k("decide", refused="asks before every push")
        self.config["rules"]["copilot_fixes"] = "allowed"  # the repo changes its mind with the pull request already open
        self.save_config()
        self.assertTrue(self.judge(self.right, self.wrong, self.scope)["unasked"])
        self.says("C1", "p", "not like that")
        self.assertFalse(self.judge(self.right, self.wrong, self.scope)["unasked"])
        self.fix()
        s = self.k("show")
        self.assertEqual((s["unasked"], s["comments"]["C1"]["approved"]), (False, None))
        self.k("decide", refused="not only Copilot wrote in C1")
        self.assertTrue(self.decide("yes", "--fix", "C1")["push"])
        self.assertEqual(self.k("risk")["reasons"], [])

    def test_with_conflicts_everybody_is_asked(self):
        self.threads.pop("C3")
        self.publish(mergeable="CONFLICTING")
        self.k("comments")
        self.artifact("verdicts.json", [self.right, self.wrong])
        self.assertFalse(self.k("verdicts")["unasked"])

    def test_another_app_named_like_copilot_is_not_copilot(self):
        self.threads["C1"] = [github.comment("a", body="wrong", login="copilot-reviewer", team="NONE", kind="Bot")]
        self.assertFalse(self.judge(self.right, self.wrong, self.scope)["unasked"])
        self.k("decide", refused="not only Copilot wrote in C1")

    def test_a_person_who_signs_as_konstruct_is_still_a_person(self):
        self.threads["C1"].append(github.comment("p", body="do it my way\n\n<!-- konstruct -->", login="stranger", team="NONE"))
        self.assertFalse(self.judge(self.right, self.wrong, self.scope)["unasked"])  # the judge reads their words: the user reads the result
        self.k("decide", refused="not only Copilot wrote in C1")

    def test_a_change_of_design_that_comes_late_is_asked_too(self):
        """An older version started the round, with the retro after the fix."""
        self.judge(self.right, self.wrong, self.scope)
        self.fix()
        self.edit_state(lessons=[])
        self.k("decide", refused="retro of this round is missing")
        self.teach("C1", design="One function for every fee.")
        self.k("decide", refused="ask the user")
        self.assertTrue(self.decide("later", "--fix", "C1")["push"])
        self.assertIs(self.k("show")["lessons"][0]["approved"], False)  # it goes in a ticket

    def test_what_went_out_unasked_is_not_forgotten(self):
        self.judge(self.right, self.wrong, self.scope)
        self.fix()
        self.k("decide")
        self.start_approve()
        self.commit()
        self.artifact("guide.json", [{"kind": "read", "title": "r", "why": "w", "where": ["calc.py:1"]}])
        self.finish("human", "--pr", PR)
        self.threads["C1"].append(copilot("a2", "and this?"))  # a new word in its thread, and its verdict starts again
        self.head = self.git("rev-parse", "HEAD", cwd=self.wt)
        self.judge(self.right, self.scope)
        self.assertNotIn("round", self.k("show")["comments"]["C1"])
        self.assertIn("without asking: 1", " ".join(self.k("risk")["reasons"]))  # that code is still in the pull request

    def test_a_word_of_the_user_in_the_middle_and_the_round_is_theirs(self):
        self.judge(self.right, self.wrong, self.scope)
        self.fix()
        self.repair(reason="another way", decision="not like that")
        self.rebuild("def fee(x):\n    return x * 10 // 100  # their way\n")
        self.assertFalse(self.k("show")["unasked"])
        self.k("decide", refused="they already spoke in it")

    def test_accepting_a_review_as_it_is_makes_the_round_theirs(self):
        self.judge(self.right, self.wrong, self.scope)
        self.teach("C1")
        self.repair("--pr-comments", reason="fix")
        self.k("stage", "spec", "start")
        self.artifact("spec.md")
        self.criteria({**AC1, "guard": "it works"})
        self.assertTrue(self.k("check", "red")["ok"])
        self.k("stage", "spec", "done")
        self.build_to_review("def fee(x):\n    return x * 10 // 100  # fixed\n")
        self.k("stage", "review", "done", "--verdict", "changes")
        self.assertTrue(self.k("show")["unasked"])
        self.k("stage", "review", "start", "--user-decision", self.text("it is fine"))
        self.assertFalse(self.k("show")["unasked"])

    def test_the_answer_to_a_stage_that_stopped_makes_the_round_theirs(self):
        self.judge(self.right, self.wrong, self.scope)
        self.teach("C1")
        self.repair("--pr-comments", reason="fix")
        self.assertTrue(self.k("show")["unasked"])
        self.rebuild("def fee(x):\n    return x * 10 // 100  # their way\n", answer="round down, and rename it")
        self.k("decide", refused="they already spoke in it")

    def test_a_no_before_the_approver_starts_makes_the_round_theirs(self):
        """Nothing stopped and nobody asked them: they say it by themselves, before the decision and then after it."""
        self.judge(self.right, self.wrong, self.scope)
        self.fix()
        self.k("stage", "approve", "start", "--user-decision", self.text("do not push it until I see it"), refused="`decide`")
        self.k("decide", refused="already spoke")
        self.assertTrue(self.decide("I saw it, push it", "--fix", "C1", "--push")["push"])
        self.k("stage", "approve", "start", "--user-decision", self.text("wait, not yet"), refused="`decide`")
        self.k("stage", "approve", "start", refused="has not seen this code")

    def test_the_answer_to_an_approver_that_stopped_makes_the_round_theirs(self):
        self.judge(self.right, self.wrong, self.scope)
        self.fix()
        self.assertTrue(self.k("decide")["push"])
        self.stop("approve")
        self.k("stage", "approve", "start", "--user-decision", self.text("do not push that"), refused="`decide`")
        self.k("decide", refused="they already spoke in it")

    def test_what_the_user_asked_for_is_shown_to_them(self):
        self.judge({**self.wrong, "id": "C1"}, self.wrong, self.scope)
        self.k("decide")  # nothing to fix: the scope waits
        self.assertEqual(self.decide("do it", "--fix", "C3")["add"], ["C3"])
        self.teach("C3")
        self.repair("--pr-comments", reason="the scope")  # without their words again
        self.assertFalse(self.k("show")["unasked"])

    def test_once_the_user_speaks_the_round_is_theirs(self):
        self.judge(self.right, self.wrong, self.scope)
        self.fix()
        self.assertEqual(self.decide("the scope too", "--fix", "C1", "C3")["add"], ["C3"])  # they looked, and want more code
        self.k("decide", refused="they already decided on C1")

    def test_a_comment_read_by_an_older_version_is_asked(self):
        self.judge(self.right, self.wrong, self.scope)
        s = self.k("show")
        del s["comments"]["C2"]["copilot"]
        self.edit_state(comments=s["comments"])
        self.k("decide", refused="not only Copilot wrote in C2")

    def test_what_can_wait_opens_no_round(self):
        """It is right and it is answered, but the code does not change unless the user asks for it."""
        later, other = {**self.right, "verdict": "later"}, {**self.wrong, "id": "C3"}
        self.judge({**later, "evidence": []}, self.wrong, other, refused="needs evidence")
        self.assertTrue(self.judge(later, self.wrong, other)["unasked"])
        self.repair("--pr-comments", refused="no comment has something to fix")
        out = self.k("decide")
        self.assertEqual((out["push"], out["add"], out["answer_only"], out["waiting"]), (False, [], ["C1", "C2", "C3"], []))
        self.assertEqual(self.k("comments")["declined"][0]["verdict"], "later")
        self.assertEqual(self.decide("the first one, now", "--fix", "C1")["add"], ["C1"])
        self.teach("C1")
        self.repair("--pr-comments", decision="the first one, now")

    def test_with_nothing_to_fix_they_are_only_answered(self):
        allowed = self.k("show")["config"]
        allowed["allow"].update(thread_replies=True, thread_resolve=True)
        self.edit_state(config=allowed)
        self.judge({**self.wrong, "id": "C1"}, self.wrong, self.scope)
        out = self.k("decide")
        self.assertEqual((out["push"], out["answer_only"], out["waiting"]), (False, ["C1", "C2"], ["C3"]))
        s = self.k("show")["comments"]
        self.assertEqual([s[i]["resolve"] for i in ("C1", "C2")], [True, True])  # its threads are closed once answered
        self.k("decide", refused="only a change of scope is waiting")
        self.assertEqual(self.decide("not now")["waiting"], [])


class FileComments(Base):
    """Comments that came in a file, not in GitHub."""

    def test_only_the_literal_pieces_are_taken(self):
        self.to_delivered()
        notes = self.tmp / "notes.md"
        notes.write_text("# From the call\n\n1. calc.py:2 the fee\n   is wrong\n2. the fee\n\nThanks!")

        def take(*pieces, refused=None):
            self.artifact("pieces.json", pieces)
            return self.k("comments", "--file", notes, "--pieces", self.run_dir / "pieces.json", refused=refused)

        self.k("comments", "--file", notes, refused="go together")
        for piece, why in (({"text": "the fee is right"}, "not the literal text"), ({"text": " "}, "list of objects"), ({"text": "the fee", "line": "2"}, "a number")):
            take(piece, refused=why)
        take({"text": "Thanks!"}, {"text": "Thanks!"}, refused="used twice")
        # The short one is also inside the long one, and comes first.
        out = take({"text": "the fee"}, {"text": "the fee\nis wrong", "path": "calc.py", "line": 2})
        self.assertEqual([(c["path"], c["line"], c["text"], c["kind"], c["author"]) for c in out["pending"]],
                         [("calc.py", 2, "the fee\nis wrong", "file", "notes.md"), (None, None, "the fee", "file", "notes.md")])
        self.assertEqual(out["not_taken"], ["# From the call 1. calc.py:2", "Thanks!"])
        self.assertNotIn("notes.md", (self.run_dir / "comments.json").read_text())
        self.artifact("verdicts.json", [{"id": c["id"], "verdict": "nothing", "reason": "r"} for c in out["pending"]])
        self.k("verdicts")
        self.assertFalse(self.decide("ok")["push"])  # nothing was fixed: only answers
        self.assertEqual(take({"text": "the fee"})["pending"], [])  # the same file again brings nothing new


if __name__ == "__main__":
    unittest.main()
