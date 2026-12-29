"""An adopted pull request where only Copilot wrote, in a repo that lets its comments out without asking."""
import unittest

import test_adopt
from support import github
from support.base import PR


class AdoptCopilot(test_adopt.AdoptBase):
    def test_words_at_its_intake_make_the_first_round_theirs(self):
        self.config["rules"]["copilot_fixes"] = "allowed"
        self.save_config()
        self.enter(self.k("start", "--pr", PR))
        self.stop("intake", answer="it is 10%, and rename it")
        self.artifact("brief.md", "# Fee\n\nWhat it does.")
        self.k("stage", "intake", "done")
        by_copilot = github.comment("c", login="copilot-pull-request-reviewer", team="NONE", kind="Bot")
        (self.tmp / "pr.json").write_text(github.pull(self.git("rev-parse", "HEAD"), [github.thread("C1", by_copilot)]))
        self.k("comments")
        self.artifact("verdicts.json", [{"id": "C1", "verdict": "applies", "reason": "r", "evidence": ["calc.py:2"], "fix": "f"}])
        self.k("verdicts")
        self.teach("C1", stage="outside")
        self.repair("--pr-comments", reason="fix")
        s = self.k("show")
        self.assertEqual((s["spoke"], s["unasked"], s["comments"]["C1"]["approved"]), (True, False, None))


if __name__ == "__main__":
    unittest.main()
