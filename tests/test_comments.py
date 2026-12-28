"""The comments a delivered run gets: which are read, what each came to, and how the run is reopened."""
import json
import unittest

from support import github
from support.base import PR, Base


class NotYet(Base):
    def test_only_what_was_delivered_is_reopened(self):
        self.to_approve()
        self.repair("--pr-comments", refused="not delivered yet")
        self.commit()
        self.finish("safe")
        self.repair(refused="already delivered")
        self.repair("--pr-comments", refused="no comment has something")
        self.k("comments", refused="no delivered PR")


class PrComments(Base):
    """T1: a thread of the team where a stranger answered. T2: Copilot. T3: a stranger. T4: resolved. G: a general comment."""

    def setUp(self):
        super().setUp()
        self.to_delivered()
        self.edit_state(pr=PR)
        self.head = self.git("rev-parse", "HEAD", cwd=self.wt)
        self.threads = {
            "T1": [github.comment("a"), github.comment("b", login="stranger", team="NONE")],
            "T2": [github.comment("c", login="copilot-pull-request-reviewer", team="NONE", kind="Bot")],
            "T3": [github.comment("d", login="copilot-fan", team="NONE")],
            "T4": [github.comment("e")]}
        self.tool("gh", f"""#!/bin/sh
case "$*" in
  */files*) echo "[[]]";;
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
        (self.tmp / "pr.json").write_text(github.pull(head or self.head, threads, talk=[github.comment("G", body="and the docs?")], state=state, **over))

    def says(self, thread, id, body):
        self.threads[thread].append(github.comment(id, body=body))

    def answers(self, thread, id, body="Fixed."):
        self.says(thread, id, f"{body}\n\n<!-- konstruct -->")

    def judge(self, *verdicts):
        """What the judge finds in the comments there are now."""
        self.publish()
        self.k("comments")
        self.artifact("verdicts.json", verdicts)
        return self.k("verdicts")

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
        def read(*links):
            self.publish(commits=github.failing(*(("test $(x)", url) for url in links)))
            out = self.k("comments")
            return out["checks"], [c for c in out["pending"] if c["kind"] == "ci"]

        state, (check,) = read("https://ci/1", "https://ci/2")  # a matrix: one check, two jobs
        self.assertEqual((state, check["author"], check["url"], check["thread"]), ("FAILURE", "test $(x)", "https://ci/1", False))
        self.assertRegex(check["id"], r"^ci-[0-9a-f]{10}$")  # it goes in commands: never the name
        given = next(c for c in json.loads((self.run_dir / "comments.json").read_text()) if c["id"] == check["id"])
        self.assertEqual([m["text"] for m in given["messages"]], ["The check `test $(x)` failed: https://ci/1", "The check `test $(x)` failed: https://ci/2"])
        self.artifact("verdicts.json", [self.t1, self.t2, self.general, {**self.t2, "id": check["id"], "reason": "flaky"}])
        self.k("verdicts")
        self.decide("it is flaky")
        self.assertEqual(read("https://ci/1", "https://ci/2")[1], [])
        self.assertEqual([c["id"] for c in read("https://ci/3")[1]], [check["id"]])
        self.assertEqual(json.loads((self.run_dir / "comments.json").read_text())[-1]["previous"]["reason"], "flaky")
        self.artifact("verdicts.json", [{**self.t1, "id": check["id"]}])
        self.k("verdicts")
        self.repair("--pr-comments")
        self.assertEqual(self.k("show")["comments"][check["id"]]["round"], 1)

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
        self.assertEqual((self.k("resolve")["resolved"], closed()), (["T1"], ["id=T1"] * 2))

    def test_what_is_approved_reopens_the_run(self):
        self.judge(self.t1, {**self.t1, "id": "T2"}, self.general)
        self.decide("yes", "--fix", "T1", "T2")
        self.repair("--pr-comments", reason="rename it")
        s = self.k("show")
        self.assertEqual((s["comments"]["T1"]["round"], s["comments"]["T2"]["round"]), (1, 1))
        self.assertEqual((s["status"], s["classification"], s["stages"]["build"]["status"]), ("running", None, "pending"))
        self.repair(reason="own round")  # the limit of 1 counts from here
        self.repair(reason="another", refused="ask the user")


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
