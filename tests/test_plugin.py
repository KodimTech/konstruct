"""What the plugin offers and says: its commands, the scripts they run, its texts and the README's way out of the old board."""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

from support.base import CLI, ROOT, Base

LABEL = "tech.kodim.konstruct.board"
OLD = re.compile(r"\bboard\b|\bpanel\b|\btablero\b|\b4517\b|KONSTRUCT_PORT", re.I)


def sections(text):
    """The README, cut at its headings."""
    return re.split(r"(?m)^(?=##+ )", text)


class Offers(Base):
    def test_only_the_line_of_agents(self):
        self.assertEqual(sorted(p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")), ["fix", "init", "run"])
        self.assertEqual([name for name in ("board.py", "web") if (ROOT / "scripts" / name).exists()], [])

    def test_no_repo_can_be_opened_to_merging(self):
        """Not even where the last version did it: that is ignored, and the client and the project stay."""
        path = self.tmp / "home/projects.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({str(self.repo): {"client": "Acme", "project": "Store", "merge": True}}))
        r = subprocess.run([sys.executable, str(CLI), "place", "--merge", "on"], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, "`place --merge` still works")
        place = self.k("place")["place"]
        self.assertEqual((place["client"], place["project"]), ("Acme", "Store"))

    def test_run_and_fix_only_execute_konstruct(self):
        for skill in "run", "fix":
            text = "".join(p.read_text() for folder in {skill, "run"} for p in (ROOT / "skills" / folder).rglob("*.md"))
            self.assertEqual(set(re.findall(r"scripts/([\w.-]+)", text)), {"konstruct.py"}, f"/konstruct:{skill}")


class Texts(unittest.TestCase):
    def test_nothing_sends_the_user_to_the_old_board(self):
        """Only the note of the README that turns it off, found by the name of its service, may name it."""
        texts = {str(p.relative_to(ROOT)): p.read_text() for folder in (".claude-plugin", ".konstruct", "agents", "skills") for p in (ROOT / folder).rglob("*") if p.is_file()}
        texts["README.md"] = "".join(s for s in sections((ROOT / "README.md").read_text()) if LABEL not in s)
        found = [f"{name}:{n}: {line.strip()[:120]}" for name, text in texts.items() for n, line in enumerate(text.splitlines(), 1) if OLD.search(line)]
        self.assertFalse(found, "they still name the old board:\n" + "\n".join(found))

    def test_what_goes_to_a_new_ticket_is_never_a_question(self):
        when_to_ask = (ROOT / "skills/run/references/line.md").read_text().partition("\n## When to stop and ask\n")[2].partition("\n## ")[0]
        self.assertRegex(when_to_ask, r"`scope\.md` sends to a new ticket is never a question", "the line stops to ask about what `scope.md` leaves out")

    def test_this_repo_has_no_screens_to_check(self):
        qa = json.loads((ROOT / ".konstruct/config.json").read_text())["qa"]
        self.assertEqual((qa["enabled"], qa["services"]), (False, []))


class OldService(Base):
    """The commands of the README, with a fake launchctl and a temporary HOME. Never the real service."""

    def setUp(self):
        super().setUp()
        notes = [s for s in sections((ROOT / "README.md").read_text()) if LABEL in s]
        self.assertEqual(len(notes), 1, "the README has no note to turn the old service off")
        self.blocks = [b for b in re.findall(r"(?ms)^[ \t]*```\w*\n(.*?)^[ \t]*```", notes[0]) if not b.lstrip().startswith(("/", "claude "))]
        self.assertTrue(self.blocks, "the note has no commands")
        # Only these programs exist for the commands of the README, and none can reach a real process.
        self.assertNotRegex("".join(self.blocks), r"(?<![\w~.$}/])/(?:s?bin|usr|opt|Users|System)\b|sudo|KONSTRUCT_HOME=")
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name in ("rm", "id", "sleep", "cat", "ls", "grep"):
            (self.bin / name).symlink_to(shutil.which(name))
        for name in ("launchctl", "pkill", "killall", "lsof", "pgrep", "xargs", "open"):
            (self.bin / name).write_text(f'#!/bin/sh\necho "{name} $*" >> {self.tmp}/calls\n[ {name} != launchctl ] || exit $(cat {self.tmp}/launchctl-exit)\n')
            (self.bin / name).chmod(0o755)
        self.home = self.tmp / "person"
        self.plist, self.copy = self.home / f"Library/LaunchAgents/{LABEL}.plist", self.home / ".konstruct/board"
        self.kept = [self.home / ".konstruct" / name for name in ("runs/shop-1/SHOP-1/state.json", "projects.json", "notify.json")]

    def follow(self, launchctl=0):
        (self.tmp / "launchctl-exit").write_text(str(launchctl))
        (self.tmp / "calls").write_text("")
        for path in (self.plist, self.copy / "board.py", self.copy / "web/index.html", *self.kept):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}")
        self.again()

    def again(self):
        for block in self.blocks:
            subprocess.run(["/bin/sh", "-c", block], cwd=self.tmp, env={"HOME": str(self.home), "PATH": str(self.bin), "USER": "person"}, capture_output=True, timeout=20)

    def test_it_is_gone_and_does_not_come_back(self):
        self.follow()
        calls = (self.tmp / "calls").read_text().splitlines()
        self.assertTrue(any(c.startswith(f"launchctl bootout gui/{os.getuid()}") and LABEL in c for c in calls), calls)
        self.assertEqual((self.plist.exists(), self.copy.exists()), (False, False))
        self.assertTrue(all(path.exists() for path in self.kept), "the runs or their settings are gone")
        self.assertTrue(any(c.startswith(("pkill", "lsof")) and ("board.py" in c or "4517" in c) for c in calls), "one opened without the service goes on")

    def test_also_if_it_is_not_loaded_now(self):
        """launchd says no, and the file would start it at the next login."""
        self.follow(launchctl=3)
        self.assertEqual((self.plist.exists(), self.copy.exists()), (False, False))
        self.again()  # nothing left: it does no harm
        self.assertTrue(all(path.exists() for path in self.kept))


if __name__ == "__main__":
    unittest.main()
