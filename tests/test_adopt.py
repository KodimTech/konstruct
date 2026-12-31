"""A pull request that no run here delivered: made by hand on a branch of a GitHub repository."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from support import github
from support.base import AC1, CLI, PR, TEST, Base

BRANCH = "feat/SHOP-1-fee"


class AdoptBase(Base):
    def setUp(self):
        super().setUp()
        self.git("init", "-q", "--bare", "-b", "main", str(self.tmp / "hub.git"))
        self.git("remote", "add", "origin", "https://github.com/acme/shop.git")
        self.git("config", f"url.{self.tmp}/hub.git.insteadOf", "https://github.com/acme/shop.git")
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-qc", BRANCH)  # the author still has it checked out
        (self.repo / "calc.py").write_text("def fee(x):\n    return x // 10\n")
        self.git("commit", "-qam", "by hand")
        self.git("push", "-q", "origin", BRANCH)
        self.config["repo"]["remote"] = "origin"
        self.config["allow"].update(push=True, pr=True)
        self.save_config()
        self.tool("gh", f"""#!/bin/sh
[ -f {self.tmp}/down ] && echo 'error connecting to api.github.com' >&2 && exit 1
case "$*" in
  *pulls*state=open*) cat {self.tmp}/open.json;;
  *"repos/acme/shop") echo '{{"full_name": "kodim/shop"}}';;
  *viewerPermission*) cat {self.tmp}/origin.json;;
  *) cat {self.tmp}/pr.json;;
esac
""")
        self.open_pr()
        self.origin()

    def open_pr(self, title="Fee", ref=BRANCH, body=None):
        """The only open pull request of the repo."""
        (self.tmp / "open.json").write_text(json.dumps([[], [{"html_url": PR, "title": title, "body": body, "head": {"ref": ref}}]]))

    def origin(self, **over):
        (self.tmp / "origin.json").write_text(github.origin(BRANCH, **over))


class OpenPr(AdoptBase):
    """A ticket somebody already has a pull request for."""
    TICKET = ("start", "--ticket", "SHOP-1", "--url", "https://tracker.example/SHOP-1")

    def test_stops_before_anything_exists(self):
        for seen in ({}, {"ref": "x", "title": "[shop-1] Fee"}, {"ref": "x", "body": "Closes SHOP-1"}, {"ref": "x", "body": "See https://tracker.example/SHOP-1."}):
            self.open_pr(**seen)
            self.assertIn(PR, self.k(*self.TICKET, refused="already has an open pull request")["refused"])
        self.assertEqual((self.k("list"), len(self.git("worktree", "list").splitlines())), ([], 1))

    def test_another_ticket_does_not_stop_it(self):
        for other in ({"ref": "feat/SHOP-12"}, {"ref": "x", "title": "XSHOP-1"}, {"ref": "x", "body": "Unlike SHOP-1, this one"}):
            self.open_pr(**other)
            out = self.enter(self.k(*self.TICKET))
            self.assertEqual((out["mode"], out["prs_not_checked"]), ("new", None))
            self.k("clean")
            shutil.rmtree(self.run_dir)

    def test_its_own_run_is_never_stopped(self):
        (self.tmp / "down").touch()
        out = self.enter(self.k(*self.TICKET))  # without GitHub it cannot know, and says so
        self.assertIn("network", out["prs_not_checked"])
        (self.tmp / "down").unlink()
        self.assertEqual(self.k(*self.TICKET)["mode"], "resume")
        self.k("clean")
        self.k(*self.TICKET, "--restart", refused="already has an open pull request")
        self.assertTrue((self.run_dir / "state.json").exists())
        self.assertEqual(self.k(*self.TICKET, "--restart", "--another-pr")["mode"], "new")


class Adopt(AdoptBase):
    def adopt(self, *flags):
        return self.enter(self.k("start", "--pr", PR, *flags))["state"]

    def intake_pr(self):
        """What it does is written down; its criteria come with the comments."""
        self.k("stage", "intake", "start")
        self.artifact("brief.md", "# Fee\n\nWhat it does.")
        self.k("stage", "intake", "done")

    def comments(self, *ids, **over):
        head = self.git("ls-remote", "origin", f"refs/heads/{BRANCH}").split()[0]
        (self.tmp / "pr.json").write_text(github.pull(head, [github.thread(i, github.comment(f"c-{i}")) for i in ids], **over))

    def base_moves(self):
        """Main changes the same line as the branch, and something else. Returns its new commit."""
        self.git("switch", "-q", "main")
        (self.repo / "calc.py").write_text("def fee(x):\n    return round(x)\n")
        (self.repo / "other.py").write_text("ONE = 1\n")
        self.git("add", "calc.py", "other.py")
        self.git("commit", "-qm", "meanwhile")
        self.git("push", "-q", "origin", "main")
        sha = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", BRANCH)
        return sha

    def test_what_cannot_be_adopted(self):
        self.k("start", refused="--ticket or --pr")
        self.k("start", "--ticket", PR, refused="use --pr")
        self.k("start", "--ticket", PR, refused=f"/konstruct:fix {PR}")
        self.k("start", "--ticket", "x", "--url", f"{PR}/files", refused="use --pr")
        self.k("start", "--pr", "https://example.com/1", refused="is not a pull request")
        self.k("start", "--pr", "https://github.com/acme/web/pull/7", refused="not of this repo")
        for case, why in (({"state": "MERGED"}, "is merged"), ({"fork": True}, "from a fork"), ({"permission": "READ"}, "cannot push")):
            self.origin(**case)
            self.k("start", "--pr", PR, refused=why)
        self.origin()
        self.config["allow"].update(push=False, pr=False)
        self.save_config()
        self.k("start", "--pr", PR, refused="needs `push`")
        self.assertEqual(self.k("list"), [])
        self.config["allow"].update(push=True)
        self.save_config()
        self.k("start", "--pr", PR.replace("acme", "kodim"))  # the repo moved and the remote keeps its old name

    def test_starts_on_the_branch_of_the_pr(self):
        s = self.enter(self.k("start", "--pr", f"{PR}/files"))["state"]
        self.assertEqual((s["ticket"], s["title"], s["branch"], s["pr"], s["base_sha"]), ("PR-7", "Fee by hand", BRANCH, PR, self.git("rev-parse", "HEAD")))
        self.assertIn("x // 10", (self.wt / "calc.py").read_text())
        self.assertEqual(self.k("start", "--ticket", "PR-7", "--fix")["mode"], "resume")  # adopted, not yet read
        self.k("start", "--ticket", "PR-7", refused="being corrected: `/konstruct:fix PR-7`")
        self.k("comments", refused="finish intake first")
        self.k("stage", "intake", "start")
        self.assertEqual(self.k("show")["status"], "running")
        self.artifact("brief.md", "# Fee\n\n- [ ] AC1: from the ticket")
        self.k("stage", "intake", "done", refused="has no AC yet")
        self.artifact("brief.md", "# Fee\n\nWhat it does.")
        self.k("stage", "intake", "done")
        self.assertEqual((self.k("show")["status"], self.k("start", "--ticket", "SHOP-1", "--pr", PR)["mode"]), ("done", "resume"))  # found by its PR

    def test_its_comments_go_through_the_line(self):
        head = self.git("rev-parse", "HEAD")
        self.adopt()
        self.intake_pr()
        self.comments("T1", "T2")
        self.assertEqual([c["id"] for c in self.k("comments")["pending"]], ["T1", "T2"])
        about = {"reason": "r", "evidence": ["calc.py:2"], "fix": "f", "reply": "no"}
        self.artifact("verdicts.json", [{"id": "T1", "verdict": "applies", **about}, {"id": "T2", "verdict": "rejected", **about}])
        self.k("verdicts")
        self.teach("T1", stage="outside")
        self.repair("--pr-comments")

        self.artifact("brief.md", "# Fee\n\n- [ ] AC1: zero is free (T1)")
        self.k("stage", "spec", "start")
        (self.wt / "test_fee.py").write_text(TEST.format(expected=11).replace("fee(100)", "fee(105)"))
        self.artifact("spec.md")
        self.criteria({**AC1, "red_match": "10 != 11"})
        self.assertTrue(self.k("check", "red")["ok"])
        self.k("stage", "spec", "done")
        self.build_to_review("def fee(x):\n    return (x + 9) // 10\n")
        self.approve_reviews()
        self.assertTrue(self.decide("yes", "--fix", "T1")["push"])

        self.start_approve()
        self.commit()
        self.k("clean", refused="was not pushed")
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}", cwd=self.wt)
        self.finish("human", "--pr", "https://github.com/acme/shop/pull/8", refused="never open another")
        self.finish("safe", "--pr", PR, refused="did not write or review the rest")
        self.finish("human", "--pr", PR)  # no guide: its review is of who opened it
        self.git("push", "-q", "origin", f"+{head}:refs/heads/{BRANCH}", cwd=self.wt)  # merged with a squash: no branch has it
        self.git("commit", "-q", "--amend", "-m", "another message", cwd=self.wt)
        self.k("clean", refused="was not pushed")
        self.git("reset", "-q", "--hard", "HEAD@{1}", cwd=self.wt)
        self.k("clean")
        self.assertEqual(self.git("rev-parse", "HEAD"), head)  # the author's checkout was not touched

    def attend(self, thread, code):
        """One round for the only new comment of the pull request, without a word of the user in it."""
        self.comments(thread)
        self.assertEqual([c["id"] for c in self.k("comments")["pending"]], [thread])
        self.artifact("verdicts.json", [{"id": thread, "verdict": "applies", "reason": "r", "evidence": ["calc.py:2"], "fix": "f"}])
        self.k("verdicts")
        self.teach(thread, stage="outside")
        self.repair("--pr-comments", reason="fix")
        self.artifact("brief.md", "# Fee\n\n- [ ] AC1: fee is 10%")
        (self.wt / "test_fee.py").write_text(TEST.format(expected=10))
        self.rebuild(code)

    def test_what_they_asked_for_when_its_intake_stopped_needs_its_own_yes(self):
        """Nothing of it was delivered yet: it goes out with the first round."""
        self.adopt()
        self.stop("intake", answer="it is 10%, and rename it")
        self.artifact("brief.md", "# Fee\n\nWhat it does.")
        self.k("stage", "intake", "done")
        self.attend("T1", "def fee(x):\n    return x * 10 // 100  # fixed, renamed\n")
        no = self.decide("the fix, but do not push the new name", "--fix", "T1")
        self.assertFalse(no["push"], "the yes to the fix pushes what they asked for at intake")
        self.assertIn("asked for", no["unapproved"])
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.assertTrue(self.decide("all of it, then", "--fix", "T1", "--push")["push"])
        self.start_approve()
        self.commit()
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}", cwd=self.wt)
        self.finish("human", "--pr", PR)
        self.attend("T2", "def fee(x):\n    return x * 10 // 100  # fixed again\n")
        self.assertTrue(self.decide("yes", "--fix", "T2")["push"])  # it was of the round before

    def test_its_conflicts_are_solved_with_a_merge(self):
        base, head = self.base_moves(), self.git("rev-parse", BRANCH)
        self.adopt()
        self.intake_pr()
        self.comments(mergeable="CONFLICTING")
        found = self.k("comments")
        self.assertEqual((found["conflicts"], found["pending"]), ({"base": "main"}, []))
        self.assertEqual(self.repair("--pr-comments")["conflicts"], {"base": "main", "sha": base, "files": ["calc.py"]})

        self.artifact("brief.md", "# Fee\n\n- [ ] AC1: 10%, rounded")
        self.k("stage", "spec", "start")
        (self.wt / "test_fee.py").write_text(TEST.format(expected=10))
        self.artifact("spec.md")
        self.criteria({**AC1, "guard": "what both sides do"})
        self.k("stage", "spec", "done", refused="not solved yet: calc.py")
        self.git("add", "calc.py", cwd=self.wt)  # with its markers
        self.k("stage", "spec", "done", refused="not solved yet: calc.py")
        solved = "def fee(x):\n    return round(x / 10)\n"
        (self.wt / "calc.py").write_text(solved)
        self.git("add", "calc.py", cwd=self.wt)
        self.git("merge", "--quit", cwd=self.wt)
        self.k("stage", "spec", "done", refused="was lost")
        Path(self.git("rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD", cwd=self.wt)).write_text(f"{base}\n")
        self.assertTrue(self.k("check", "red")["ok"])
        self.k("stage", "spec", "done")
        self.build_to_review(solved)
        self.assertEqual(self.git("diff", "--name-only", self.compared_with, "--", "calc.py", "other.py", cwd=self.wt), "calc.py")  # not what the base brings
        self.approve_reviews()
        self.k("stage", "approve", "start", refused="has not seen this code")
        no = self.decide("No, do not push this merge")
        self.assertFalse(no["push"], "a no to the merge pushes it")
        self.assertIn("main", no["unapproved"])  # whoever forgot the flag learns what lacks the yes
        self.k("stage", "approve", "start", refused="has not seen this code")
        yes = self.decide("yes", "--push")
        self.assertEqual((yes["push"], yes["unapproved"]), (True, None))

        self.start_approve()
        self.commit()
        self.assertEqual(self.git("rev-parse", "HEAD^1", "HEAD^2", cwd=self.wt).split(), [head, base])
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}", cwd=self.wt)
        self.finish("human", "--pr", PR)

    def solve(self):
        """The base is merged in: its conflict solved, and the line up to the reviews."""
        self.artifact("brief.md", "# Fee\n\n- [ ] AC1: 10%, rounded (T1)")
        solved = "def fee(x):\n    return round(x / 10)\n"
        (self.wt / "calc.py").write_text(solved)
        (self.wt / "test_fee.py").write_text(TEST.format(expected=10))
        self.git("add", "calc.py", cwd=self.wt)
        self.rebuild(solved)

    def test_what_lacks_the_yes_is_named_whole(self):
        """The merge and a change of their own review: one flag lets both out."""
        self.base_moves()
        self.adopt()
        self.intake_pr()
        self.comments(mergeable="CONFLICTING")
        self.k("comments")
        self.repair("--pr-comments", decision="rename it")
        self.solve()
        no = self.decide("the merge, but not the new name")
        self.assertFalse(no["push"])
        for what in ("merge of `main`", "asked for"):
            self.assertIn(what, no["unapproved"])

    def test_a_yes_to_the_fixes_is_not_a_yes_to_the_merge(self):
        self.config["allow"].update(thread_replies=True, thread_resolve=True)
        self.save_config()
        rules = self.repo / ".konstruct/conventions.md"
        rules.write_text("# Conventions\n\n## Money\n")
        self.base_moves()
        self.adopt()
        self.intake_pr()
        self.comments("T1", mergeable="CONFLICTING")
        self.k("comments")
        self.artifact("verdicts.json", [{"id": "T1", "verdict": "applies", "reason": "r", "evidence": ["calc.py:2"], "fix": "f"}])
        self.k("verdicts")
        self.teach("T1", stage="outside", rule={"file": "conventions.md", "text": "- Round it.", "under": "## Money"})
        self.repair("--pr-comments")
        self.solve()

        no = self.decide("the fix, but not the merge", "--fix", "T1")
        self.assertFalse(no["push"], "the yes to the fix pushes the merge")
        self.assertNotIn("Round it", rules.read_text())
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.decide("the fix, and close it, but not the merge", "--fix", "T1", "--resolve", "T1", refused="when you approve the result")
        self.k("decide", "--push", refused="are the user's")
        self.assertTrue(self.decide("all of it, then", "--fix", "T1", "--resolve", "T1", "--push")["push"])
        self.assertIn("- Round it.", rules.read_text())  # the no did not lose it
        self.assertFalse(self.decide("wait, not the merge", "--fix", "T1")["push"])
        self.k("stage", "approve", "start", refused="has not seen this code")  # the yes is taken back

    def test_a_merge_that_changes_nothing_is_committed_too(self):
        """What the branch had is right: only the second parent tells the merge from no merge."""
        (self.repo / "test_fee.py").write_text(TEST.format(expected=10))  # so the round has no test to add either
        self.git("add", "test_fee.py")
        self.git("commit", "-qm", "its test")
        self.git("push", "-q", "origin", BRANCH)
        self.git("switch", "-q", "main")
        (self.repo / "calc.py").write_text("def fee(x):\n    return round(x)\n")
        self.git("commit", "-qm", "meanwhile", "calc.py")
        self.git("push", "-q", "origin", "main")
        base, head = self.git("rev-parse", "HEAD"), self.git("rev-parse", BRANCH)
        self.git("switch", "-q", BRANCH)
        self.adopt()
        self.intake_pr()
        self.comments(mergeable="CONFLICTING")
        self.k("comments")
        self.repair("--pr-comments")
        self.artifact("brief.md", "# Fee\n\n- [ ] AC1: 10%, rounded down")
        ours = "def fee(x):\n    return x // 10\n"
        (self.wt / "calc.py").write_text(ours)
        self.git("add", "calc.py", cwd=self.wt)
        self.rebuild(ours)
        self.decide("yes", "--push")

        self.start_approve()  # until here the merge is under way, as it must be
        self.finish("human", "--pr", PR, refused="not committed yet")
        self.commit()
        self.assertEqual(self.git("rev-parse", "HEAD^1", "HEAD^2", cwd=self.wt).split(), [head, base])
        self.finish("human", "--pr", PR)

    def test_a_round_cut_off_after_the_merge_repeats_the_setup(self):
        resume = ("start", "--ticket", "PR-7", "--fix")
        self.config["worktree"]["setup"] = "install"
        self.save_config()
        self.base_moves()
        self.adopt()
        self.intake_pr()
        self.comments(mergeable="CONFLICTING")
        self.k("comments")
        self.assertEqual(self.repair("--pr-comments")["setup"], "install")
        self.assertEqual(self.k(*resume)["setup"], "install", "the session ends there and nobody prepares the worktree")
        self.config["worktree"]["setup"] = "install --all"  # it failed, and the contract was fixed
        self.save_config()
        self.k("stage", "spec", "start")
        self.assertEqual(self.k(*resume)["setup"], "install --all")
        self.k("stage", "spec", "blocked", "--note", self.text("both sides want different things"))
        self.assertEqual(self.k(*resume)["setup"], "install --all")
        self.solve()
        self.assertIsNone(self.k(*resume)["setup"])

    def test_a_round_without_the_merge_repeats_no_setup(self):
        self.config["worktree"]["setup"] = "install"
        self.save_config()
        self.adopt()
        self.intake_pr()
        self.comments()
        self.k("comments")
        self.repair("--pr-comments", decision="round down")
        self.assertIsNone(self.k("start", "--ticket", "PR-7", "--fix")["setup"])

    def test_conflicts_that_are_not_there(self):
        self.adopt()
        self.intake_pr()
        self.comments(mergeable="UNKNOWN")
        found = self.k("comments")
        self.assertEqual((found["conflicts"], found["conflicts_known"]), (None, False))
        self.repair("--pr-comments", refused="no comment has something to fix")
        self.comments(mergeable="CONFLICTING")  # GitHub is late: the branch already has all of main
        self.k("comments")
        self.repair("--pr-comments", refused="run `comments` again")
        self.assertEqual((self.k("show")["status"], self.git("status", "--porcelain", cwd=self.wt)), ("done", ""))

    def test_the_base_is_not_merged_over_other_work(self):
        self.base_moves()
        self.adopt()
        self.intake_pr()
        self.comments(mergeable="CONFLICTING")
        self.k("comments")
        (self.wt / "calc.py").write_text("mine\n")
        self.repair("--pr-comments", refused="uncommitted work")
        self.assertEqual((self.wt / "calc.py").read_text(), "mine\n")

    def test_the_author_pushes_between_rounds(self):
        """The next round reviews only what comes after."""
        self.adopt()
        self.intake_pr()
        self.comments("T1")
        self.k("comments")
        self.artifact("verdicts.json", [{"id": "T1", "verdict": "nothing", "reason": "r"}])
        self.k("verdicts")
        self.decide("ok")
        self.git("commit", "-q", "--allow-empty", "-m", "more by hand")
        self.git("push", "-q", "origin", BRANCH)
        self.git("pull", "-q", "--ff-only", "origin", BRANCH, cwd=self.wt)
        self.comments("T1", "T3")
        self.assertEqual([c["id"] for c in self.k("comments")["pending"]], ["T3"])
        self.assertEqual(self.k("show")["base_sha"], self.git("rev-parse", "HEAD"))
        self.k("clean")
        self.assertEqual(self.adopt("--restart", "--fix")["ticket"], "PR-7")

    def test_clean_from_inside_the_run(self):
        self.adopt()
        subprocess.run([sys.executable, str(CLI), "clean", "--run", "."], cwd=self.run_dir, env=self.env, capture_output=True, check=True)
        self.assertFalse(self.wt.exists())

    def test_clean_keeps_a_commit_that_is_nowhere_else(self):
        self.adopt()
        self.intake_pr()  # nothing to fix: its approval counts as done
        self.git("commit", "-q", "--allow-empty", "-m", "by hand", cwd=self.wt)
        self.k("clean", refused="was not pushed")
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}", cwd=self.wt)
        self.k("clean")
        self.assertFalse(self.wt.exists())

    def test_what_the_users_own_review_asks_for_needs_no_comment(self):
        self.adopt()
        self.intake_pr()
        self.repair("--pr-comments", decision="round down")
        self.assertEqual((self.k("show")["ask"], self.k("show")["stages"]["spec"]["status"]), (False, "pending"))


if __name__ == "__main__":
    unittest.main()
