"""A real temporary repo, and the steps of the line that the tests repeat over it."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts/konstruct.py"
PR = "https://github.com/acme/shop/pull/7"
TEST = """import unittest
from calc import fee
class T(unittest.TestCase):
    def test_fee(self):
        self.assertEqual(fee(100), {expected})
"""
AC1 = {"id": "AC1", "tests": ["test_fee.py"], "run": f"{sys.executable} -m unittest test_fee", "red_match": "0 != 10"}
FAKE_GRAPHIFY = """#!/bin/sh
[ "$1" = --version ] && echo graphify 9.9 && exit
mkdir -p "$GRAPHIFY_OUT" && ls *.py > "$GRAPHIFY_OUT/graph.json"
"""  # its graph is the list of modules


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.env = {**os.environ, "KONSTRUCT_HOME": str(self.tmp / "home"), "GIT_CONFIG_GLOBAL": "/dev/null",
                    "PATH": f"{self.tmp}/tools:{os.environ['PATH']}",
                    **{f"GIT_{w}_{k}": "t@example.com" for w in ("AUTHOR", "COMMITTER") for k in ("NAME", "EMAIL")}}
        self.make_tools()
        self.make_repo()

    def make_tools(self):
        (self.tmp / "tools").mkdir()
        self.graphify = self.tool("graphify", FAKE_GRAPHIFY)
        self.tool("uv", f'#!/bin/sh\necho "$*" >> {self.tmp}/upgrades\n')
        self.tool("gh", "#!/bin/sh\necho error connecting to api.github.com >&2\nexit 1\n")  # `start` asks about the delivered runs: never the real GitHub
        self.tool("orca", "#!/bin/sh\nexit 1\n")  # nor a real bot
        version = re.search(r'^PLAYWRIGHT = "(.+)"', CLI.read_text(), re.M)[1]
        self.playwright = self.tmp / f"home/playwright-{version}/node_modules/.bin/playwright"
        self.playwright.parent.mkdir(parents=True)
        shutil.copy(Path(__file__).with_name("fake_playwright.py"), self.playwright)
        self.playwright.chmod(0o755)

    def make_repo(self):
        self.repo = self.tmp / "shop"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.config = json.loads((ROOT / "skills/init/assets/config.json").read_text())
        self.config["repo"]["remote"] = None
        self.config["allow"] = dict.fromkeys(self.config["allow"], False)
        self.config["limits"].update(command_timeout=20, repair_rounds=1)
        self.config["worktree"]["copy"] = [".env*", "calc.py"]
        self.save_config()
        (self.repo / "calc.py").write_text("def fee(x):\n    return 0\n")
        (self.repo / ".gitignore").write_text("__pycache__/\n.env\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        (self.repo / ".env").write_text("SECRET=1\n")

    # --- the world around the repo

    def tool(self, name, script):
        """A fake command, found before the real one."""
        path = self.tmp / "tools" / name
        path.write_text(script)
        path.chmod(0o755)
        return path

    def save_config(self):
        (self.repo / ".konstruct").mkdir(exist_ok=True)
        (self.repo / ".konstruct/config.json").write_text(json.dumps(self.config))

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def add_origin(self):
        """A remote with what the repo has now. Returns a teammate's clone of it."""
        self.bare, mate = self.tmp / "origin.git", self.tmp / "mate"
        self.git("clone", "-q", "--bare", str(self.repo), str(self.bare))
        self.git("clone", "-q", str(self.bare), str(mate))
        self.git("remote", "add", "origin", str(self.bare))
        self.config["repo"]["remote"] = "origin"
        self.save_config()
        return mate

    def other_repo(self, name):
        """Another repo of the same product, next to this one."""
        repo = self.tmp / name
        repo.mkdir()
        (repo / "schema.graphql").write_text("type Query { a: Int }\n")
        for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-qm", "base")):
            self.git(*args, cwd=repo)
        return repo

    # --- konstruct

    def k(self, *args, refused=None, note="It works."):
        """Runs konstruct.py and returns what it answers. `refused`: words of the reason why it must say no."""
        if args[0] == "stage" and args[2] == "done" and note:  # no stage closes without saying what it got
            args = (*args, "--note", self.text(note))
        if args[0] not in ("start", "config", "list", "place", "trial", "notify"):
            args = (*args, "--run", str(self.run_dir))
        r = subprocess.run([sys.executable, str(CLI), *map(str, args)], cwd=self.repo, env=self.env, capture_output=True, text=True,
                           timeout=120)  # a lock that waits must fail here, not hang
        self.assertEqual(r.stderr, "")
        out = json.loads(r.stdout)
        if refused:
            self.assertIn(refused, out.get("refused", f"NOT REFUSED: {out}"))
        else:
            self.assertNotIn("refused", out)
        return out

    def text(self, words):
        """Free text goes to konstruct in a file."""
        fd, path = tempfile.mkstemp(dir=self.tmp)
        with open(fd, "w") as f:
            f.write(words)
        return f"@{path}"

    def artifact(self, name, text="x"):
        (self.run_dir / name).write_text(text if isinstance(text, str) else json.dumps(text))

    def criteria(self, *criteria):
        self.artifact("spec.json", {"criteria": list(criteria)})

    def edit_state(self, **over):
        self.artifact("state.json", {**self.k("show"), **over})

    def commit(self):
        self.git("add", "-A", cwd=self.wt)
        self.git("commit", "-qm", "feat: fee", cwd=self.wt)

    # --- what the user and the agents say

    def repair(self, *flags, reason="x", decision=None, refused=None):
        if decision:
            flags = (*flags, "--user-decision", self.text(decision))
        return self.k("repair", "--reason", self.text(reason), *flags, refused=refused)

    def decide(self, words, *flags, refused=None):
        return self.k("decide", "--user-decision", self.text(words), *flags, refused=refused)

    def teach(self, *comments, refused=None, **over):
        """The retro found one cause for these comments, without anything to propose."""
        self.artifact("retro.json", [{"comments": list(comments), "stage": "review", "cause": "c", **over}])
        return self.k("lessons", refused=refused)

    def finish(self, classification="safe", *flags, refused=None):
        return self.k("stage", "approve", "done", "--classification", classification, *flags, refused=refused)

    # --- the line, stage by stage

    def start(self, *flags):
        return self.enter(self.k("start", "--ticket", "SHOP-1", "--url", "https://example.com/1", *flags))

    def enter(self, started):
        """From here on, the tests work in this run."""
        self.run_dir, self.wt = Path(started["run"]), Path(started["state"]["worktree"])
        return started

    def intake(self):
        self.start()
        self.k("stage", "intake", "start")
        self.artifact("brief.md", "# Add `fee` $(boom)\n\n- [ ] AC1: fee is 10%")
        self.k("branch", "--name", "feat/fee")
        self.k("stage", "intake", "done")

    def spec(self, expected=10, **criterion):
        self.k("stage", "spec", "start")
        (self.wt / "test_fee.py").write_text(TEST.format(expected=expected))
        self.artifact("spec.md")
        self.criteria({**AC1, **criterion})
        return self.k("check", "red")

    def build(self, code="def fee(x):\n    return x * 10 // 100\n"):
        self.k("stage", "build", "start")
        (self.wt / "calc.py").write_text(code)
        self.artifact("build.md")
        return self.k("check", "green")

    def start_reviews(self):
        for name in ("security", "review"):
            self.compared_with = self.k("stage", name, "start")["base"]
            self.artifact(f"{name}.md")

    def approve_reviews(self):
        for name in ("security", "review"):
            self.k("stage", name, "done", "--verdict", "approved")

    # --- shortcuts: everything up to a point

    def to_build(self, **criterion):
        self.intake()
        self.assertTrue(self.spec(**criterion)["ok"])
        self.k("stage", "spec", "done")

    def build_to_review(self, *code):
        self.assertTrue(self.build(*code)["ok"])
        self.k("stage", "build", "done")
        self.start_reviews()

    def to_review(self, **criterion):
        self.to_build(**criterion)
        self.build_to_review()

    def stop(self, stage="spec", *, answer=None):
        """The stage stops with a question. With an answer, the user's words start it again."""
        self.k("stage", stage, "start")
        self.k("stage", stage, "blocked", "--note", self.text("round up or down?"))
        if answer:
            self.k("stage", stage, "start", "--user-decision", self.text(answer))

    def rebuild(self, code, answer=None):
        """The line again after a repair, up to the reviews. `answer`: what the user said when the spec stopped to ask."""
        if answer:
            self.stop(answer=answer)
        else:
            self.k("stage", "spec", "start")
        self.artifact("spec.md")
        self.criteria({**AC1, "guard": "it works"})
        self.assertTrue(self.k("check", "red")["ok"])
        self.k("stage", "spec", "done")
        self.build_to_review(code)
        self.approve_reviews()

    def start_approve(self):
        self.k("stage", "approve", "start")
        self.artifact("pr.md")

    def to_approve(self):
        self.to_review()
        self.approve_reviews()
        self.start_approve()

    def to_delivered(self):
        self.to_approve()
        self.commit()
        self.finish("safe")
