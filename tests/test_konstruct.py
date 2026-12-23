"""End-to-end over a real temporary repo. Run: tests/run.sh"""
import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI, BOARD = ROOT / "scripts/konstruct.py", ROOT / "scripts/board.py"
WEB = ROOT / "scripts/web"
# A page without a browser: enough for the board's modules to draw on it, and for the tests to read what they drew.
FAKE_PAGE = """
class Fake {
  constructor(tag) { Object.assign(this, { tagName: tag.toUpperCase(), attributes: '', childNodes: [], dataset: {} }) }
  setAttribute(name, value) { this.attributes += ` ${name}="${value}"` }
  append(...nodes) { this.childNodes.push(...nodes.map(node => node instanceof Fake ? node : String(node))) }
  replaceChildren(...nodes) { this.childNodes = nodes }
  querySelector() { return new Fake('summary') }
  addEventListener() {}
  close() {}
  get text() { return this.childNodes.map(node => node.text ?? node).join(' ') }
  get html() { const tag = this.tagName.toLowerCase(); return `<${tag}${this.attributes}>${htmlOf(this.childNodes)}</${tag}>` }
}
const htmlOf = nodes => nodes.map(node => node.html ?? node.replace(/</g, '&lt;')).join('')
const textOf = nodes => nodes.map(node => node.text ?? node).join(' ')
const byId = {}
const fakes = { document: { createElement: tag => new Fake(tag), getElementById: id => byId[id] ??= new Fake('div') }, location: { hash: '' }, localStorage: {} }
for (const [name, value] of Object.entries(fakes)) Object.defineProperty(globalThis, name, { value, writable: true, configurable: true })
"""
TEST = "import unittest\nfrom calc import fee\nclass T(unittest.TestCase):\n    def test_fee(self):\n        self.assertEqual(fee(100), {expected})\n"
RUN = f"{sys.executable} -m unittest test_fee"

FAKE_UV = """#!{python}
import sys
open("{tmp}/upgrades", "a").write(" ".join(sys.argv[1:]) + "\\n")
"""
# `playwright test` without a browser: a test ends as its body says, and its error is the page it saw.
FAKE_PLAYWRIGHT = """#!{python}
import json, os, re, sys, urllib.request
from pathlib import Path
out, url, args = Path(os.environ["QA_OUT"]), os.environ["QA_URL"], sys.argv
listing, specs = "--list" in args, []
page = "" if listing else urllib.request.urlopen(url).read().decode()
for line, code in enumerate((out / "checks.js").read_text().split("\\n"), 1):
    code = re.sub(r"/\\*.*?\\*/|^\\s*//.*", "", code)  # as Playwright, which sees no test nor tag there
    if not (m := re.search(r"test\\('(.+?)'(.*)", code)):
        continue
    (title, body), at = m.groups(), "checks.js:" + str(line) + ":" + str(m.start() + 5)
    spec = dict(title=title, tags=re.findall(r"'@(\\w+)'", body), file="checks.js", line=line, column=m.start() + 5, tests=[dict(results=[])])
    if edited := re.search(("lists" if listing else "runs") + " and edits (.+)", body):
        Path(edited[1]).write_text("edited")
    if listing:
        specs.append(spec)
    if at not in args or "vanishes" in body:
        continue
    open("{tmp}/browsed", "a").write(title.split(":")[0] + (" alone" if "--workers" in args else "") + "\\n")
    status = "failed" if "fails" in body or "crowded" in body and "--workers" not in args else "skipped" if "skips" in body else "passed"
    video = out / "raw" / title.split(":")[0] / "video.webm"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"0123456789")
    specs.append(dict(spec, tests=[dict(results=[dict(
        status=status, duration=1000, annotations=[] if "stranger" in body else [dict(type="url", description=url)],
        attachments=[dict(name="video", path=str(video))], **(dict(error=dict(message="\\x1b[31m" + page)) if status == "failed" else {{}}))])]))
(out / "report.json").write_text(json.dumps(dict(suites=[dict(specs=[], suites=[dict(specs=specs)])], errors=[])))
"""


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.env = {**os.environ, "KONSTRUCT_HOME": str(self.tmp / "home"), "GIT_CONFIG_GLOBAL": "/dev/null",
                    **{f"GIT_{w}_{k}": "t@example.com" for w in ("AUTHOR", "COMMITTER") for k in ("NAME", "EMAIL")}}
        (self.tmp / "tools").mkdir()
        self.graphify = self.tmp / "tools/graphify"  # its graph is the list of modules
        self.graphify.write_text('#!/bin/sh\n[ "$1" = --version ] && echo graphify 9.9 && exit\n'
                                 'mkdir -p "$GRAPHIFY_OUT" && ls *.py > "$GRAPHIFY_OUT/graph.json"\n')
        (self.tmp / "tools/uv").write_text(FAKE_UV.format(python=sys.executable, tmp=self.tmp))
        version = re.search(r'^PLAYWRIGHT = "(.+)"', CLI.read_text(), re.M)[1]
        self.playwright = self.tmp / f"home/playwright-{version}/node_modules/.bin/playwright"
        self.playwright.parent.mkdir(parents=True)
        self.playwright.write_text(FAKE_PLAYWRIGHT.format(python=sys.executable, tmp=self.tmp))
        for tool in (self.graphify, self.tmp / "tools/uv", self.playwright):
            tool.chmod(0o755)
        self.env["PATH"] = f"{self.tmp}/tools:{os.environ['PATH']}"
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

    def save_config(self):
        (self.repo / ".konstruct").mkdir(exist_ok=True)
        (self.repo / ".konstruct/config.json").write_text(json.dumps(self.config))

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def k(self, *args, refused=None, note="It works."):
        if args[0] == "stage" and args[2] == "done" and note:  # no stage closes without saying what it got
            (self.tmp / "result.txt").write_text(note)
            args = (*args, "--note", f"@{self.tmp / 'result.txt'}")
        if args[0] not in ("start", "config", "list", "place", "trial"):
            args = (*args, "--run", str(self.run_dir))
        r = subprocess.run([sys.executable, str(CLI), *map(str, args)], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stderr, "")
        out = json.loads(r.stdout)
        if refused:
            self.assertIn(refused, out.get("refused", f"NOT REFUSED: {out}"))
        else:
            self.assertNotIn("refused", out)
        return out

    def text(self, words):
        f = self.tmp / "message.txt"
        f.write_text(words)
        return f"@{f}"

    def artifact(self, name, text="x"):
        (self.run_dir / name).write_text(text if isinstance(text, str) else json.dumps(text))

    def start(self):
        out = self.k("start", "--ticket", "SHOP-1", "--url", "https://example.com/1")
        self.run_dir, self.wt = Path(out["run"]), Path(out["state"]["worktree"])
        return out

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
        self.artifact("spec.json", {"criteria": [{"id": "AC1", "tests": ["test_fee.py"], "run": RUN, "red_match": "0 != 10", **criterion}]})
        return self.k("check", "red")

    def build(self, code="def fee(x):\n    return x * 10 // 100\n"):
        self.k("stage", "build", "start")
        (self.wt / "calc.py").write_text(code)
        self.artifact("build.md")
        return self.k("check", "green")

    def to_verify(self):
        self.intake()
        self.assertTrue(self.spec()["ok"])
        self.k("stage", "spec", "done")
        self.assertTrue(self.build()["ok"])
        self.k("stage", "build", "done")
        self.k("stage", "verify", "start")
        self.artifact("verify.md")

    def mutate(self, old="* 10", new="* 11"):
        self.artifact("mutations.json", [{"ac": "AC1", "file": "calc.py", "old": old, "new": new}])
        return self.k("check", "mutate")

    def to_approve(self):
        self.to_verify()
        self.reviews()
        self.k("stage", "approve", "start")
        self.artifact("pr.md")

    def reviews(self):
        self.assertTrue(self.mutate()["ok"])
        self.k("stage", "verify", "done", "--verdict", "approved")
        for name in ("security", "review"):
            self.k("stage", name, "start")
        for name in ("security", "review"):
            self.artifact(f"{name}.md")
            self.k("stage", name, "done", "--verdict", "approved")

    def rebuild(self, code):
        """The line again after a repair, up to the reviews."""
        self.assertTrue(self.build(code)["ok"])
        self.k("stage", "build", "done")
        self.k("stage", "verify", "start")
        self.artifact("verify.md")
        self.reviews()

    def other(self, name):
        """Another repo of the same product, next to this one."""
        repo = self.tmp / name
        repo.mkdir()
        (repo / "schema.graphql").write_text("type Query { a: Int }\n")
        for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-qm", "base")):
            self.git(*args, cwd=repo)
        return repo

    def commit(self):
        self.git("add", "-A", cwd=self.wt)
        self.git("commit", "-qm", "feat: fee", cwd=self.wt)


class Flow(Base):
    def test_ticket_to_safe(self):
        self.to_approve()
        self.k("stage", "approve", "done", "--classification", "safe", refused="not exactly what was reviewed")
        self.commit()
        self.k("stage", "approve", "done", "--classification", "safe")
        s = self.k("show")
        self.assertEqual((s["status"], s["classification"], s["reasons"]), ("done", "safe", []))
        self.assertEqual(self.git("status", "--porcelain"), "")  # the main checkout was never touched
        self.k("clean")
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.k("list")[0]["ticket"], "SHOP-1")
        self.assertEqual(self.k("start", "--ticket", "SHOP-1", "--restart")["mode"], "new")  # delivered, done again

    def test_start_copies_only_ignored_files_and_resumes(self):
        self.assertEqual(self.start()["copied"], [".env"])
        self.assertEqual(self.start()["mode"], "resume")

    def test_graphify_is_required_and_kept_up_to_date(self):
        graph = self.repo / "graphify-out/graph.json"
        out = self.k("config")
        self.assertEqual((out["graph"], out["graphify"]), (str(graph), {"version": "9.9", "not_upgraded": None}))
        self.assertEqual((self.tmp / "upgrades").read_text(), "tool upgrade graphifyy\n")
        self.k("config")
        self.assertEqual(graph.read_text(), "calc.py\n")  # present: checking does not rebuild it
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual((self.repo / ".git/info/exclude").read_text().count("graphify-out"), 1)
        for tool in ("uv", "pipx"):
            (self.tmp / "tools" / tool).write_text("#!/bin/sh\necho offline >&2; exit 1\n")
            (self.tmp / "tools" / tool).chmod(0o755)
        self.assertEqual(self.k("config")["graphify"]["not_upgraded"], "offline")  # never stops the work
        self.graphify.write_text("#!/bin/sh\necho broken >&2; exit 1\n")
        self.k("start", "--ticket", "SHOP-3", refused="built no graph: broken")
        self.assertEqual(self.git("worktree", "list").count("\n"), 0)
        self.graphify.unlink()
        self.env["PATH"] = "/usr/bin:/bin"
        self.k("config", refused="graphify is not installed")

    def test_each_run_has_its_own_graph(self):
        self.intake()
        graph = self.run_dir / "graph/graph.json"
        self.assertEqual(self.k("start", "--ticket", "SHOP-1")["graph"], str(graph))
        self.assertNotIn("extra.py", graph.read_text())
        self.spec()
        self.k("stage", "spec", "done")
        (self.wt / "extra.py").write_text("")
        self.build()
        self.k("stage", "build", "done")
        self.assertIn("extra.py", graph.read_text())  # reviewers see the change
        self.assertNotIn("graph", self.git("status", "--porcelain", cwd=self.wt))
        self.git("checkout", "-q", ".", cwd=self.wt)
        self.git("clean", "-fdq", cwd=self.wt)
        self.k("clean")
        self.assertFalse(graph.exists())

    def test_history_keeps_abandoned_and_restarted_runs(self):
        self.intake()
        self.k("clean")
        self.assertEqual(self.k("show")["status"], "abandoned")
        self.k("start", "--ticket", "SHOP-1", refused="--restart")
        self.k("start", "--ticket", "SHOP-1", "--restart")
        self.assertEqual(sorted(r["status"] for r in self.k("list")), ["abandoned", "running"])

    def test_fix_only_resumes(self):
        fix = ("start", "--ticket", "SHOP-1", "--fix")
        self.k(*fix, refused="no run here")
        self.k(*fix, "--restart", refused="only with --pr")
        self.assertEqual((self.k("list"), len(self.git("worktree", "list").splitlines())), ([], 1))
        self.to_approve()
        self.k(*fix, refused="never delivered")
        self.commit()
        self.k("stage", "approve", "done", "--classification", "safe", "--pr", "https://example.com/pr/1")
        plain = fix[:-1]
        self.k(*plain, refused="was already delivered: `/konstruct:fix SHOP-1`")
        self.assertEqual(self.k(*fix)["mode"], "resume")
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("x"), "--user-decision", self.text("change it"))
        out = self.k(*fix)  # a correction left half way
        self.assertEqual((out["mode"], out["state"]["status"], out["state"]["ask"], out["state"]["reopened"]), ("resume", "running", False, 1))
        self.k(*plain, refused="is being corrected: `/konstruct:fix SHOP-1`")
        self.k("clean")
        self.k(*fix, refused="use --pr 'https://example.com/pr/1' --restart")

    def test_order_is_enforced(self):
        self.start()
        self.k("stage", "build", "start", refused="needs spec")
        self.k("stage", "intake", "done", refused="not running")
        self.k("stage", "intake", "start")
        for note in (None, "It works.\nAnd more.", "x" * 201):
            self.k("stage", "intake", "done", note=note, refused="one sentence")
        self.k("stage", "intake", "done", refused="brief.md")

    def test_with_remote_the_pr_is_required(self):
        bare = self.tmp / "origin.git"
        self.git("clone", "-q", "--bare", str(self.repo), str(bare))
        other = self.tmp / "other"  # a teammate moves main: the run must start from there
        self.git("clone", "-q", str(bare), str(other))
        self.git("commit", "-q", "--allow-empty", "-m", "newer", cwd=other)
        self.git("push", "-q", "origin", "main", cwd=other)
        self.git("remote", "add", "origin", str(bare))
        self.config["repo"]["remote"] = "origin"
        self.config["allow"].update(push=True, pr=True)
        self.save_config()
        self.to_approve()
        self.assertEqual(self.k("show")["base_sha"], self.git("rev-parse", "HEAD", cwd=other))
        self.commit()
        self.k("stage", "approve", "done", "--classification", "safe", refused="--pr <url>")
        self.k("stage", "approve", "done", "--classification", "safe", "--pr", "https://example.com/pr/1")

    def test_another_fetch_does_not_change_the_base(self):
        """Another session fetches its own branch right after ours."""
        bare, main = self.tmp / "origin.git", self.git("rev-parse", "HEAD")
        self.git("clone", "-q", "--bare", str(self.repo), str(bare))
        self.git("remote", "add", "origin", str(bare))
        self.git("checkout", "-qb", "other")
        self.git("commit", "-q", "--allow-empty", "-m", "theirs")
        self.git("push", "-q", "origin", "other")
        self.git("checkout", "-q", "main")
        self.config["repo"]["remote"] = "origin"
        self.save_config()
        real = shutil.which("git")
        (self.tmp / "tools/git").write_text(f"""#!/bin/sh
{real} "$@" || exit
case "$*" in *" fetch "*) {real} -C {self.repo} fetch -q origin other;; esac
""")
        (self.tmp / "tools/git").chmod(0o755)
        self.assertEqual(self.start()["state"]["base_sha"], main)
        self.assertEqual(self.git("for-each-ref", "refs/konstruct"), "")

    def test_a_run_stacked_on_another_branch(self):
        start = ("start", "--ticket", "SHOP-1", "--base")
        self.k(*start, "feat/pay", refused="needs `repo.remote`")
        bare, other = self.tmp / "origin.git", self.tmp / "other"
        self.git("clone", "-q", "--bare", str(self.repo), str(bare))
        self.git("clone", "-q", str(bare), str(other))  # the blocking ticket is only on the remote
        self.git("checkout", "-qb", "feat/pay", cwd=other)
        (other / "pay.py").write_text("x = 1\n")
        self.git("add", "-A", cwd=other)
        self.git("commit", "-qm", "pay", cwd=other)
        self.git("push", "-q", "origin", "feat/pay", cwd=other)
        self.git("remote", "add", "origin", str(bare))
        self.config["repo"]["remote"] = "origin"
        self.config["human_review"]["paths"] = ["**/pay.py"]
        self.save_config()
        for missing in ("feat/nope", "feat/*", "pay", ""):
            self.k(*start, missing, refused=f"`{missing}` is not a branch of origin")
        self.k("start", "--pr", "https://github.com/acme/shop/pull/7", "--base", "feat/pay", refused="--base is for a ticket")
        self.assertEqual((self.k("list"), self.git("worktree", "list").count("\n"), self.git("for-each-ref", "refs/konstruct")), ([], 0, ""))

        out = self.k(*start, "feat/pay")
        s, self.run_dir = out["state"], Path(out["run"])
        self.assertEqual((s["base"], s["base_sha"], s["stacked"]), ("feat/pay", self.git("rev-parse", "HEAD", cwd=other), True))
        self.assertTrue((Path(s["worktree"]) / "pay.py").exists())
        self.assertEqual(self.k(*start, "feat/pay")["mode"], "resume")
        self.k(*start, "main", refused="starts from `feat/pay`, not from `main`")
        self.artifact("brief.md", "# T\nAC1")
        self.k("branch", "--name", "feat/pay", refused="is the base of this run")

        self.to_approve()  # resumes it without --base
        self.assertEqual(self.k("risk")["reasons"], [])  # pay.py is of the other pull request
        self.commit()
        self.k("stage", "approve", "done", "--classification", "safe", refused="must start with the line `Depends on <PR URL>`")
        for wrong in ("[#6](https://github.com/acme/shop/pull/6)", "`main`", "https://github.com/acme/shop/pull/6 and more"):
            self.artifact("pr.md", f"Depends on {wrong}\n\nx")
            self.k("stage", "approve", "done", "--classification", "safe", refused="must start with the line `Depends on <PR URL>`")
        self.artifact("pr.md", "Depends on https://github.com/acme/shop/pull/6\n\nx")
        self.k("stage", "approve", "done", "--classification", "safe", refused="is not of this repo")  # the remote is a folder
        self.git("remote", "set-url", "origin", "https://github.com/acme/shop.git")
        self.git("config", f"url.{bare}.insteadOf", "https://github.com/acme/shop.git")
        gh = self.tmp / "tools/gh"
        gh.write_text(f"""#!/bin/sh
case "$*" in *viewerPermission*) cat {self.tmp}/origin.json;; *"repos/acme/shop") echo '{{"full_name": "acme/shop"}}';; *) echo 'gh: Not Found (HTTP 404)' >&2; exit 1;; esac
""")
        gh.chmod(0o755)
        self.artifact("pr.md", "Depends on https://github.com/acme/api/pull/6\n\nx")
        self.k("stage", "approve", "done", "--classification", "safe", refused="is not of this repo")
        self.artifact("pr.md", "Depends on https://github.com/acme/shop/pull/6\n\nx")
        for branch, fork, why in (("feat/other", False, "is not the pull request of `feat/pay`"), ("feat/pay", True, "is not the pull request of `feat/pay`"), (None, False, "cannot read"), ("feat/pay", False, None)):
            pr = branch and {"title": "Pay", "state": "MERGED", "isCrossRepository": fork, "headRefName": branch, "baseRefName": "main"}
            (self.tmp / "origin.json").write_text(json.dumps({"data": {"repository": {"viewerPermission": "WRITE", "pullRequest": pr}}}))
            self.k("stage", "approve", "done", "--classification", "safe", refused=why)
        self.assertEqual(self.k("show")["depends_on"], "https://github.com/acme/shop/pull/6")

        self.k("clean")
        self.k(*start, "feat/nope", "--restart", refused="is not a branch of origin")
        self.assertEqual(self.k("show")["status"], "done")  # the old run is still in its place
        s = self.k("start", "--ticket", "SHOP-1", "--restart")["state"]
        self.assertEqual((s["base"], s["base_sha"], s.get("stacked")), ("main", self.git("rev-parse", "main"), None))

    def test_failed_start_leaves_nothing_behind(self):
        self.config["worktree"]["copy"] = ["/etc/hosts"]
        self.save_config()
        self.k("start", "--ticket", "SHOP-1", refused="worktree.copy")
        self.config["worktree"]["copy"] = []
        self.save_config()
        self.assertEqual(self.start()["mode"], "new")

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

    def test_push_needs_a_remote_and_paths_are_required(self):
        self.config["allow"]["push"] = True
        self.config["human_review"] = {"max_lines": 400, "path": []}
        self.save_config()
        out = self.k("config", refused="`push` needs `repo.remote`")["refused"]
        self.assertIn("human_review.paths", out)

    def test_every_permission_needs_an_answer(self):
        self.config["allow"]["thread_replies"] = None  # as in the template: never asked
        del self.config["allow"]["issue_create"]
        self.save_config()
        self.k("config", refused="thread_replies, issue_create must be true or false")
        self.config["allow"] = ["push"]
        self.save_config()
        self.k("config", refused="must be true or false")

    def test_bad_config(self):
        self.config["allow"].update(pr=True, merge=True)
        self.config["commands"]["gate"] = ["lint"]
        self.save_config()
        out = self.k("config", refused="unknown ['merge']")["refused"]
        self.assertIn("`pr` needs `push`", out)
        self.assertIn("`lint`, which has no command", out)


class Trial(Base):
    """`trial`: what init runs to prove that a new worktree works."""
    SERVER = f"{sys.executable} -m http.server --bind 127.0.0.1"

    def setUp(self):
        super().setUp()
        self.left = self.tmp / "worktrees/shop/konstruct-trial"
        self.config["worktree"].update(setup="test -f .env && echo x > .env.local", teardown=f"cat .env.local > {self.tmp}/dropped")
        self.config["commands"]["test_one"] = f"{sys.executable} {{path}}"
        (self.repo / ".gitignore").write_text("__pycache__/\n.env\n.env.local\n")
        self.git("commit", "-qam", "ignore")

    def trial(self, services=(), args=("--test", "calc.py"), **kw):
        self.config["qa"] = {"enabled": True, "services": list(services)} if services else {}
        self.save_config()
        out = self.k("trial", *args, **kw)
        self.assertFalse(self.left.exists())
        self.assertEqual(self.git("worktree", "list").count("\n"), 0)
        return out

    def test_prepares_tests_serves_and_undoes(self):
        self.other("api")
        out = self.trial([{"name": "api", "repo": "../api", "run": f"pwd > {self.tmp}/api-ran; {self.SERVER} {{api}}", "url": "http://localhost:{api}/"},
                          {"name": "web", "run": f"echo {{api}} {{web}} > {self.tmp}/web-ran; {self.SERVER} {{web}}", "url": "http://127.0.0.1:{web}/calc.py"}])
        self.assertTrue(out["ok"], out)
        self.assertEqual([x["step"] for x in out["steps"]], ["setup", "test_one", "services", "browser", "teardown"])
        self.assertEqual((self.tmp / "api-ran").read_text().strip(), str(self.tmp / "api"))
        api, web = (self.tmp / "web-ran").read_text().split()  # one service can point to another
        self.assertNotEqual(api, web)
        self.assertTrue((self.tmp / "dropped").exists())
        for port in (api, web):  # nothing stays running
            with self.assertRaises(OSError):
                http.client.HTTPConnection("127.0.0.1", int(port), timeout=1).connect()

    def test_says_what_failed(self):
        self.config["worktree"]["setup"] = "echo no database; exit 3"
        out = self.trial([{"name": "web", "run": "touch never", "url": "http://localhost:{web}"}])
        self.assertEqual((out["ok"], out["steps"][0]["exit"], out["steps"][0]["output"]), (False, 3, "no database\n"))
        self.assertEqual([x["step"] for x in out["steps"]], ["setup", "teardown"])
        self.config["worktree"]["setup"] = "echo 1 > .env.local; echo '#' >> calc.py"  # would end in every PR
        out = self.trial([{"name": "web", "run": "echo boom; exit 4", "url": "http://localhost:{web}"}])
        self.assertEqual(out["changed_files"], ["M calc.py"])
        self.assertIn("ended with 4\nboom", out["steps"][2]["output"])

    def test_a_taken_port_is_never_taken_for_the_worktree(self):
        other = subprocess.Popen([sys.executable, "-c", "import http.server as h; s = h.HTTPServer(('127.0.0.1', 0), h.SimpleHTTPRequestHandler); print(s.server_port, flush=True); s.serve_forever()"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=self.tmp)
        self.addCleanup(lambda: (other.kill(), other.wait(), other.stdout.close()))
        web = {"name": "web", "run": "true", "url": f"http://127.0.0.1:{other.stdout.readline().strip()}"}
        self.assertIn("Stop it first", self.trial([web])["steps"][2]["output"])
        self.other("api")
        out = self.trial([{**web, "repo": "../api"}])  # another repo's service may be the one the user already runs
        self.assertTrue(out["steps"][2]["up"][0]["already_running"])
        self.assertIsNone(other.poll())

    def test_services_are_checked(self):
        self.trial([{"name": "web", "run": "x", "url": "https://staging.example.com"}], refused="url must be local")
        self.trial([{"name": "web", "run": "x"}], refused="needs name, run and url")
        self.config["qa"] = {"enabled": True}
        self.save_config()
        self.k("config", refused="qa.enabled needs qa.services")

    def test_clean_runs_teardown_and_keeps_unsaved_work(self):
        self.save_config()
        self.start()
        (self.wt / ".env.local").write_text("db_shop_1")
        (self.wt / "new.py").write_text("")
        self.k("clean", refused="uncommitted work")
        self.assertFalse((self.tmp / "dropped").exists())
        (self.wt / "new.py").unlink()
        self.config["worktree"]["teardown"], good = "echo no server; exit 1", self.config["worktree"]["teardown"]
        self.save_config()
        self.k("clean", refused="no server")
        self.assertTrue(self.wt.exists())
        self.config["worktree"]["teardown"] = good
        self.save_config()
        self.k("clean")
        self.assertEqual((self.tmp / "dropped").read_text(), "db_shop_1")
        self.assertFalse(self.wt.exists())

    def test_a_failed_setup_can_be_fixed_and_resumed(self):
        self.save_config()
        self.start()
        self.config["worktree"]["setup"] = "true"
        self.save_config()
        out = self.start()
        self.assertEqual((out["mode"], out["setup"], self.k("show")["config"]["worktree"]["setup"]), ("resume", "true", "true"))
        self.k("stage", "intake", "start")
        self.assertIsNone(self.start()["setup"])

    def test_folders_the_team_does_not_want_stay_out_of_git(self):
        self.config["repo"]["local_only"] = [".kickoff"]
        self.save_config()
        (self.repo / ".kickoff").mkdir()
        (self.repo / ".kickoff/prd.md").write_text("x")
        self.k("config")
        self.k("config")
        self.assertNotIn(".kickoff", self.git("status", "--porcelain"))
        self.assertEqual((self.repo / ".git/info/exclude").read_text().count("/.kickoff/"), 1)
        self.config["repo"]["local_only"] = ["src"]
        self.save_config()
        self.k("config", refused="valid folders")


class Qa(Base):
    """The browser stage, with a fake browser; the real one is `qa.config.js` and `qa.js`."""
    CHECK = "test('AC1: the fee shows', { tag: '@together' }, passes)\n"

    def setUp(self):
        super().setUp()
        self.config["qa"] = {"enabled": True, "services": [{"name": "web", "run": f"{sys.executable} -m http.server --bind 127.0.0.1 {{web}}", "url": "http://localhost:{web}/calc.py"}]}
        self.save_config()

    def to_qa(self, **criterion):
        self.intake()
        self.assertTrue(self.spec(**{"browser": True, **criterion})["ok"])
        self.k("stage", "spec", "done")
        self.build()
        self.k("stage", "build", "done")
        self.k("stage", "verify", "start")
        self.artifact("verify.md")
        self.mutate()
        self.k("stage", "verify", "done", "--verdict", "approved")
        return self.k("stage", "qa", "start")

    def checks(self, text):
        (self.run_dir / "qa").mkdir(exist_ok=True)
        (self.run_dir / "qa/checks.js").write_text(text)

    def deliver(self):
        for name in ("security", "review"):
            self.k("stage", name, "start")
            self.artifact(f"{name}.md")
            self.k("stage", name, "done", "--verdict", "approved")
        self.k("stage", "approve", "start")
        self.artifact("pr.md")
        self.commit()

    def test_a_failure_goes_back_to_the_builder(self):
        self.to_qa()
        self.k("check", "qa", refused="checks.js")
        self.checks("test('AC2: other', passes)")
        self.k("check", "qa", refused="AC1")
        self.checks(self.CHECK.replace("passes", "fails"))
        out = self.k("check", "qa")
        self.assertEqual((out["ok"], out["failed"][0]["criterion"], out["services"][0]["repo"]), (False, "the fee shows", "shop"))
        self.assertTrue(out["failed"][0]["why"].startswith("def fee"))  # without the terminal's colors
        self.assertIn("return x * 10", out["failed"][0]["why"])  # the code of the worktree, not of the checkout
        self.artifact("qa.md")
        self.k("stage", "qa", "done", "--verdict", "approved", refused="did not pass")
        self.k("stage", "qa", "done", "--verdict", "changes")
        self.k("stage", "approve", "start", refused="qa done first")
        self.k("repair", "--to", "build", "--reason", self.text("AC1 fails in the browser"))
        self.assertEqual(self.k("show")["stages"]["qa"]["status"], "pending")

    def test_evidence_and_what_nobody_could_prove(self):
        self.to_qa()
        self.checks(self.CHECK)
        self.assertTrue(self.k("check", "qa")["ok"])
        self.artifact("qa.md")
        self.k("stage", "qa", "done", "--verdict", "approved")
        self.deliver()
        self.assertEqual(self.k("risk")["reasons"], [])
        self.assertTrue((self.run_dir / "qa/AC1.webm").exists())

    def test_a_test_that_does_not_run_proves_nothing(self):
        self.to_qa()
        for body, why in (("skips", "ended as skipped"), ("stranger", "import test and expect from 'qa'")):
            self.checks(self.CHECK.replace("passes", body))
            self.assertIn(why, self.k("check", "qa")["failed"][0]["why"])
        self.checks(self.CHECK.replace("passes", "vanishes"))
        self.assertIn("did not run", self.k("check", "qa")["failed"][0]["why"])
        self.checks("// " + self.CHECK)
        self.k("check", "qa", refused="no test in checks.js")
        self.checks(self.CHECK * 2)
        self.k("check", "qa", refused="more than one test")
        self.playwright.unlink()
        self.k("check", "qa", refused="npm install")

    def test_runs_again_only_what_failed(self):
        self.to_qa()
        spec = json.loads((self.run_dir / "spec.json").read_text())
        spec["criteria"] += [{**spec["criteria"][0], "id": i} for i in ("AC11", "AC2")]
        self.artifact("spec.json", spec)
        check = self.CHECK.replace("shows", "shows before AC11: b")  # to mention a criterion is not to be its test
        self.checks(check + "test('AC11: b', { tag: '@together' }, fails)\ntest('AC2: c', { tag: '@alone' }, passes)\n")
        self.k("check", "qa", "--only", "AC11", refused="without --only")
        self.assertEqual(self.k("check", "qa")["passed"], 2)
        self.assertEqual((self.tmp / "browsed").read_text().split("\n"), ["AC1", "AC11", "AC11 alone", "AC2 alone", ""])
        self.checks(check + "test('AC11: b', { tag: '@together' }, passes)\ntest('AC2: c', { tag: '@alone' }, passes)\n")
        self.k("check", "qa", "--only", "AC9", refused="no test for AC9")
        out = self.k("check", "qa", "--only", "AC11")
        self.assertEqual((out["ok"], out["passed"], out["total"]), (True, 3, 3))
        self.assertEqual((self.tmp / "browsed").read_text().split("\n")[4:], ["AC11", ""])
        self.assertTrue(all((self.run_dir / f"qa/{i}.webm").exists() for i in ("AC1", "AC11", "AC2")))
        (self.wt / "calc.py").write_text("def fee(x):\n    return x * 11\n")
        self.k("check", "qa", "--only", "AC11", refused="without --only")  # the others were proven with other code

    def test_results_of_other_code_are_not_kept(self):
        api = self.other("api")
        self.config["qa"]["services"].insert(0, {"name": "api", "repo": "../api", "run": f"{sys.executable} -m http.server --bind 127.0.0.1 {{api}}", "url": "http://localhost:{api}"})
        self.config["qa"]["services"][1]["run"] = "echo > made_by_the_app; " + self.config["qa"]["services"][1]["run"]
        self.save_config()
        self.to_qa()
        spec = json.loads((self.run_dir / "spec.json").read_text())
        spec["criteria"].append({**spec["criteria"][0], "id": "AC2"})
        self.artifact("spec.json", spec)
        self.checks(self.CHECK + "test('AC2: b', { tag: '@together' }, passes)\n")
        self.assertIn("tree_changed", self.k("check", "qa"))
        self.k("check", "qa", "--only", "AC2", refused="without --only")  # AC1 was proven before the app wrote its file
        self.assertTrue(self.k("check", "qa")["ok"])
        self.assertTrue(self.k("check", "qa", "--only", "AC2")["ok"])
        (api / "schema.graphql").write_text("type Query { a: String }\n")
        self.k("check", "qa", "--only", "AC2", refused="without --only")
        self.assertTrue(self.k("check", "qa")["ok"])
        self.checks(self.CHECK + f"test('AC2: b', {{ tag: '@together' }}, passes) // runs and edits {api}/schema.graphql\n")
        out = self.k("check", "qa", "--only", "AC2")
        self.assertEqual((out["ok"], "../api" in out["tree_changed"]), (False, True))  # AC1 was proven with the code before that edit
        self.k("check", "qa", "--only", "AC2", refused="without --only")
        self.assertTrue(self.k("check", "qa")["ok"])
        self.checks(self.CHECK + f"test('AC2: b', {{ tag: '@together' }}, passes) // lists and edits {self.wt}/calc.py\n")
        self.assertIn("this repo", self.k("check", "qa", "--only", "AC2")["tree_changed"])  # an edit right after it starts

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_only_calling_expect_counts(self):
        fake = self.tmp / "node_modules/@playwright/test"
        fake.mkdir(parents=True)
        (fake / "index.js").write_text("""const make = () => Object.assign(() => {}, { soft() {}, poll() {}, configure: make, extend: make })
module.exports = { expect: make(), test: { extend: (fixtures) => fixtures.proof[0] } }""")
        (self.tmp / "count.js").write_text("""const { test: proof, expect } = require(process.argv[2])
const { soft, poll } = expect, slow = expect.configure({})
const page = { url: () => '', waitForTimeout() {}, screenshot() {} }
const proves = (body) => proof({ page }, body, { annotations: [], attachments: [], outputPath: () => '', status: 'passed' }).then(() => true, () => false)
;(async () => {
  const out = []
  for (const body of [() => expect(1), () => soft(1), () => poll(1), () => slow(1), () => slow.soft(1), () => expect.soft, () => expect.poll, () => {}]) out.push(await proves(async () => { body() }))
  console.log(JSON.stringify(out))
})()""")
        r = subprocess.run(["node", self.tmp / "count.js", ROOT / "scripts/qa.js"], env={**self.env, "NODE_PATH": str(self.tmp / "node_modules")}, capture_output=True, text=True)
        self.assertEqual((r.stderr, json.loads(r.stdout or "[]")), ("", [True] * 5 + [False] * 3))

    def test_a_forgotten_or_wrong_tag_never_fails_a_criterion(self):
        self.to_qa()
        spec = json.loads((self.run_dir / "spec.json").read_text())
        spec["criteria"].append({**spec["criteria"][0], "id": "AC2"})
        self.artifact("spec.json", spec)
        self.checks("test('AC1: a', passes)\n" + "test('AC2: b', { tag: '@alone' }, passes)\n")
        self.k("check", "qa", refused="tag AC1, as in")
        self.checks("test('AC1: a', () => {\n  // tag: '@alone'\n  passes })\n" + "test('AC2: b', { tag: ['@slow', '@alone'] }, passes)\n")
        self.k("check", "qa", refused="tag AC1, as in")  # Playwright does not read it there
        self.checks("test('AC1: a', { /* tag: '@alone' */ }, passes)\n" + "test('AC2: b', { tag: '@together' }, passes)\n")
        self.k("check", "qa", refused="tag AC1, as in")
        self.checks("test('AC1: a', { tag: ['@alone', '@together'] }, passes)\n" + "test('AC2: b', { tag: '@together' }, passes)\n")
        self.k("check", "qa", refused="tag AC1, as in")
        self.assertFalse((self.tmp / "browsed").exists())  # refused before running any
        self.checks(self.CHECK + "test('AC2: b', { tag: '@together' }, crowded)\n")
        out = self.k("check", "qa")
        self.assertEqual((out["ok"], out["only_alone"]), (True, ["AC2"]))
        self.checks(self.CHECK + "test('AC2: b', { tag: '@together' }, crowded)\n")
        self.assertFalse(self.k("check", "qa", "--only", "AC2")["ok"])  # it was already by itself: no second chance

    def test_manual_or_a_broken_app_needs_a_person(self):
        self.to_qa()
        (self.run_dir / "qa").mkdir()
        (self.run_dir / "qa/manual.json").write_text('{"AC1": "needs a real phone"}')
        self.assertEqual(self.k("check", "qa")["services"], [])  # nothing to open
        self.artifact("qa.md")
        self.k("stage", "qa", "done", "--verdict", "approved")
        self.assertIn("could not prove: AC1", self.k("risk")["reasons"][0])

    def test_app_that_does_not_come_up(self):
        self.config["qa"]["services"][0]["run"] = "echo no database; exit 1"
        self.save_config()
        self.to_qa()
        self.checks(self.CHECK)
        self.assertIn("no database", self.k("check", "qa")["down"])
        self.artifact("qa.md")
        self.k("stage", "qa", "done", "--verdict", "approved")
        self.deliver()
        self.k("stage", "approve", "done", "--classification", "safe", refused="QA could not open the app")

    def test_only_for_what_shows_on_a_screen(self):
        self.assertEqual(self.to_qa(browser=False)["status"], "done")
        self.deliver()
        self.k("stage", "approve", "done", "--classification", "safe")

    def test_spec_says_what_shows_and_other_repos_have_no_qa(self):
        self.intake()
        self.k("stage", "spec", "start")
        (self.wt / "test_fee.py").write_text(TEST.format(expected=10))
        self.artifact("spec.json", {"criteria": [{"id": "AC1", "tests": ["test_fee.py"], "run": RUN, "red_match": "0 != 10"}]})
        self.k("check", "red", refused="needs `browser`")
        self.k("clean", refused="uncommitted")
        self.config["qa"] = {"enabled": False}
        self.save_config()
        self.k("start", "--ticket", "SHOP-2")
        self.run_dir = self.run_dir.with_name("SHOP-2")
        self.k("stage", "qa", "start", refused="no qa stage")


class Companions(Base):
    """A change here that needs another repo, and the other way round."""

    def setUp(self):
        super().setUp()
        self.web = self.other("web")
        self.config["companions"] = [{"repo": "../web", "when": ["calc.py"], "same_branch": True, "provides": "schema.graphql", "env": "SCHEMA"}]
        self.save_config()

    def web_run(self, **over):
        """The same ticket in the other repo, as its own run leaves it."""
        run, wt = self.tmp / "home/runs/web-1/SHOP-1", self.tmp / "web-wt"
        run.mkdir(parents=True)
        wt.exists() or self.git("worktree", "add", "-q", "-b", "feat/fee", str(wt), cwd=self.web)
        (run / "state.json").write_text(json.dumps({"repo": str(self.web), "ticket": "shop-1", "status": "running", "updated": "2026", "branch": "feat/fee", "pr": None, "worktree": str(wt), **over}))
        return wt

    def test_change_that_needs_the_other_repo(self):
        self.assertEqual(self.start()["companions"][0]["contract"], str(self.web / "schema.graphql"))
        shutil.rmtree(self.tmp / "home")
        self.git("worktree", "remove", "--force", str(self.wt))
        self.to_approve()
        need = self.k("risk")["needs"][0]
        self.assertEqual((need["name"], need["branch"], need["files"]), ("web", "feat/fee", ["calc.py"]))
        self.web_run()
        self.assertEqual(len(self.k("risk")["needs"]), 1)  # started, still without a pull request
        self.k("companion", "--name", "web", refused="one of")
        self.k("companion", "--name", "api", "--pr", "https://x", refused="needs nothing from api")
        self.k("companion", "--name", "web", "--user-decision", self.text("only comments changed"))
        self.assertEqual(self.k("risk")["needs"], [])
        self.commit()
        self.k("stage", "approve", "done", "--classification", "safe")

    def test_a_pull_request_there_settles_it(self):
        self.to_approve()
        self.web_run(pr="https://github.com/a/web/pull/1")
        self.assertEqual(self.k("risk")["needs"], [])

    def test_uses_the_code_of_the_same_ticket(self):
        wt = self.web_run(branch="feat/other")
        there = self.start()["companions"][0]
        self.assertEqual((there["contract"], there["at"], there["run"]["branch"]), (str(wt / "schema.graphql"), "feat/fee", "feat/other"))
        self.artifact("brief.md", "# T\nAC1")
        self.k("branch", "--name", "feat/fee", refused="branch feat/other")
        self.k("branch", "--name", "feat/other")
        self.k("stage", "intake", "start")
        self.artifact("brief.md", "# T\nAC1")
        self.k("stage", "intake", "done")
        self.k("stage", "spec", "start")
        (self.wt / "test_fee.py").write_text(TEST.format(expected=10))
        self.artifact("spec.json", {"criteria": [{"id": "AC1", "tests": ["test_fee.py"], "run": f'echo "$SCHEMA"; {RUN}', "red_match": str(wt)}]})
        self.assertTrue(self.k("check", "red")["ok"])  # its commands read that contract

    def test_teammate_without_the_other_repo(self):
        self.config["companions"][0]["repo"] = "../gone"
        self.save_config()
        self.assertIsNone(self.start()["companions"][0]["path"])
        self.config["companions"] = [{"repo": "../web"}]
        self.save_config()
        self.k("config", refused="`when` or `provides`")


class Spec(Base):
    def test_red_must_fail_for_the_predicted_reason(self):
        self.intake()
        self.assertFalse(self.spec(red_match="another reason")["ok"])
        self.k("stage", "spec", "done", refused="did not pass")

    def test_missing_command_is_not_red(self):
        self.intake()
        self.assertFalse(self.spec(run="no_such_command", red_match="no_such_command")["ok"])

    def test_already_green_is_not_red(self):
        self.intake()
        self.assertFalse(self.spec(expected=0)["ok"])

    def test_every_brief_criterion_is_covered(self):
        self.intake()
        self.spec()
        self.artifact("brief.md", "# x\nAC1 and AC2")
        self.k("check", "red", refused="AC2")

    def test_editing_after_the_check_makes_it_stale(self):
        self.intake()
        self.spec()
        (self.wt / "test_fee.py").write_text(TEST.format(expected=0))
        self.k("stage", "spec", "done", refused="stale")


class Build(Base):
    def test_builder_cannot_change_the_tests(self):
        self.intake()
        self.spec()
        self.k("stage", "spec", "done")
        (self.wt / "test_fee.py").write_text(TEST.format(expected=0))
        self.assertTrue(self.build("def fee(x):\n    return 0\n")["ok"])
        self.k("stage", "build", "done", refused="test_fee.py")

    def test_builder_cannot_change_how_the_tests_run(self):
        self.intake()
        self.spec()
        self.k("stage", "spec", "done")
        spec = json.loads((self.run_dir / "spec.json").read_text())
        spec["criteria"][0]["run"] = "true"
        self.artifact("spec.json", spec)
        self.assertTrue(self.build("def fee(x):\n    return 999\n")["ok"])
        self.k("stage", "build", "done", refused="spec.json")

    def test_gate_commands_must_pass(self):
        self.config["commands"].update(lint="exit 3", gate=["lint"])
        self.save_config()
        self.intake()
        self.spec()
        self.k("stage", "spec", "done")
        self.assertEqual(self.build()["failed"][0]["id"], "lint")


class Verify(Base):
    def test_surviving_mutation_blocks_and_code_is_restored(self):
        self.to_verify()
        before = (self.wt / "calc.py").read_text()
        out = self.mutate(old="// 100", new="/ 100")  # 10.0 == 10: the test does not notice
        self.assertIn("survived", out["failed"][0]["why"])
        self.assertEqual((self.wt / "calc.py").read_text(), before)
        self.k("stage", "verify", "done", "--verdict", "approved", refused="did not pass")

    def test_cannot_mutate_the_test_or_leave_the_worktree(self):
        self.to_verify()
        for file, why in (("test_fee.py", "not the test"), ("./test_fee.py", "not the test"), ("../../shop/calc.py", "outside")):
            self.artifact("mutations.json", [{"ac": "AC1", "file": file, "old": "10", "new": "11"}])
            self.k("check", "mutate", refused=why)

    def test_bad_mutations_are_refused(self):
        self.to_verify()
        (self.wt / "latin.py").write_bytes(b"a = '\xe9'\n")
        self.artifact("mutations.json", [{"ac": "AC1", "file": "latin.py", "old": "a", "new": "b"}])
        self.k("check", "mutate", refused="not UTF-8")
        self.artifact("mutations.json", [{"ac": "AC1", "file": "calc.py"}])
        self.k("check", "mutate", refused="needs `file`")

    def slow_check(self):
        """Start a mutation check and return once the file is broken."""
        before = (self.wt / "calc.py").read_text()
        self.artifact("mutations.json", [{"ac": "AC1", "file": "calc.py", "old": "return", "new": "__import__('time').sleep(3)\n    return"}])
        p = subprocess.Popen([sys.executable, str(CLI), "check", "mutate", "--run", str(self.run_dir)], env=self.env, stdout=subprocess.DEVNULL)
        for _ in range(200):
            if (self.wt / "calc.py").read_text() != before:
                return p, before
            time.sleep(0.05)
        self.fail("the mutation was never applied")

    def test_one_check_at_a_time(self):
        self.to_verify()
        p, before = self.slow_check()
        self.k("check", "green", refused="still running")
        self.k("stage", "verify", "done", "--verdict", "changes", refused="still running")
        p.wait()
        self.assertEqual((self.wt / "calc.py").read_text(), before)

    def test_leftover_mutation_never_eats_later_work(self):
        self.to_verify()
        p, before = self.slow_check()
        p.kill()
        p.wait()
        self.k("stage", "verify", "done", "--verdict", "changes")  # restored here, before the builder starts
        self.assertEqual((self.wt / "calc.py").read_text(), before)
        self.k("repair", "--to", "build", "--reason", self.text("x"))
        self.assertTrue(self.build("def fee(x):\n    return x // 10  # new work\n")["ok"])
        self.assertIn("new work", (self.wt / "calc.py").read_text())

    def test_edited_file_is_not_restored(self):
        self.to_verify()
        p, _ = self.slow_check()
        p.kill()
        p.wait()
        (self.wt / "calc.py").write_text("mine")
        self.k("stage", "verify", "done", "--verdict", "changes", refused="read-only")
        self.assertEqual((self.wt / "calc.py").read_text(), "mine")

    def test_killed_check_restores_the_file(self):
        self.to_verify()
        for sig in (signal.SIGTERM, signal.SIGHUP):
            p, before = self.slow_check()
            p.send_signal(sig)
            p.wait()
            self.assertEqual((self.wt / "calc.py").read_text(), before)


class Review(Base):
    def test_reviewers_cannot_touch_the_code(self):
        self.to_verify()
        (self.wt / "calc.py").write_text("def fee(x):\n    return 10\n")
        self.k("stage", "verify", "done", "--verdict", "approved", refused="read-only")

    def test_changes_go_back_until_the_limit(self):
        self.to_verify()
        self.k("stage", "verify", "done", "--verdict", "changes")
        self.k("stage", "security", "start", refused="needs verify")
        self.assertEqual(self.k("repair", "--to", "build", "--reason", self.text("bug"))["round"], 1)
        self.assertEqual(self.k("show")["stages"]["verify"]["status"], "pending")
        self.k("repair", "--to", "build", "--reason", self.text("again"), refused="ask the user")
        self.k("repair", "--to", "spec", "--reason", self.text("again"), "--user-decision", self.text("one more"))

    def test_pr_comments_reopen_a_delivered_run(self):
        self.to_approve()
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("x"), refused="not delivered yet")
        self.commit()
        self.k("stage", "approve", "done", "--classification", "safe")
        self.k("repair", "--to", "build", "--reason", self.text("x"), refused="already delivered")
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("x"), refused="no comment has something")
        self.k("comments", refused="no delivered PR")
        state = self.k("show")
        self.artifact("state.json", {**state, "pr": "https://github.com/acme/shop/pull/7"})

        # The PR, as a fake gh tells it.
        head = self.git("rev-parse", "HEAD", cwd=self.wt)
        note = lambda n, login="boss", team="OWNER", kind="User", body="wrong": {
            "id": n, "url": f"https://github.com/{n}", "body": body, "createdAt": "2026-01-01T00:00:00Z", "diffHunk": "@@", "authorAssociation": team, "author": {"login": login, "__typename": kind}}
        threads = {"T1": [note("a"), note("b", "stranger", "NONE")], "T2": [note("c", "copilot-pull-request-reviewer", "NONE", "Bot")],
                   "T3": [note("d", "copilot-fan", "NONE")], "T4": [note("e")]}

        def pr(state="OPEN", head=head):
            nodes = [{"id": i, "isResolved": i == "T4", "isOutdated": False, "path": "calc.py", "line": 2, "startLine": None, "diffSide": "RIGHT", "comments": {"nodes": c}} for i, c in threads.items()]
            (self.tmp / "pr.json").write_text(json.dumps({"data": {"repository": {"pullRequest": {
                "title": "T", "state": state, "isDraft": False, "mergeable": "MERGEABLE", "reviewDecision": None, "headRefOid": head, "additions": 1, "deletions": 0, "commits": {"nodes": []},
                "reviews": {"nodes": []}, "comments": {"nodes": [note("G", body="and the docs?")]}, "reviewThreads": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}}}}))

        (self.tmp / "tools/gh").write_text(f"""#!/bin/sh
case "$*" in */files*) echo "[[]]";; *resolveReviewThread*) echo "$6" >> {self.tmp}/closed; echo '{{"data":{{"resolveReviewThread":{{}}}}}}';; *) cat {self.tmp}/pr.json;; esac
""")
        (self.tmp / "tools/gh").chmod(0o755)
        pr(state="MERGED")
        self.assertEqual(self.k("comments"), {"state": "MERGED", "pending": []})
        pr(head="0" * 40)
        self.k("comments", refused="bring it up to date")
        pr()
        out = self.k("comments")
        self.assertEqual([(c["id"], c["author"]) for c in out["pending"]], [("T1", "boss"), ("T2", "copilot-pull-request-reviewer"), ("G", "boss")])
        self.assertEqual([c["author"] for c in out["outsiders"]], ["copilot-fan"])
        self.assertEqual(out["reply_language"], "es")  # the PR's, while nothing else is asked
        given = (self.run_dir / "comments.json").read_text()  # what the judge reads: no names
        self.assertEqual([n for n in ("boss", "stranger", "copilot", "OWNER", "github.com") if n in given], [])
        self.assertEqual([(m["speaker"], m["outsider"]) for m in json.loads(given)[0]["messages"]], [(1, False), (2, True)])

        good = [{"id": "T1", "verdict": "applies", "reason": "r", "evidence": ["calc.py:2"], "fix": "f", "to": "build"},
                {"id": "T2", "verdict": "rejected", "reason": "r", "evidence": [head[:9]], "reply": "no"}, {"id": "G", "verdict": "nothing", "reason": "r"}]
        self.k("decide", "--user-decision", self.text("ok"), refused="no verdicts")
        for change, why in (({"verdict": "yes"}, "must be one of"), ({"evidence": ["calc.py:99"]}, "not a line"), ({"evidence": []}, "needs evidence"),
                            ({"evidence": ["../../etc/passwd:1"]}, "outside the worktree"), ({"id": "T9"}, "exactly one verdict"), ({"to": "main"}, "spec or build"), ({"conflicts_with": ["T9"]}, "conflicts_with")):
            self.artifact("verdicts.json", [{**good[0], **change}, *good[1:]])
            self.k("verdicts", refused=why)
        self.artifact("verdicts.json", [{**good[0], "conflicts_with": ["T2"]}, {**good[0], "id": "T2"}, good[2]])
        self.k("verdicts", refused="only one can be fixed")
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("x"), refused="without a verdict")
        self.artifact("verdicts.json", good)
        (self.wt / "calc.py").write_text((self.wt / "calc.py").read_text() + "# judge\n")
        self.k("verdicts", refused="read-only")
        self.git("checkout", "-q", "calc.py", cwd=self.wt)
        self.assertEqual([v["author"] for v in self.k("verdicts")["verdicts"]], ["boss", "copilot-pull-request-reviewer", "boss"])
        self.k("decide", "--user-decision", self.text("x"), "--fix", "T3", refused="T3")
        self.assertEqual(self.k("decide", "--user-decision", self.text("only the first"), "--fix", "T1")["answer_only"], ["T2", "G"])
        # Decided comments and our own replies do not come back; a new message does, with what was said before.
        threads["T1"].append(note("r", body="Fixed.\n\n<!-- konstruct -->"))
        threads["T2"].append(note("f", body="I still see it"))
        pr()
        again = self.k("comments")
        self.assertEqual(([c["id"] for c in again["pending"]], again["answered"]), (["T2"], 2))
        self.assertEqual(json.loads((self.run_dir / "comments.json").read_text())[0]["previous"], {"verdict": "rejected", "reason": "r", "decision": "only the first"})
        self.assertEqual(again["declined"], [])  # T1 was approved, G had nothing to fix
        self.artifact("verdicts.json", [{**good[0], "id": "T2"}])
        self.k("verdicts")
        self.k("decide", "--user-decision", self.text("not now"))
        self.assertEqual([c["id"] for c in self.k("comments")["declined"]], ["T2"])
        self.k("decide", "--user-decision", self.text("ok"), refused="no verdicts")
        self.k("decide", "--user-decision", self.text("now yes"), "--fix", "T2")
        # Threads are closed only with permission, answered, and with nothing new in them.
        close = lambda *ids: ("decide", "--user-decision", self.text("close"), "--fix", "--resolve", *ids)
        self.k(*close("T1"), refused="not allowed")
        self.k("resolve", refused="not allowed")
        state = self.k("show")
        state["config"]["allow"].update(thread_replies=True, thread_resolve=True)
        self.artifact("state.json", state)
        self.k(*close("G"), refused="not a judged thread")
        self.k("decide", "--user-decision", self.text("x"), "--reply-language", "$(x)", "--resolve", "T1", refused="language tag")
        before = self.k("show")["comments"]["T1"]["approved"]
        self.k(*close("T1", "T2"), "--reply-language", "pt-BR")
        self.assertEqual((self.k("show")["comments"]["T1"]["approved"], self.k("show")["reply_language"]), (before, "pt-BR"))
        out = self.k("resolve")
        self.assertEqual((out["resolved"], out["skipped"]), (["T1"], {"T2": "it has no answer yet"}))
        threads["T2"] += [note("late", body="wait"), note("r2", body="Done.\n<!-- konstruct -->")]
        pr()
        self.assertEqual(self.k("resolve")["skipped"], {"T2": "somebody wrote in it after it was judged"})
        self.assertEqual((self.tmp / "closed").read_text().split(), ["id=T1"])  # once, and nothing else
        self.k(*close("T1"))  # somebody opened it again, without a word
        self.assertEqual((self.k("resolve")["resolved"], (self.tmp / "closed").read_text().split()), (["T1"], ["id=T1"] * 2))
        del threads["T2"][-2:]
        threads["T2"].append(note("h", body="and a test"))
        pr()
        self.k("comments")
        self.artifact("verdicts.json", [{**good[0], "id": "T2", "to": "spec"}])
        self.k("verdicts")
        self.k("decide", "--user-decision", self.text("yes"), "--fix", "T2")
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("x"), refused="--to spec")
        self.k("repair", "--to", "spec", "--pr-comments", "--reason", self.text("rename it"))
        s = self.k("show")
        self.assertEqual((s["comments"]["T1"]["round"], s["comments"]["T2"]["round"]), (1, 1))
        self.assertEqual((s["status"], s["classification"], s["stages"]["build"]["status"]), ("running", None, "pending"))
        self.k("repair", "--to", "build", "--reason", self.text("own round"))  # the limit of 1 counts from here
        self.k("repair", "--to", "build", "--reason", self.text("another"), refused="ask the user")

    def judged(self, *verdicts):
        """A run delivered without a PR, whose comments came in a file, one line each."""
        self.config["limits"]["repair_rounds"] = 2
        self.save_config()
        (self.repo / ".konstruct/conventions.md").write_text("# Conventions\n\n## Money\n\n- Use cents.\n\n## Git\n")
        self.to_approve()
        self.commit()
        self.k("stage", "approve", "done", "--classification", "safe")
        lines = [f"comment number {n}" for n in range(len(verdicts))]
        (self.tmp / "notes.md").write_text("Review by Ana\n\n" + "\n".join(f"- {x}" for x in lines))
        self.artifact("pieces.json", [{"text": x} for x in lines])
        ids = [c["id"] for c in self.k("comments", "--file", self.tmp / "notes.md", "--pieces", self.run_dir / "pieces.json")["pending"]]
        about = {"reason": "r", "evidence": ["calc.py:2"], "fix": "f", "to": "build", "reply": "no"}
        self.artifact("verdicts.json", [{"id": i, "verdict": v, **about} for i, v in zip(ids, verdicts)])
        self.k("verdicts")
        return ids

    def test_comments_from_a_file(self):
        self.to_approve()
        self.commit()
        self.k("stage", "approve", "done", "--classification", "safe")
        notes = self.tmp / "notes.md"
        notes.write_text("# From the call\n\n1. calc.py:2 the fee\n   is wrong\n2. the fee\n\nThanks!")
        take = lambda *pieces: (self.artifact("pieces.json", list(pieces)), ("comments", "--file", notes, "--pieces", self.run_dir / "pieces.json"))[1]
        self.k("comments", "--file", notes, refused="go together")
        for piece, why in (({"text": "the fee is right"}, "not the literal text"), ({"text": " "}, "list of objects"), ({"text": "the fee", "line": "2"}, "a number")):
            self.k(*take(piece), refused=why)
        self.k(*take({"text": "Thanks!"}, {"text": "Thanks!"}), refused="used twice")
        # The short one is also inside the long one, and comes first.
        out = self.k(*take({"text": "the fee"}, {"text": "the fee\nis wrong", "path": "calc.py", "line": 2}))
        self.assertEqual([(c["path"], c["line"], c["text"], c["kind"], c["author"]) for c in out["pending"]],
                         [("calc.py", 2, "the fee\nis wrong", "file", "notes.md"), (None, None, "the fee", "file", "notes.md")])
        self.assertEqual(out["not_taken"], ["# From the call 1. calc.py:2", "Thanks!"])
        self.assertNotIn("notes.md", (self.run_dir / "comments.json").read_text())
        ids = [c["id"] for c in out["pending"]]
        self.artifact("verdicts.json", [{"id": i, "verdict": "nothing", "reason": "r"} for i in ids])
        self.k("verdicts")
        self.assertFalse(self.k("decide", "--user-decision", self.text("ok"))["push"])  # nothing was fixed: only answers
        self.assertEqual(self.k(*take({"text": "the fee"}))["pending"], [])  # the same file again brings nothing new

    def test_one_permission_before_the_push(self):
        one, two, scope, no = self.judged("applies", "other_fix", "scope", "rejected")
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("fix"))
        s = self.k("show")["comments"]
        self.assertEqual([s[i].get("round") for i in (one, two, scope, no)], [1, 1, None, None])  # nobody codes a scope alone
        yes = ("decide", "--user-decision", self.text("yes"), "--fix", one, two)
        self.k(*yes, refused="must be done first")
        self.rebuild("def fee(x):\n    return x * 10 // 100  # both\n")
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.k(*yes, refused="retro of this round is missing")

        conventions = self.repo / ".konstruct/conventions.md"
        rule = {"file": "conventions.md", "text": "- Round down.", "under": "## Money"}
        good = {"comments": [one, two], "stage": "review", "cause": "c", "rule": rule}
        for change, why in (({"comments": [one]}, "exactly one lesson"), ({"stage": "approve"}, "must be one of"), ({"cause": ""}, "needs `cause`"), ({"check": "lint"}, "not both"),
                            ({"rule": {**rule, "file": "../../CLAUDE.md"}}, "rule.file"), ({"rule": {**rule, "text": "a\nb"}}, "one line"), ({"rule": {**rule, "under": "## Nope"}}, "exactly one line"),
                            ({"rule": {**rule, "under": "- Use cents."}}, "a heading"), ({"rule": {**rule, "replaces": "- Use cents."}}, "needs `under`")):
            self.artifact("retro.json", [{**good, **change}])
            self.k("lessons", refused=why)
        self.artifact("retro.json", [{**good, "comments": [one]}, {**good, "comments": [two], "rule": {**rule, "text": "- Use whole cents.", "under": None, "replaces": "- Use cents."}}])
        before = conventions.read_text()
        self.k("lessons")
        self.assertEqual(conventions.read_text(), before)  # proposed, not written

        # They reject one and ask for another: the code goes back, and that needs their yes again.
        self.k("decide", "--user-decision", self.text("x"), "--fix", one, "--learn", "1", refused="the code changes first")
        out = self.k("decide", "--user-decision", self.text("not the second; do the third"), "--fix", one, scope)
        self.assertEqual((out["push"], out["add"], out["undo"]), (False, [scope], [two]))
        self.k("stage", "approve", "start", refused="has not seen this code")
        self.k("repair", "--to", "build", "--reason", self.text("undo one, add one"), "--user-decision", self.text("not the second; do the third"))
        self.rebuild("def fee(x):\n    return x * 10 // 100  # first and third\n")
        self.artifact("retro.json", [{**good, "comments": [one]}, {**good, "comments": [scope], "rule": {**rule, "text": "- Use whole cents.", "under": None, "replaces": "- Use cents."}}])
        self.k("lessons")
        yes = ("decide", "--user-decision", self.text("yes"), "--fix", one, scope, "--learn")
        self.k(*yes, "3", refused="propose nothing")
        (self.wt / "calc.py").write_text("late\n")
        self.k(*yes, "1", refused="not the code they approved")
        (self.wt / "calc.py").write_text("def fee(x):\n    return x * 10 // 100  # first and third\n")
        out = self.k(*yes, "1", "2")
        self.assertEqual((out["push"], len(out["learned"]), out["answer_only"]), (True, 2, []))
        self.assertEqual(conventions.read_text(), "# Conventions\n\n## Money\n\n- Use whole cents.\n- Round down.\n\n## Git\n")
        s = self.k("start", "--ticket", "SHOP-1", "--fix")["state"]  # resumed here: the yes still holds
        self.assertEqual((s["ask"], s["permit"]), (True, s["tree"]))
        (self.wt / "calc.py").write_text("late\n")
        self.k("stage", "approve", "start", refused="not the code they approved")
        (self.wt / "calc.py").write_text("def fee(x):\n    return x * 10 // 100  # first and third\n")
        self.k("stage", "approve", "start")
        self.artifact("pr.md")
        self.commit()
        self.k("stage", "approve", "done", "--classification", "safe")
        s = self.k("show")
        self.assertEqual({i: c["approved"] for i, c in s["comments"].items()}, {one: True, two: False, scope: True, no: False})
        self.assertEqual([x["approved"] for x in s["lessons"]], [True, True])
        self.k("lessons", refused="no comment was fixed")

    def test_every_fix_can_be_undone(self):
        [one] = self.judged("applies")
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("fix"))
        self.rebuild("def fee(x):\n    return x * 10 // 100  # fixed\n")
        self.assertEqual(self.k("decide", "--user-decision", self.text("no"))["undo"], [one])
        self.k("repair", "--to", "build", "--reason", self.text("undo"), "--user-decision", self.text("no"))
        self.rebuild("def fee(x):\n    return x * 10 // 100\n")
        self.assertTrue(self.k("decide", "--user-decision", self.text("now yes"))["push"])
        self.k("stage", "approve", "start")

    def test_only_a_scope_goes_back_to_the_line(self):
        [one] = self.judged("scope")
        out = self.k("decide", "--user-decision", self.text("do it"), "--fix", one)
        self.assertEqual((out["push"], out["add"]), (False, [one]))
        again = ("repair", "--to", "build", "--reason", self.text("x"), "--user-decision", self.text("do it"))
        self.k(*again, refused="--pr-comments reopens it")  # nothing was fixed yet: it is still delivered
        self.k(*again, "--pr-comments")
        self.assertEqual(self.k("show")["comments"][one]["round"], 1)

    def test_reopening_a_review_needs_the_user(self):
        self.to_verify()
        self.k("stage", "verify", "done", "--verdict", "changes")
        self.k("stage", "verify", "start", refused="--user-decision")
        self.k("stage", "verify", "start", "--user-decision", self.text("it is fine"))

    def test_sensitive_size_and_manual_force_a_human(self):
        self.config["human_review"].update(paths=["**/calc.py"], max_lines=1)
        self.save_config()
        self.to_approve()
        self.commit()
        out = self.k("stage", "approve", "done", "--classification", "safe", refused="sensitive path: calc.py")
        self.assertIn("over the limit", out["refused"])
        human = ("stage", "approve", "done", "--classification", "human", "--reason", self.text("mine\nyours"))
        self.k(*human, refused="missing")
        good = {"kind": "decide", "title": "t", "why": "w", "where": ["calc.py:1-2"], "options": [{"label": "a", "fix": True, "recommended": True}, {"label": "b", "fix": False}]}
        for change, why in (({"kind": "think"}, "decide, try or read"), ({"why": ""}, "needs `why`"), ({"where": ["calc.py:99"]}, "not a line"), ({"where": ["calc.py"]}, "not a line"),
                            ({"options": good["options"][:1]}, "two options"), ({"options": [good["options"][1]] * 2}, "recommended"), ({"kind": "try"}, "needs `steps`")):
            self.artifact("guide.json", [{**good, **change}])
            self.k(*human, refused=why)
        self.artifact("guide.json", [good, {"kind": "read", "title": "r", "why": "w", "where": ["calc.py:1", ".gitignore:2"]}])
        self.k(*human)
        self.assertEqual(self.k("show")["guide"], [{"kind": "decide", "title": "t"}, {"kind": "read", "title": "r"}])
        self.assertEqual(self.k("show")["reasons"][-2:], ["mine", "yours"])
        self.k("guide")  # prepared later: it says better what the approver had listed
        self.assertEqual(len(self.k("show")["reasons"]), 2)
        # The code of its steps goes with it, whole and with the change marked: the board cannot read the repo.
        code = json.loads((self.run_dir / "guide-code.json").read_text())
        self.assertEqual(list(code), [".gitignore", "calc.py"])
        self.assertIn("-    return 0\n+", code["calc.py"])
        self.assertTrue(code[".gitignore"].startswith("@@ -1 +1 @@\n __pycache__/\n .env\n"))
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("x"), refused="no comment has something")
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("x"), "--user-decision", self.text("change the label"))

    def test_default_sensitive_paths(self):
        self.to_verify()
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


class Adopt(Base):
    """A pull request that no run here delivered: made by hand on a branch of a GitHub repository."""
    URL = "https://github.com/acme/shop/pull/7"

    def setUp(self):
        super().setUp()
        self.git("init", "-q", "--bare", "-b", "main", str(self.tmp / "hub.git"))
        self.git("remote", "add", "origin", "https://github.com/acme/shop.git")
        self.git("config", f"url.{self.tmp}/hub.git.insteadOf", "https://github.com/acme/shop.git")
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-qc", "feat/SHOP-1-fee")  # the author still has it checked out
        (self.repo / "calc.py").write_text("def fee(x):\n    return x // 10\n")
        self.git("commit", "-qam", "by hand")
        self.git("push", "-q", "origin", "feat/SHOP-1-fee")
        self.config["repo"]["remote"] = "origin"
        self.config["allow"].update(push=True, pr=True)
        self.save_config()
        (self.tmp / "tools/gh").write_text(f"""#!/bin/sh
[ -f {self.tmp}/down ] && echo 'error connecting to api.github.com' >&2 && exit 1
case "$*" in *pulls*state=open*) cat {self.tmp}/open.json;; */files*) echo "[[]]";; *"repos/acme/shop") echo '{{"full_name": "kodim/shop"}}';; *viewerPermission*) cat {self.tmp}/origin.json;; *) cat {self.tmp}/pr.json;; esac
""")
        (self.tmp / "tools/gh").chmod(0o755)
        self.open()
        self.origin()

    def open(self, title="Fee", ref="feat/SHOP-1-fee", body=None):
        (self.tmp / "open.json").write_text(json.dumps([[], [{"html_url": self.URL, "title": title, "body": body, "head": {"ref": ref}}]]))

    def origin(self, state="OPEN", fork=False, permission="WRITE"):
        pr = {"title": "Fee by hand", "state": state, "isCrossRepository": fork, "headRefName": "feat/SHOP-1-fee", "baseRefName": "main"}
        (self.tmp / "origin.json").write_text(json.dumps({"data": {"repository": {"viewerPermission": permission, "pullRequest": pr}}}))

    def comments(self, *ids):
        nodes = [{"id": i, "isResolved": False, "isOutdated": False, "path": "calc.py", "line": 2, "startLine": None, "diffSide": "RIGHT", "comments": {"nodes": [
            {"id": f"c-{i}", "url": self.URL, "body": "wrong", "createdAt": "2026-01-01T00:00:00Z", "diffHunk": "@@", "authorAssociation": "OWNER", "author": {"login": "boss", "__typename": "User"}}]}} for i in ids]
        (self.tmp / "pr.json").write_text(json.dumps({"data": {"repository": {"pullRequest": {
            "title": "T", "state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE", "reviewDecision": None, "headRefOid": self.git("ls-remote", "origin", "refs/heads/feat/SHOP-1-fee").split()[0],
            "additions": 1, "deletions": 0, "commits": {"nodes": []}, "reviews": {"nodes": []}, "comments": {"nodes": []}, "reviewThreads": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}}}}))

    def test_a_ticket_with_an_open_pr_stops_before_anything_exists(self):
        ticket = ("start", "--ticket", "SHOP-1", "--url", "https://tracker.example/SHOP-1")
        for seen in ({}, {"ref": "x", "title": "[shop-1] Fee"}, {"ref": "x", "body": "Closes SHOP-1"}, {"ref": "x", "body": "See https://tracker.example/SHOP-1."}):
            self.open(**seen)
            self.assertIn(self.URL, self.k(*ticket, refused="already has an open pull request")["refused"])
        self.assertEqual((self.k("list"), len(self.git("worktree", "list").splitlines())), ([], 1))
        for other in ({"ref": "feat/SHOP-12"}, {"ref": "x", "title": "XSHOP-1"}, {"ref": "x", "body": "Unlike SHOP-1, this one"}):
            self.open(**other)
            out = self.k(*ticket)
            self.run_dir = Path(out["run"])
            self.assertEqual((out["mode"], out["prs_not_checked"]), ("new", None))
            self.k("clean")
            shutil.rmtree(self.run_dir)
        self.open()
        (self.tmp / "down").touch()
        out = self.k(*ticket)  # without GitHub it cannot know, and says so
        self.assertIn("network", out["prs_not_checked"])
        (self.tmp / "down").unlink()
        self.assertEqual(self.k(*ticket)["mode"], "resume")  # its own run is never stopped
        self.run_dir = Path(out["run"])
        self.k("clean")
        self.k(*ticket, "--restart", refused="already has an open pull request")
        self.assertTrue((self.run_dir / "state.json").exists())
        self.assertEqual(self.k(*ticket, "--restart", "--another-pr")["mode"], "new")

    def test_what_cannot_be_adopted(self):
        self.k("start", refused="--ticket or --pr")
        self.k("start", "--ticket", self.URL, refused="use --pr")
        self.k("start", "--ticket", self.URL, refused=f"/konstruct:fix {self.URL}")
        self.k("start", "--ticket", "x", "--url", f"{self.URL}/files", refused="use --pr")
        self.k("start", "--pr", "https://example.com/1", refused="is not a pull request")
        self.k("start", "--pr", "https://github.com/acme/web/pull/7", refused="not of this repo")
        for case, why in (({"state": "MERGED"}, "is merged"), ({"fork": True}, "from a fork"), ({"permission": "READ"}, "cannot push")):
            self.origin(**case)
            self.k("start", "--pr", self.URL, refused=why)
        self.origin()
        self.config["allow"].update(push=False, pr=False)
        self.save_config()
        self.k("start", "--pr", self.URL, refused="needs `push`")
        self.assertEqual(self.k("list"), [])
        self.config["allow"].update(push=True)
        self.save_config()
        self.k("start", "--pr", self.URL.replace("acme", "kodim"))  # the repo moved and the remote keeps its old name

    def test_comments_of_somebody_elses_pr(self):
        out = self.k("start", "--pr", f"{self.URL}/files")
        self.run_dir, self.wt, s = Path(out["run"]), Path(out["state"]["worktree"]), out["state"]
        head = self.git("rev-parse", "HEAD")
        self.assertEqual((s["ticket"], s["title"], s["branch"], s["pr"], s["base_sha"]), ("PR-7", "Fee by hand", "feat/SHOP-1-fee", self.URL, head))
        self.assertIn("x // 10", (self.wt / "calc.py").read_text())
        self.assertEqual(self.k("start", "--ticket", "PR-7", "--fix")["mode"], "resume")  # adopted, not yet read
        self.k("start", "--ticket", "PR-7", refused="being corrected: `/konstruct:fix PR-7`")
        self.comments("T1", "T2")
        self.k("comments", refused="finish intake first")
        self.k("stage", "intake", "start")
        self.assertEqual(self.k("show")["status"], "running")
        self.artifact("brief.md", "# Fee\n\n- [ ] AC1: from the ticket")
        self.k("stage", "intake", "done", refused="has no AC yet")
        self.artifact("brief.md", "# Fee\n\nWhat it does.")
        self.k("stage", "intake", "done")
        self.assertEqual((self.k("show")["status"], self.k("start", "--ticket", "SHOP-1", "--pr", self.URL)["mode"]), ("done", "resume"))  # found by its PR

        self.assertEqual([c["id"] for c in self.k("comments")["pending"]], ["T1", "T2"])
        about = {"reason": "r", "evidence": ["calc.py:2"], "fix": "f", "to": "build", "reply": "no"}
        self.artifact("verdicts.json", [{"id": "T1", "verdict": "applies", **about}, {"id": "T2", "verdict": "rejected", **about}])
        self.k("verdicts")
        self.k("repair", "--pr-comments", "--to", "build", "--reason", self.text("x"), refused="--to spec")
        self.k("repair", "--pr-comments", "--to", "spec", "--reason", self.text("x"))
        self.artifact("brief.md", "# Fee\n\n- [ ] AC1: zero is free (T1)")
        self.k("stage", "spec", "start")
        (self.wt / "test_fee.py").write_text(TEST.format(expected=11).replace("fee(100)", "fee(105)"))
        self.artifact("spec.md")
        self.artifact("spec.json", {"criteria": [{"id": "AC1", "tests": ["test_fee.py"], "run": RUN, "red_match": "10 != 11"}]})
        self.assertTrue(self.k("check", "red")["ok"])
        self.k("stage", "spec", "done")
        self.assertTrue(self.build("def fee(x):\n    return (x + 9) // 10\n")["ok"])
        self.k("stage", "build", "done")
        self.k("stage", "verify", "start")
        self.artifact("verify.md")
        self.artifact("mutations.json", [{"ac": "AC1", "file": "calc.py", "old": "+ 9", "new": "+ 0"}])
        self.assertTrue(self.k("check", "mutate")["ok"])
        self.k("stage", "verify", "done", "--verdict", "approved")
        for name in ("security", "review"):
            self.k("stage", name, "start")
            self.artifact(f"{name}.md")
            self.k("stage", name, "done", "--verdict", "approved")
        self.artifact("retro.json", [{"comments": ["T1"], "stage": "outside", "cause": "c"}])
        self.k("lessons")
        self.assertTrue(self.k("decide", "--user-decision", self.text("yes"), "--fix", "T1")["push"])
        self.k("stage", "approve", "start")
        self.artifact("pr.md")
        self.commit()
        self.k("clean", refused="was not pushed")
        self.git("push", "-q", "origin", "HEAD:refs/heads/feat/SHOP-1-fee", cwd=self.wt)
        done = ("stage", "approve", "done", "--classification")
        self.k(*done, "human", "--pr", "https://github.com/acme/shop/pull/8", refused="never open another")
        self.k(*done, "safe", "--pr", self.URL, refused="did not write or review the rest")
        self.k(*done, "human", "--pr", self.URL)  # no guide: its review is of who opened it
        self.assertEqual(self.git("rev-parse", "HEAD"), head)  # the author's checkout was not touched

        # Later, the author pushes: the next round reviews only what comes after.
        self.git("pull", "-q", "--ff-only", "origin", "feat/SHOP-1-fee")
        self.git("commit", "-q", "--allow-empty", "-m", "more by hand")
        self.git("push", "-q", "origin", "feat/SHOP-1-fee")
        self.git("pull", "-q", "--ff-only", "origin", "feat/SHOP-1-fee", cwd=self.wt)
        self.comments("T1", "T3")
        self.assertEqual([c["id"] for c in self.k("comments")["pending"]], ["T3"])
        self.assertEqual(self.k("show")["base_sha"], self.git("rev-parse", "HEAD"))
        self.k("clean")
        out = self.k("start", "--pr", self.URL, "--restart", "--fix")
        self.assertEqual(out["state"]["ticket"], "PR-7")

        # What the user's own review asks for does not need a comment.
        self.run_dir = Path(out["run"])
        self.k("stage", "intake", "start")
        self.artifact("brief.md", "# Fee\n\nWhat it does.")
        self.k("stage", "intake", "done")
        self.k("repair", "--pr-comments", "--to", "spec", "--reason", self.text("x"), "--user-decision", self.text("round down"))
        self.assertEqual((self.k("show")["ask"], self.k("show")["stages"]["spec"]["status"]), (False, "pending"))


class Board(Base):
    def js(self, script, *args):
        """Runs a script next to the board's modules, with a fake page, and returns the JSON it prints. It finds the arguments in `args`."""
        script = f"{FAKE_PAGE}\nconst args = process.argv.slice(1).map(x => JSON.parse(x))\n{script}"
        r = subprocess.run(["node", "--input-type=module", "-e", script, "--", *map(json.dumps, args)], cwd=WEB / "js", capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stderr, "")
        return json.loads(r.stdout)

    def test_board_serves_runs_and_nothing_else(self):
        self.intake()
        port = "45917"
        self.addCleanup(subprocess.run, [sys.executable, str(BOARD), "stop", "--port", port], env=self.env, capture_output=True)
        subprocess.run([sys.executable, str(BOARD), "start", "--port", port], env=self.env, check=True, capture_output=True)

        def get(path, host="localhost", **headers):
            c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=5)
            c.request("GET", path, headers={"Host": f"{host}:{port}", **headers})
            r = c.getresponse()
            return r.status, r.read()

        # The page and every file it asks for; nothing else of the folder it lives in.
        page = get("/")[1].decode()
        for path in re.findall(r'(?:href|src)="(/[^"]+)"', page):
            self.assertEqual(get(path), (200, (WEB / path[1:]).read_bytes()))
        for path in ("/../board.py", "/js/../../board.py", "/board.py", "/js", "/js/nope.js"):
            self.assertEqual(get(path)[0], 404)
        board = json.loads(get("/api/runs")[1])
        run = board["runs"][0]
        self.assertEqual((run["client"], board["repos"][0]["project"]), (None, None))
        self.k("place", "--client", "Acme", refused="go together")
        self.k("place", "--client", "Acme", "--project", "Store")
        self.assertEqual(self.k("place")["known"], [{"client": "Acme", "project": "Store"}])
        board = json.loads(get("/api/runs")[1])  # past runs follow their repo
        self.assertEqual((board["runs"][0]["client"], board["runs"][0]["project"]), ("Acme", "Store"))
        self.assertEqual([(x["name"], x["client"]) for x in board["repos"]], [("shop", "Acme")])
        self.assertEqual((run["title"], run["files"]), ("Add `fee` $(boom)", ["brief.md"]))
        self.assertNotIn("config", run)
        # What it is for and what it delivered, in the words of its agents; nothing while they have not written it.
        self.assertEqual((run["goal"], run["summary"], run["criteria"]), (None, None, None))
        self.assertEqual((run["stages"]["intake"]["note"], run["events"][-1]["text"]), ("It works.", "It works."))  # what the stage said it got
        self.artifact("brief.md", "# Fee\n\n## Problem\n\nNone.\n\n## Goal\n\nCharge a fee,\nonce.\n\n## What to do\n\n- AC1")
        self.artifact("pr.md", "Orders pay a fee.\n\n## Changes\n")
        self.artifact("spec.json", {"criteria": [{"id": "AC1", "run": "x"}, {"id": "AC2", "manual": "by hand"}, {"id": "AC3", "manual": "too"}]})
        run = json.loads(get("/api/runs")[1])["runs"][0]
        self.assertEqual((run["goal"], run["summary"], run["criteria"]), ("Charge a fee,\nonce.", "Orders pay a fee.", {"tested": 1, "manual": 2}))
        # On another pull request, its first line is not what it delivered.
        for text, summary in (("Depends on https://github.com/acme/shop/pull/6\n\nOrders pay.\n\n## Changes", "Orders pay."), ("Depends on `feat/pay`\nOrders pay.", "Orders pay."),
                              ("Depends on `feat/pay`\n", None), ("Depends on the plan, orders pay.", "Depends on the plan, orders pay.")):
            self.artifact("pr.md", text)
            self.assertEqual(json.loads(get("/api/runs")[1])["runs"][0]["summary"], summary)
        self.artifact("spec.json", ["not what the script expects"])
        self.assertIsNone(json.loads(get("/api/runs")[1])["runs"][0]["criteria"])
        self.assertIn(b"AC1", get(f"/api/file?run={run['id']}&name=brief.md")[1])
        for name in ("state.json", "../../../../shop/.env", "/etc/passwd"):
            self.assertEqual(get(f"/api/file?run={run['id']}&name={name}")[0], 404)
        self.assertEqual(get("/api/file?run=../..&name=brief.md")[0], 404)
        (self.run_dir / "qa").mkdir()
        (self.run_dir / "qa/AC1.webm").write_bytes(b"0123456789")
        (self.run_dir / "qa/checks.js").write_text("secret")
        video = f"/api/media?run={run['id']}&name=AC1.webm"
        self.assertEqual(get(video), (200, b"0123456789"))
        for asked, want in (("bytes=2-4", (206, b"234")), ("bytes=7-", (206, b"789")), ("bytes=-2", (206, b"89")), ("bytes=50-", (416, b""))):
            self.assertEqual(get(video, Range=asked), want)
        for name in ("checks.js", "../state.json", "../brief.md"):
            self.assertEqual(get(f"/api/media?run={run['id']}&name={name}")[0], 404)
        self.assertEqual(get("/api/runs", host="evil.example")[0], 403)

    def test_pull_request(self):
        self.start()
        state = json.loads((self.run_dir / "state.json").read_text())
        url = "https://github.com/acme/shop/pull/7"
        (self.run_dir / "state.json").write_text(json.dumps({**state, "pr": url}))
        answers, calls = self.tmp / "gh", self.tmp / "gh-calls"
        answers.mkdir()
        (self.tmp / "tools/gh").write_text(f"""#!/bin/sh
echo "$@" | tr '\\n' ' ' >> {calls}; echo >> {calls}
if [ -f {answers}/error ]; then cat {answers}/error >&2; exit 1; fi
case "$*" in *pulls/7/files*) cat {answers}/files;; *p0:repository*) cat {answers}/counts;; *mutation*) echo '{{"data":{{"markPullRequestReadyForReview":{{}}}}}}';; *"{{id isDraft}}"*) cat {answers}/draft;; *after=*) cat {answers}/page2;; *) cat {answers}/page1;; esac
""")
        (self.tmp / "tools/gh").chmod(0o755)

        def comment(n, login, kind="User", body="<b>hi</b>"):
            return {"id": f"c{n}", "url": f"{url}#c{n}", "body": body, "createdAt": f"2026-01-0{n}T00:00:00Z", "diffHunk": "@@ -1 +1 @@", "author": {"login": login, "__typename": kind}}

        def page(threads, after=None, **over):
            pr = {"title": "T", "state": "OPEN", "isDraft": False, "mergeable": "CONFLICTING", "reviewDecision": None, "headRefOid": "abc", "additions": 1, "deletions": 0,
                  "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "FAILURE", "contexts": {"totalCount": 2, "nodes": [{"name": "lint", "conclusion": "FAILURE"}, {"context": "ci", "state": "SUCCESS"}]}}}}]},
                  "reviews": {"nodes": [{**comment(n, "copilot-pull-request-reviewer", "Bot", f"summary {n}"), "state": "COMMENTED"} for n in (1, 2)] + [{**comment(3, "ana", body=""), "state": "APPROVED"}, {**comment(4, "luis", body=""), "state": "COMMENTED"}]},
                  "comments": {"nodes": [{**comment(5, "x"), "author": None}]},
                  "reviewThreads": {"pageInfo": {"hasNextPage": bool(after), "endCursor": after}, "nodes": [
                      {"id": f"t{n}", "isResolved": n == 2, "isOutdated": False, "path": "calc.py", "line": 1, "startLine": None, "diffSide": "RIGHT", "comments": {"nodes": [comment(n, "copilot-pull-request-reviewer", "Bot")]}} for n in threads]}}
            return json.dumps({"data": {"repository": {"pullRequest": {**pr, **over}}}})

        (answers / "page1").write_text(page([1, 2], after="next"))
        (answers / "page2").write_text(page([3]))
        (answers / "files").write_text(json.dumps([[{"filename": "calc.py", "status": "modified", "additions": 1, "deletions": 0, "patch": "@@ -1 +1 @@\n+x"}], [{"filename": "logo.png", "status": "added", "additions": 0, "deletions": 0}]]))
        (answers / "counts").write_text(json.dumps({"data": {"p0": {"viewerDefaultMergeMethod": "MERGE", "pullRequest": {"id": "PR_7", "state": "OPEN", "isDraft": True, "baseRefName": "main", "mergeStateStatus": "BLOCKED", "reviewDecision": None,
            "commits": {"nodes": [{"commit": {"oid": "abc", "tree": {"oid": "def"}, "statusCheckRollup": None}}]}, "reviewThreads": {"nodes": [
            {"id": "t2", "isResolved": True, "comments": {"nodes": [{"id": "c2", "body": "x"}]}}, {"id": "t1", "isResolved": False, "comments": {"nodes": [
                {"id": "c0", "body": "x"}, {"id": "c1", "body": "written while it was being fixed"}, {"id": "r", "body": "Done.\n<!-- konstruct -->\n"}]}}]}}}}}))

        code = f"import sys, json; sys.path.insert(0, {str(ROOT / 'scripts')!r}); sys.dont_write_bytecode = True; import github; u = {url!r}; show = lambda x: print(json.dumps(x));"

        def ask(more):
            r = subprocess.run([sys.executable, "-c", code + more], env=self.env, capture_output=True, text=True)
            self.assertEqual(r.stderr, "")
            return [json.loads(line) for line in r.stdout.splitlines()]

        d = ask("show(github.pull(u))")[0]
        self.assertEqual([(t["id"], t["resolved"]) for t in d["threads"]], [("t1", False), ("t2", True), ("t3", False)])  # both pages
        self.assertEqual([(c["author"], c["kind"], c["body"]) for c in d["talk"]],
                         [("copilot-pull-request-reviewer", "copilot", "summary 2"), ("ana", "person", ""), ("ghost", "person", "<b>hi</b>")])
        self.assertEqual((d["checks"]["failed"], d["conflicts"], [f["patch"] for f in d["files"]], d["error"]), (["lint"], True, ["@@ -1 +1 @@\n+x", None], None))
        # Same commit: the diff is not asked again. GitHub down: the last copy, and why.
        calls.write_text("")
        _, again, down = ask(f"show(github.pull(u)); show(github.pull(u, 0)); open({str(answers / 'error')!r}, 'w').write('error connecting to api.github.com'); show(github.pull(u, 0))")
        self.assertEqual(calls.read_text().count("/files"), 1)
        self.assertEqual((again["error"], down["error"], down["threads"], down["at"]), (None, "network", again["threads"], again["at"]))
        for text, kind in (("To get started with GitHub CLI, please run:  gh auth login", "auth"), ("gh: Not Found (HTTP 404)", "access"), ("boom", "other")):
            (answers / "error").write_text(text)
            self.assertEqual(ask("show(github.pull(u))")[0], {"error": kind, "detail": text})
        (self.tmp / "tools/gh").rename(self.tmp / "gh-away")
        self.assertEqual(ask("import os; os.environ['PATH'] = '/nowhere'; github.PLACES = []; show(github.pull(u)); show(github.pull('https://evil.example/x'))"),
                         [{"error": "missing", "detail": ""}, {"error": "access", "detail": "not a pull request URL"}])
        (self.tmp / "gh-away").rename(self.tmp / "tools/gh")
        (answers / "error").unlink()
        calls.write_text("")
        self.assertEqual(ask("show(github.pending([u])); show(github.pending([u]))"), [{url: {"state": "OPEN", "draft": True, "open": 1, "last": {"t1": "c1"},
            "merge": {"id": "PR_7", "head": "abc", "tree": "def", "base": "main", "method": "MERGE", "checks": None, "stop": "draft"}}}] * 2)
        self.assertEqual(calls.read_text().count("graphql"), 1)
        # One closed can be opened again, so it is asked again. One merged is not.
        opened = (answers / "counts").read_text()
        for state, times in (("CLOSED", 2), ("MERGED", 1)):
            (answers / "counts").write_text(opened.replace('"OPEN"', f'"{state}"'))
            calls.write_text("")
            ask("github.pending([u], 0); github.pending([u], 0)")
            self.assertEqual(calls.read_text().count("graphql"), times, state)
        (answers / "counts").write_text(opened)
        # Through the board: only a run's own pull request can be read.
        port = "45919"
        self.addCleanup(subprocess.run, [sys.executable, str(BOARD), "stop", "--port", port], env=self.env, capture_output=True)
        subprocess.run([sys.executable, str(BOARD), "start", "--port", port], env=self.env, check=True, capture_output=True)

        def get(path, method="GET", **headers):
            c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=10)
            c.request(method, path, headers=headers)
            r = c.getresponse()
            return r.status, json.loads(r.read())

        run = get("/api/runs")[1]["runs"][0]["id"]
        self.assertEqual(get(f"/api/pr?run={run}")[1]["name"], "acme/shop#7")
        self.assertEqual(get("/api/pending")[1], {run: {"state": "OPEN", "draft": True, "open": 1, "last": {"t1": "c1"}, "merge": None}})
        self.assertEqual(get("/api/pr?run=" + url)[0], 404)
        # Approving takes it out of draft, once, and only when the board's own page asks.
        draft = lambda is_draft: (answers / "draft").write_text(json.dumps({"data": {"repository": {"pullRequest": {"id": "PR_7", "isDraft": is_draft}}}}))
        draft(True)
        calls.write_text("")
        ours, press = {"Origin": f"http://127.0.0.1:{port}"}, f"/api/ready?run={run}"
        for headers in ({}, {"Origin": "https://evil.example"}, {"Origin": "http://127.0.0.1:3000"}, {"Origin": f"http://evil.example:{port}", "Host": f"evil.example:{port}"}):
            self.assertEqual(get(press, "POST", **headers)[0], 403)
        self.assertEqual(get("/api/ready?run=" + url, "POST", **ours)[0], 404)
        self.assertEqual(get(press)[0], 404)  # a link cannot do it
        self.assertEqual(calls.read_text(), "")
        self.assertEqual(get(press, "POST", **ours), (200, {"error": None}))
        self.assertIn("id=PR_7", calls.read_text())
        self.assertEqual(get("/api/pending")[1], {run: {"state": "OPEN", "draft": False, "open": 1, "last": {"t1": "c1"}, "merge": None}})
        draft(False)
        self.assertEqual(get(press, "POST", **ours), (200, {"error": None}))
        self.assertEqual(calls.read_text().count("mutation"), 1)
        (answers / "error").write_text("gh auth login")
        self.assertEqual(get(press, "POST", **ours)[1]["error"], "auth")

    def test_review_answers_live_with_the_run(self):
        self.start()
        file = self.run_dir / "state.json"
        state = {**json.loads(file.read_text()), "guide_tree": "abc", "guide": [{"kind": "decide", "title": "A"}, {"kind": "try", "title": "B"}]}
        file.write_text(json.dumps(state))
        port = "45921"
        board = lambda action: subprocess.run([sys.executable, str(BOARD), action, "--port", port], env=self.env, check=True, capture_output=True)
        self.addCleanup(subprocess.run, [sys.executable, str(BOARD), "stop", "--port", port], env=self.env, capture_output=True)
        board("start")

        def ask(path, body=None, **headers):
            c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=5)
            c.request("GET" if body is None else "POST", path, body, {"Host": "localhost", **{k.replace("_", "-"): v for k, v in headers.items()}})
            r = c.getresponse()
            return r.status, json.loads(r.read())

        run = lambda: ask("/api/runs")[1]["runs"][0]
        name, public = run()["id"], {"Origin": "https://board.example", "Sec_Fetch_Site": "same-origin"}  # what a tunnel lets through
        put = lambda step, given, tree="abc", **headers: ask(f"/api/answer?run={name}&tree={tree}&step={step}", json.dumps(given), **(headers or public))[0]
        yes, works = {"label": "Sí", "fix": True, "note": "ñ"}, {"label": "Works"}
        self.assertEqual((run()["answers"], put(0, {"label": "No"}), put(1, works), put(0, yes)), ({}, 200, 200, 200))
        board("stop")
        board("start")
        self.assertEqual(run()["answers"], {"0": yes, "1": works})
        self.assertNotIn("answers.json", run()["files"])
        for headers in ({"Origin": "https://evil.example"}, {"Origin": "https://evil.example", "Sec_Fetch_Site": "cross-site"}, {"Origin": "http://localhost:3000", "Sec_Fetch_Site": "same-site"},
                        {**public, "Host": "evil.example"}):
            self.assertEqual(put(0, works, **headers), 403)
        for bad in (put(2, works), put(-1, works), put("x", works), put(0, works, tree="old"), put(0, [1]), put(0, {"label": 1}), put(0, {"other": "x"}), put(0, {"note": "x" * 70000})):
            self.assertEqual(bad, 400)
        self.assertEqual(ask("/api/answer?run=../..&tree=abc&step=0", "{}", **public)[0], 400)
        self.assertEqual(run()["answers"], {"0": yes, "1": works})
        file.write_text(json.dumps({**state, "guide_tree": "new"}))  # other code: the review starts again
        self.assertEqual(run()["answers"], {})

    def test_merge_from_the_board(self):
        """Only where the user turned it on, only what was reviewed, and never against what GitHub or the review say."""
        self.start()
        url, calls, says, refuses = "https://github.com/acme/shop/pull/7", self.tmp / "gh-calls", self.tmp / "gh-says", self.tmp / "gh-refuses"
        (self.tmp / "tools/gh").write_text(f"""#!/bin/sh
echo "$@" | tr '\\n' ' ' >> {calls}; echo >> {calls}
case "$*" in *mutation*) if [ -f {refuses} ]; then cat {refuses} >&2; exit 1; fi; echo '{{"data":{{"mergePullRequest":{{"pullRequest":{{"state":"MERGED"}}}}}}}}';; *) cat {says};; esac
""")
        (self.tmp / "tools/gh").chmod(0o755)
        file = self.run_dir / "state.json"
        id, state = f"{self.run_dir.parent.name}/{self.run_dir.name}", {**json.loads(file.read_text()), "pr": url, "status": "done", "classification": "safe", "tree": "t1"}
        other = self.run_dir.parent.parent / "api-1/SHOP-1"
        other.mkdir(parents=True)
        need = lambda **met: [{"repo": state["repo"], "name": "shop", "files": [], "met": met or None}]
        api = {**state, "repo": "/api", "repo_name": "api", "pr": "https://github.com/acme/api/pull/3", "updated": "2020-01-01T00:00:00+00:00"}
        code = f"import sys, json; sys.path.insert(0, {str(BOARD.parent)!r}); sys.dont_write_bytecode = True; import board; print(json.dumps(board.merge({id!r})))"

        def github_says(threads=(), checks="SUCCESS", merged="OPEN", into="main", **over):
            nodes = [{"id": i, "isResolved": False, "comments": {"nodes": [{"id": last, "body": "x"}]}} for i, last in threads]
            pr = {"id": "PR_7", "state": "OPEN", "isDraft": False, "baseRefName": "main", "mergeStateStatus": "CLEAN", "reviewDecision": None, "reviewThreads": {"nodes": nodes},
                  "commits": {"nodes": [{"commit": {"oid": "head7", "tree": {"oid": over.pop("tree", "t1")}, "statusCheckRollup": checks and {"state": checks}}}]}, **over}
            says.write_text(json.dumps({"data": {f"p{n}": {"viewerDefaultMergeMethod": "SQUASH", "pullRequest": x} for n, x in enumerate((pr, {**pr, "state": merged, "baseRefName": into}))}}))

        def merge(run={}, answers=None, first=None, **pr):
            github_says(**pr)
            calls.write_text("")
            file.write_text(json.dumps({**state, **run}))
            (self.run_dir / "answers.json").write_text(json.dumps({"t1": answers or {}}))
            (other / "state.json").write_text(json.dumps({**api, "needs": first})) if first else (other / "state.json").unlink(missing_ok=True)
            r = subprocess.run([sys.executable, "-c", code], env=self.env, capture_output=True, text=True)
            self.assertEqual(r.stderr, "")
            return json.loads(r.stdout), "mutation" in calls.read_text()

        self.assertEqual(merge(), (None, False))  # off until somebody turns it on, and it keeps the client and the project
        self.k("place", "--client", "Acme", "--project", "Store")
        self.assertEqual(self.k("place", "--merge", "on")["place"], {"client": "Acme", "project": "Store", "merge": True})
        done = ({"error": None, "stop": None}, True)
        self.assertEqual(merge(), done)
        for part in ("id=PR_7", "head=head7", "method=SQUASH", "expectedHeadOid:$head"):
            self.assertIn(part, calls.read_text())
        human, yes, judged = {"classification": "human", "guide": [{}, {}], "guide_tree": "t1"}, {"label": "Yes", "fix": False}, {"verdict": "rejected", "seen": ["c1"], "approved": False}
        for name, case in {
            "no CI": {"checks": None}, "reviewed": {"run": human, "answers": {"0": yes, "1": yes}}, "attended": {"run": {"comments": {"T": judged}}, "threads": [("T", "c1")]},
            "its first is merged": {"first": need(), "merged": "MERGED"}, "nothing was needed": {"first": need(waived="no")},
        }.items():
            with self.subTest(name):
                self.assertEqual(merge(**case), done)
        for name, stop, case in [
            ("running", "review", {"run": {"status": "running"}}), ("one step left", "review", {"run": human, "answers": {"0": yes}}), ("asked for a change", "review", {"run": human, "answers": {"0": yes, "1": {**yes, "fix": True}}}),
            ("a human review without steps", "review", {"run": {**human, "guide": []}}), ("answers about older code", "review", {"run": {**human, "guide_tree": "t0"}, "answers": {"0": yes, "1": yes}}),
            ("nobody judged it", "comments", {"threads": [("T", "c1")]}), ("a new message", "comments", {"run": {"comments": {"T": judged}}, "threads": [("T", "c2")]}), ("waits for a decision", "comments", {"run": {"comments": {"T": {**judged, "approved": None}}}}),
            ("somebody pushed", "changed", {"tree": "t2"}), ("no commits left", "changed", {"commits": {"nodes": []}}), ("closed", "closed", {"state": "CLOSED"}), ("draft", "draft", {"isDraft": True}), ("conflicts", "conflicts", {"mergeStateStatus": "DIRTY"}), ("red", "ci_failed", {"checks": "FAILURE"}),
            ("CI goes on", "ci_running", {"checks": "PENDING"}), ("asked in GitHub", "changes_requested", {"reviewDecision": "CHANGES_REQUESTED"}), ("rules", "rules", {"mergeStateStatus": "BLOCKED"}), ("behind", "behind", {"mergeStateStatus": "BEHIND"}),
            ("GitHub does not know yet", "unknown", {"mergeStateStatus": "UNKNOWN"}),
        ]:
            with self.subTest(name):
                self.assertEqual(merge(**case), ({"error": None, "stop": stop}, False))
        # On another pull request: only once that one is merged, and into the same branch.
        stacked = {"stacked": True, "base": "feat/pay", "depends_on": "https://github.com/acme/shop/pull/6"}
        waits = ({"error": None, "stop": "stacked", "base": "feat/pay"}, False)
        for name, case in {
            "into its branch": {"baseRefName": "feat/pay"}, "still open": {}, "closed without merging": {"merged": "CLOSED"}, "merged, but this one still goes to its branch": {"merged": "MERGED", "baseRefName": "feat/pay"},
            "merged somewhere else": {"merged": "MERGED", "into": "develop"}, "nobody knows which one": {"run": {**stacked, "depends_on": None}, "merged": "MERGED"},
        }.items():
            with self.subTest(name):
                self.assertEqual(merge(**{"run": stacked, **case}), waits)
        self.assertEqual(merge(run=stacked, merged="MERGED"), done)
        self.assertEqual(merge(first=need()), ({"error": None, "stop": "order", "repo": "api"}, False))
        self.assertEqual(merge(run={"needs": [{"repo": "/web", "name": "web", "files": [], "met": None}]}), ({"error": None, "stop": "missing", "repo": "web"}, False))
        refuses.write_text("gh: Head branch was modified. Review and try the merge again.")
        self.assertEqual(merge()[0]["error"], "other")
        refuses.unlink()
        # Through the board: only its own page may ask, and the lists say the same.
        port = "45921"
        self.addCleanup(subprocess.run, [sys.executable, str(BOARD), "stop", "--port", port], env=self.env, capture_output=True)
        subprocess.run([sys.executable, str(BOARD), "start", "--port", port], env=self.env, check=True, capture_output=True)

        def ask(path, method="GET", **headers):
            c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=10)
            c.request(method, path, headers=headers)
            r = c.getresponse()
            return r.status, json.loads(r.read())

        ours = {"Origin": f"http://127.0.0.1:{port}"}
        self.assertEqual((ask("/api/pending")[1][id]["merge"]["stop"], ask(f"/api/merge?run={id}", "POST")[0], ask("/api/merge?run=nope", "POST", **ours)[0]), (None, 403, 404))
        self.assertEqual(ask(f"/api/merge?run={id}", "POST", **ours), (200, {"error": None, "stop": None}))
        self.k("place", "--merge", "off")
        self.assertEqual((ask("/api/pending")[1][id]["merge"], ask(f"/api/merge?run={id}", "POST", **ours)[0]), (None, 404))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_answers_leave_the_browser_once_stored(self):
        got = self.js("""
const { state } = await import('./model/state.js'), { answersOf, forgetStoredAnswers, sendAnswers } = await import('./model/answers.js')
const key = 'review:r:abc', posts = [], out = []
let isUp = false
globalThis.fetch = async (url, { body }) => { if (!isUp) throw 0; posts.push([url, body]) }
localStorage[key] = '{"0":{"label":"Yes"},"7":{"label":"gone"}}'
state.runs = [{ id: 'r', guide_tree: 'abc', guide: [{}, {}], answers: { 0: { label: 'No' }, 1: { label: 'Works' } } }]
const seen = () => [answersOf(state.runs[0])[0].label, answersOf(state.runs[0])[1].label]
await sendAnswers(); out.push(forgetStoredAnswers(), seen())
isUp = true
await sendAnswers(); out.push(posts, forgetStoredAnswers(), seen())
state.runs[0].answers[0] = { label: 'Yes' }
localStorage[key] = '{"0":{"label":"Yes"}}'
out.push(forgetStoredAnswers(), key in localStorage, seen(), forgetStoredAnswers())
console.log(JSON.stringify(out))""")
        # Offline it stays and shows; sent is not enough: only what the board gives back is forgotten here.
        self.assertEqual(got, [False, ["Yes", "Works"], [["/api/answer?run=r&tree=abc&step=0", '{"label":"Yes"}']], False, ["Yes", "Works"],
                               True, False, ["Yes", "Works"], False])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_markdown_reader(self):
        cases = {
            "# A `b` **c**": "<h1>A <code>b</code> <strong>c</strong></h1>",
            "one\ntwo\n\nthree": "<p>one\ntwo</p><p>three</p>",
            "- [ ] AC1: x\n- [x] y": '<ul><li class="check"><input type="checkbox" disabled=""></input><b class="ac">AC1</b>x</li>'
                                     '<li class="check"><input type="checkbox" disabled="" checked=""></input>y</li></ul>',
            "- a\n  more\n  - b\n- c": "<ul><li>a\nmore<ul><li>b</li></ul></li><li>c</li></ul>",
            "3. a\n\n4. b\n\nend": '<ol start="3"><li>a</li><li>b</li></ol><p>end</p>',
            "| A | B |\n| --- | --- |\n| `x|y` | z \\| w |": '<div class="wide"><table><thead><tr><th>A</th><th>B</th></tr></thead><tbody>'
                                                            "<tr><td><code>x|y</code></td><td>z | w</td></tr></tbody></table></div>",
            "```js\n# no\n\n- no\n```": "<pre><code># no\n\n- no</code></pre>",
            "> q": "<blockquote><p>q</p></blockquote>",
            "a\n\n---\nb": "<p>a</p><hr></hr><p>b</p>",
            "snake_case_name, 2 * 3 * 4 y *si*": "<p>snake_case_name, 2 * 3 * 4 y <em>si</em></p>",
            # From a ticket: never markup, never another scheme.
            "<img src=x onerror=alert(1)>": "<p>&lt;img src=x onerror=alert(1)></p>",
            "[a](javascript:alert(1)) [b](https://e.com/x)": '<p>a) <a href="https://e.com/x" target="_blank" rel="noreferrer">b</a></p>',
            "see https://e.com/a.": '<p>see <a href="https://e.com/a" target="_blank" rel="noreferrer">https://e.com/a</a>.</p>',
            "**open": "<p>**open</p>", "- ": "<ul><li></li></ul>", "```\nopen": "<pre><code>open</code></pre>",
        }
        shown = self.js("const { markdown } = await import('./lib/markdown.js'); console.log(JSON.stringify(args[0].map(x => htmlOf(markdown(x)))))", list(cases))
        for (source, want), got in zip(cases.items(), shown):
            with self.subTest(source):
                self.assertEqual(got, want)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_page_draws_a_run_in_every_state(self):
        # The page is short: what its rows open is read with it.
        page = """
const { state } = await import('./model/state.js'), { draw } = await import('./page.js')
const { report } = await import('./views/report.js'), { results } = await import('./views/results.js')
localStorage['review:r:abc'] = '{"0":{"label":"Yes","fix":true}}'
const show = (runs, pulls = {}, hash = '#run=r') => { Object.assign(state, { runs, pulls }); location.hash = hash; draw(); return byId.main.text }
const showAll = run => [show([run]), textOf(results(run)), textOf(report(run))].join(' ')
"""
        passes = lambda n, *kinds: [{"round": n, "stage": s, "kind": k, "text": t, "at": f"2026-01-01T00:{n}{i}:00Z"} for i, (s, k, t) in enumerate(kinds)]
        first = passes(0, ("intake", "running", ""), ("intake", "done", ""), ("verify", "running", ""), ("verify", "check:mutate", "1/2 FAILED"), ("verify", "changes", ""))
        again = passes(1, ("spec", "repair", "a test is missing"), ("spec", "running", ""), ("approve", "running", ""), ("approve", "done", ""))
        stages = lambda s: {k: {"status": s} for k in ("intake", "spec", "build", "verify", "security", "review", "approve")}
        cases = [{"id": "r", "repo": "/x", "repo_name": "x", "title": "Title", "ticket": "T-1", "created": "2026-01-01T00:00:00Z", "updated": "2026-01-01T00:00:00Z", "reasons": ["why"],
                  "files": ["brief.md", "check-mutate.json", "odd.md"], "round": len(events) and events[-1]["round"], "events": events, "status": status, "stages": stages(stage), "pr": pr, "classification": kind,
                  "guide_tree": "abc" if events else "old", "guide": kind and [{"kind": "decide", "title": "Which one?"}, {"kind": "try", "title": "Run it"}]}
                 for events in ([], first, first + again) for status, stage, pr, kind in (("running", "running", None, None), ("blocked", "blocked", None, None),
                                                                                          ("done", "done", "https://github.com/a/b/pull/1", "human"), ("abandoned", "pending", None, None))]
        everything = page + "console.log(JSON.stringify(args[0].map(showAll)))"
        for case, shown in zip(cases, self.js(everything, cases)):
            with self.subTest(status=case["status"], events=len(case["events"])):
                self.assertEqual([x in shown for x in ("Resultados por etapa", "Cambios en el código", "Informe")], [True, bool(case["pr"]), bool(case["events"])])
                # What happens now, unless the review of a delivered run already says it; and what each stage reached.
                for status, text in (("running", "no tienes que hacer nada"), ("blocked", "te necesita"), ("abandoned", "Abandonada")):
                    self.assertEqual(text in shown, case["status"] == status)
                self.assertEqual("Los tests notan 1 de 2 errores sembrados" in shown, bool(case["events"]))
                self.assertEqual("Dejó el ticket escrito como brief" in shown, case["status"] == "done")
                if case["guide"]:
                    self.assertIn("Te falta 1 de 2" if case["events"] else "2 puntos", shown)
                self.assertEqual("Ver por qué" in shown, case["round"] == 1 and case["status"] in ("running", "blocked"))
                # The report: how many times it came back and through whom, and each round told as why, what, how it was checked and how it ended.
                for text in ("Volvió atrás 1 vez; la última, por Cobertura", "El trabajo volvió atrás 1 vez: 1 por Cobertura.", "Corrección 1: los tests no notaban 1 error", "Por qué a test is missing", "Cómo acabó Entregado"):
                    self.assertEqual(text in shown, case["round"] == 1, text)
                for text in ("Primera vuelta", "Cobertura   puso 2 errores a propósito en el código: los tests notaron 1.", "Cómo acabó Cobertura pidió cambios"):
                    self.assertEqual(text in shown, bool(case["events"]), text)
        # The agent's own sentence wins over what the script counted, and an introduction gives way to what it announces.
        said = {**cases[-2], "events": [{**e, "text": "Two cases had no test." if e["stage"] == "verify" and e["kind"] == "changes" else "Must fix (see security.md):\n\n1. `a` hangs\n\n2. b" if e["kind"] == "repair" else e["text"]} for e in first + again]}
        told, = self.js(everything, [said])
        self.assertIn("Two cases had no test.", told)
        self.assertIn("Por qué", told)
        self.assertEqual(("a propósito" in told, told.count("Must fix (see security.md)")), (False, 1))  # once, by the clock

        # The comments as a stop of the line, from what gh reads to the permission.
        done, note = {**cases[-2], "tree": "b", "round": 1, "reopened": 1}, {"verdict": "applies", "approved": None, "round": 1, "seen": ["a"], "reason": "r"}
        fixing = {**done, "status": "running", "ask": True, "permit": None, "classification": None, "stages": {**stages("done"), "approve": {"status": "pending"}}, "comments": {"T1": note}}
        lesson = [{"round": 1, "comments": ["T1"], "stage": "review", "cause": "c", "approved": None}]
        run = page + """
const { commentsState } = await import('./model/comments.js'), { statusText } = await import('./model/run.js')
const pulls = { r: { state: 'OPEN', open: 1, last: { T1: 'a' } } }
console.log(JSON.stringify(args[0].map(([run, isLive]) => {
  show([run], isLive ? pulls : {})
  const { tone, text } = commentsState(run) || {}
  return [tone ? [tone, text] : null, statusText(run) === 'Espera tu permiso para el push']
})))"""
        states = [[done, False], [done, True], [{**done, "comments": {"T1": {**note, "verdict": None}}}, True], [{**done, "comments": {"T1": {**note, "round": None}}}, True],
                  [{**fixing, "stages": stages("pending")}, True], [fixing, True], [{**fixing, "lessons": lesson}, True], [{**fixing, "lessons": lesson, "permit": "b"}, True],
                  [{**done, "comments": {"T1": {**note, "approved": True}}}, True], [{**done, "pr": None}, False]]
        self.assertEqual(self.js(run, states), [[["pending", "En vivo"], False], [["changes", "1 sin revisar"], False], [["running", "Revisando"], False], [["changes", "Espera tu respuesta"], False],
            [["running", "Corrigiendo"], False], [["running", "Corrigiendo"], False], [["changes", "Espera tu permiso"], True], [["running", "Respondiendo"], False], [["done", "Atendidos"], False], [None, False]])

        # The steps in the order they happen, with one at most under way, and what each asks of the person.
        blocked, qa = {**fixing, "status": "blocked", "stages": {**fixing["stages"], "review": {"status": "blocked"}}}, {"down": "`api` answers 500", "manual": ["AC2", "AC6", "AC7"]}
        ready = {**fixing, "lessons": lesson, "qa": qa, "stages": {**fixing["stages"], "qa": {"status": "done"}}}
        run = page + """
const { stepsOf } = await import('./model/steps.js')
console.log(JSON.stringify(args[0].map(([run, pull]) => {
  const text = show([run], pull ? { r: pull } : {})
  return [stepsOf(run).map(step => `${step.here ? '>' : ''}${step.name}:${step.status}`), text]
})))"""
        live = lambda *ids, state="OPEN": {"state": state, "open": len(ids), "last": dict.fromkeys(ids, "a")}
        early = {**fixing, "tree": None, "adopted": True, "stages": {**stages("pending"), "intake": {"status": "done"}}}  # no code yet: nothing is permitted
        cases_ = [("nothing sent yet", {**cases[0], "stages": {**stages("pending"), "intake": {"status": "done"}}}, None, "Entender el ticket:done >Escribir el código:running Revisar el cambio:pending Entregar el PR:pending Unir el PR:pending", ["Sigue Spec Writer", "no tienes que hacer nada", "revisar el PR y unirlo"], ["No hace falta mandar"]),
                  ("fixing", early, live("T1"), "Juzgar comentarios:done >Corregir el código:running Revisar el cambio:pending Dar tu permiso:pending Subir al PR:pending Unir el PR:pending", ["dar tu permiso", "No hace falta mandar comentarios a revisar"], []),
                  ("retro", fixing, live("T1"), "Juzgar comentarios:done Corregir el código:done >Revisar el cambio:running Dar tu permiso:pending Subir al PR:pending Unir el PR:pending", ["En curso: Retro"], []),
                  ("stopped", blocked, live("T1"), "Juzgar comentarios:done Corregir el código:done >Revisar el cambio:blocked Dar tu permiso:pending Subir al PR:pending Unir el PR:pending", ["te necesita"], []),
                  ("permission", ready, live("T1"), "Juzgar comentarios:done Corregir el código:done Revisar el cambio:done >Dar tu permiso:changes Subir al PR:pending Unir el PR:pending", ["Paso 4 de 6", "1 comentario corregido", "QA no pudo abrir la app", "AC2, AC6 y AC7", "No hace falta mandar"], ["no tienes que hacer nada"]),
                  ("one more came", ready, live("T1", "T2"), "Juzgar comentarios:done Corregir el código:done Revisar el cambio:done >Dar tu permiso:changes Subir al PR:pending Unir el PR:pending", ["1 comentario llegó"], ["No hace falta mandar"]),
                  ("github is silent", ready, None, "Juzgar comentarios:done Corregir el código:done Revisar el cambio:done >Dar tu permiso:changes Subir al PR:pending Unir el PR:pending", ["ya tiene veredicto"], ["No hace falta mandar"]),
                  ("pushing", {**ready, "permit": "b"}, live("T1"), "Juzgar comentarios:done Corregir el código:done Revisar el cambio:done Dar tu permiso:done >Subir al PR:running Unir el PR:pending", ["Sigue Approver", "revisar el PR y unirlo"], []),
                  ("new comments", done, live("T1", "T2"), "Entender el ticket:done Escribir el código:done Revisar el cambio:done Entregar el PR:done >Unir el PR:changes", ["Hay 2 comentarios sin revisar en el PR", "Mándalos a revisar", "/konstruct:fix T-1"], []),
                  ("being judged", {**done, "comments": {"T1": {**note, "verdict": None}}}, live("T1"), ">Juzgar comentarios:running Escribir el código:pending Revisar el cambio:pending Entregar el PR:pending Unir el PR:pending", ["Revisando los comentarios"], ["No hace falta mandar"]),
                  ("safe", {**done, "classification": "safe", "guide": []}, live(), "Entender el ticket:done Escribir el código:done Revisar el cambio:done Entregar el PR:done >Unir el PR:changes", ["Listo para unir"], []),
                  ("merged", done, live(state="MERGED"), "Entender el ticket:done Escribir el código:done Revisar el cambio:done Entregar el PR:done Unir el PR:done", ["ya está unido"], ["Te toca"])]
        for (name, _, _, order, says, never), (got, shown) in zip(cases_, self.js(run, [[c[1], c[2]] for c in cases_])):
            with self.subTest(step=name):
                self.assertEqual(" ".join(got), order)
                for text in says:
                    self.assertIn(text, shown)
                for text in never:
                    self.assertNotIn(text, shown)

        # Which command each run asks for; another repo always builds its part.
        run = page + """
const { runCommand, missingRepoText } = await import('./views/pieces.js')
console.log(JSON.stringify(args[0].map(run => [runCommand(run), textOf(missingRepoText(run, { name: 'web', files: [], note: 'n' }))])))"""
        new = {"ticket": "T-1", "status": "running", "reopened": 0}
        states = [new, {**new, "status": "blocked"}, {**new, "status": "done"}, {**new, "adopted": True}, {**new, "reopened": 1}]
        said = self.js(run, states)
        self.assertEqual([command for command, _ in said], ["/konstruct:run T-1"] * 2 + ["/konstruct:fix T-1"] * 3)
        for _, text in said:
            self.assertIn("/konstruct:run T-1", text)

        # One row for all the comments on the page; what each came to and what it taught, in what it opens.
        taught = {**fixing, "comments": {"T1": {**note, "kind": "copilot", "path": "calc.py", "line": 2, "evidence": ["calc.py:2"], "fix": "check it"}, "T2": {"verdict": "nothing", "approved": None, "seen": [], "reason": "thanks"}}}
        run = page + """
const { lessonBox, rulingBox } = await import('./views/threads.js')
console.log(JSON.stringify(args[0].map(run => [show([run]), textOf(results(run)), textOf(Object.values(run.comments || {}).map(rulingBox)), textOf((run.lessons || []).map(lessonBox))].join(' '))))"""
        early, late = self.js(run, [taught, {**taught, "lessons": [{**lesson[0], "cause": "nobody tried zero"}]}])
        for text in ("2 leídos: 1 procede y 1 no pide cambios", "check it", "corregido en la corrección 1; falta tu permiso"):
            self.assertIn(text, early)
        self.assertIn("nobody tried zero", late)

        # What it delivered, in the words of the PR; before there is one, what the brief asks for.
        told = {**cases[-2], "files": ["spec.md", "build.md"], "criteria": {"tested": 1, "manual": 2}, "summary": "It adds **fees**.", "goal": "Charge them.",
                "stages": {**stages("done"), "build": {"status": "done", "note": "Orders over 100 pay `10%`."}}}
        after, before = self.js(run, [told, {**told, "summary": None, "pr": None}])
        self.assertIn("1 criterio con test, 2 se prueban a mano", after)
        self.assertEqual(("fees" in after, "Qué se busca" in after, "Charge them." in before), (True, False, True))
        self.assertIn("Escribió el código Orders over 100 pay", after)  # the stage's own sentence, under what the script knows

        # A new message in a thread already attended counts; our own answer does not.
        run = """
const { state } = await import('./model/state.js'), { commentsState } = await import('./model/comments.js')
const after = said => { state.pulls = { r: { state: 'OPEN', open: 1, last: { T1: said } } }; return commentsState(args[0]) }
console.log(JSON.stringify([after('a'), after(null), after('new')].map(({ tone, text }) => [tone, text])))"""
        self.assertEqual(self.js(run, {**done, "comments": {"T1": {**note, "approved": True}}}), [["done", "Atendidos"], ["done", "Atendidos"], ["changes", "1 sin revisar"]])

        # On another pull request: which one goes first, with the button and without it.
        run = page + """
localStorage['review:r:abc'] = JSON.stringify([{ label: 'Yes', fix: false }, { label: 'Works', fix: false }])
const seen = merge => show(args, { r: { state: 'OPEN', open: 0, last: {}, merge } })
console.log(JSON.stringify([seen(null), seen({ stop: 'stacked', base: 'feat/pay' })]))"""
        without, button = self.js(run, {**cases[-2], "stacked": True, "base": "feat/pay"})
        for text in ("Se une después de  feat/pay", "Une este PR en GitHub después del de feat/pay."):
            self.assertIn(text, without)
        self.assertIn("Todavía no se puede unir. Une primero el PR de feat/pay.", button)

        # Merging: the reason while it cannot be, and a question before doing it. One Enter too many merges nothing.
        run = page + """
const { onChange } = await import('./model/state.js'), [run, offer] = args, posts = []
onChange(draw)
globalThis.setTimeout = () => {}
let reply = { error: null, stop: null }
globalThis.fetch = async (url, options) => (options && posts.push(url), { ok: true, json: async () => options ? reply : {} })
const buttons = node => node.tagName === 'BUTTON' ? [node] : (node.childNodes || []).flatMap(buttons)
const press = name => buttons(byId.main).find(button => button.text === name).onclick()
const names = () => buttons(byId.main).filter(button => ['Unir el PR', 'Cancelar', 'Sí, unir'].includes(button.text)).map(button => button.text)
const open = merge => show([run], { r: { state: 'OPEN', open: 0, last: {}, merge } })
const out = [open(null), names(), open({ ...offer, stop: 'order', repo: 'api' }), names(), open(offer), names()]
press('Unir el PR'); out.push(byId.main.text, names(), buttons(byId.main).find(button => button.html.includes('data-key="merge"')).text)
press('Cancelar'); out.push(names(), posts.length)
press('Unir el PR'); await press('Sí, unir'); out.push(posts, byId.main.text)
console.log(JSON.stringify(out))"""
        safe = {**done, "classification": "safe", "guide": [], "comments": {}, "repo_name": "x", "pr": "https://github.com/a/x/pull/9"}
        off, no_button, waits, still_none, ready, one, question, two, focused, again, sent, posts, merged = self.js(run, safe, {"stop": None, "base": "main", "method": "SQUASH", "checks": None})
        self.assertEqual((no_button, still_none, one, two, focused, again, sent, posts), ([], [], ["Unir el PR"], ["Cancelar", "Sí, unir"], "Cancelar", ["Unir el PR"], 0, ["/api/merge?run=r"]))
        self.assertNotIn("Ya puedes unir", off)
        self.assertIn("Une primero api", waits)
        self.assertIn("Ya puedes unir el PR.", ready)
        for text in ("¿Unir x#9 a main?", "un squash", "no tiene CI"):
            self.assertIn(text, question)
        self.assertIn("El PR ya está unido", merged)

        # Somebody else's pull request: the stages it never went through do not look done.
        adopted = {**done, "adopted": True, "classification": None, "stages": {**{k: {"status": "done", "skipped": True} for k in stages("done")}, "intake": {"status": "done"}}}
        shown, state = self.js(page + "const { statusText } = await import('./model/run.js'); console.log(JSON.stringify([show(args), statusText(args[0])]))", adopted)
        self.assertEqual((shown.count("Fuera de konstruct"), shown.count("Listo"), state), (3, 1, "PR de otros"))
        self.assertIn("PR adoptado", shown)

        # One ticket in two repos: a card that says what is missing, until its pull request exists.
        api = {**cases[-2], "id": "api", "repo": "/api", "repo_name": "api", "needs": [{"repo": "/web", "name": "web", "branch": "feat/x", "files": ["schema.graphql"], "met": None}]}
        web = {**cases[0], "id": "web", "repo": "/web", "repo_name": "web", "ticket": "t-1", "stages": {**cases[0]["stages"], "qa": {"status": "running"}}}
        run = page + """
const { evidence } = await import('./views/evidence.js'), [api, web] = args
const check = { at: '2026-01-01T00:00:00Z', down: null, tree_changed: false, services: [{ name: 'app', repo: 'web', at: 'main' }], manual: [{ id: 'AC3', why: 'needs a phone' }],
  results: [{ id: 'AC1', ok: true, video: 'AC1.webm', seconds: 3 }, { id: 'AC2', ok: false, why: 'not there', video: 'AC2.webm', seconds: 3 }] }
const list = (...runs) => show(runs, {}, '')
console.log(JSON.stringify([list(api), list(api, web), list(api, { ...web, pr: 'https://x' }), show([api, web], {}, '#run=web'), textOf(evidence(web, 'check-qa.json', check))]))"""
        alone, both, met, shown, proof = self.js(run, api, web)
        for text in ("En curso (1)", "Falta su PR", "Espera a web", "feat/x", "/konstruct:run T-1"):
            self.assertIn(text, alone)
        self.assertIn("En curso (1)", both)
        self.assertNotIn("Falta su PR", both)
        self.assertIn("Une primero api", met)
        self.assertNotIn("Espera a", met)
        self.assertIn("Prueba la app en un navegador", shown)
        self.assertIn("También en", shown)
        for text in ("1 de 2 comprobados", "needs a phone", "web @ main"):
            self.assertIn(text, proof)
        self.assertLess(proof.index("AC2"), proof.index("AC1"))  # what fails goes first

        # Every answer given: the page says what is next, and a merged pull request asks for nothing.
        run = page + """
const answered = (fix, state, draft) => {
  localStorage['review:r:abc'] = JSON.stringify([{ label: 'Yes', fix }, { label: 'Works', fix: false }])
  return show(args, { r: { state, draft, open: 0 } })
}
console.log(JSON.stringify([answered(true, 'OPEN'), answered(false, 'OPEN'), answered(true, 'MERGED'), answered(false, 'OPEN', true), answered(true, 'OPEN', true)]))"""
        fix, clean, merged, draft, draft_fix = self.js(run, cases[-2])
        self.assertIn("Aprobar", draft)
        self.assertNotIn("Abrir el PR en GitHub", draft)
        self.assertIn("Abrir el PR en GitHub", clean)
        self.assertNotIn("Aprobar", fix + clean + merged + draft_fix)
        for text in ("Falta pedir 1 corrección", "Ver y copiar el pedido", "Se corrige antes de unir (1)", "Sin cambios (1)", "Tu respuesta: Yes"):
            self.assertIn(text, fix)
        self.assertIn("No pediste cambios", clean)
        self.assertNotIn("Ver y copiar el pedido", clean + merged)
        self.assertIn("ya está unido", merged)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_review_shows_only_its_lines(self):
        patch = "@@ -1,9 +1,10 @@\n" + "".join(f" {n}\n" for n in range(1, 6)) + "-old\n+new\n+more\n" + "".join(f" {n}\n" for n in range(7, 11)) + "\\ No newline at end of file\n"
        run = """
const { excerpt } = await import('./lib/patch.js'), { reasonsInWords } = await import('./model/reasons.js'), [patch, reasons] = args
console.log(JSON.stringify([excerpt(patch, 9, 9), excerpt(patch, 1, 1), excerpt(patch, 50, 60), reasonsInWords(reasons)]))"""
        reasons = ["sensitive path: a/b.json (**/a/**)", "1890 changed lines, over the limit of 400", "criteria without an automated test: AC1, AC2", "mine"]
        near, top, none, why = self.js(run, patch, reasons)
        self.assertEqual(near.split("\n"), ["@@ -6 +6 @@", "-old", "+new", "+more", " 7", " 8", " 9", " 10"])
        self.assertEqual((top.split("\n"), none), (["@@ -1 +1 @@", " 1", " 2", " 3", " 4"], ""))
        self.assertEqual(why, ["1890 líneas cambiadas, sobre el límite de 400", "2 criterios sin test automático", "mine", "archivos delicados: a/b.json"])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_activity_by_round(self):
        log = [(0, "intake", "created", ""), (0, "intake", "running", ""), (0, "intake", "branch", ""), (0, "intake", "blocked", "ask"), (0, "intake", "running", ""), (0, "intake", "done", ""),
               (0, "verify", "running", ""), (0, "verify", "check:mutate", "1/3 FAILED"), (0, "verify", "check:mutate", "2/3 FAILED"), (0, "verify", "changes", ""),
               (1, "build", "repair", "fix it"), (1, "security", "running", ""), (1, "review", "running", ""), (1, "security", "done", "")]
        events = [{"round": r, "stage": s, "kind": k, "text": t, "at": n} for n, (r, s, k, t) in enumerate(log, 1)]
        run = """
const { roundsOf } = await import('./model/rounds.js')
const cells = row => [row.stage, row.kind, row.text || '', row.started || 0, row.ended || 0, row.from ? row.from.map(x => x.stage).join() : row.check?.text || '']
console.log(JSON.stringify(roundsOf(args[0]).map(round => [round.number, round.at, round.end, round.rows.map(cells)])))"""
        self.assertEqual(self.js(run, events), [
            [0, 1, 10, [["intake", "blocked", "ask", 2, 4, ""], ["intake", "done", "", 5, 6, ""], ["verify", "changes", "", 7, 10, "2/3 FAILED"]]],
            [1, 11, 14, [["build", "repair", "fix it", 0, 0, "verify"], ["security", "done", "", 12, 14, ""], ["review", "running", "", 13, 0, ""]]]])

        # Who asked for each round, and the deliveries they make: only people start another one.
        ends = lambda n, stage, kind="done": [(n, stage, "running", ""), (n, stage, kind, "")]
        judged = lambda n, text: [(n, "approve", "comments", "2 pending"), (n, "approve", "verdicts", text)]
        log = [*ends(0, "verify", "changes"), (1, "spec", "repair", ""), *ends(1, "approve"), *judged(1, "2 nothing"), (2, "spec", "repair", "x — user: y"), *ends(2, "approve"),
               *judged(2, "1 applies, 1 nothing"), (3, "spec", "repair", ""), *ends(3, "review"), (4, "build", "repair", "x — user: undo it"), *ends(4, "approve", "blocked"), (5, "build", "repair", "x — user: go on")]
        adopted = [*ends(0, "intake"), *judged(0, "1 other_fix"), (1, "spec", "repair", ""), *ends(1, "approve")]
        run = """
const { deliveriesOf } = await import('./model/rounds.js')
const cells = round => [round.number, round.end, round.rows.find(row => row.from)?.by || '']
console.log(JSON.stringify(args.map(events => deliveriesOf(events).map(({ by, rounds }) => [by || '', rounds.map(cells)]))))"""
        self.assertEqual(self.js(run, *[[{"round": r, "stage": s, "kind": k, "text": t, "at": n} for n, (r, s, k, t) in enumerate(x, 1)] for x in (log, adopted)]), [
            [["", [[0, 2, ""], [1, 5, ""]]], ["review", [[2, 10, "review"]]], ["comments", [[3, 15, "comments"], [4, 18, "user"], [5, 19, ""]]]],
            [["", [[0, 2, ""]]], ["comments", [[1, 7, "comments"]]]]])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_pull_request_page(self):
        run = """
const { diff } = await import('./views/diff.js'), { withoutHtml } = await import('./lib/markdown.js')
const file = { patch: '@@ -5,3 +5,3 @@ f\\n a\\n-b\\n+c\\n d\\n\\\\ No newline at end of file' }
const at = (author, line, side) => ({ id: author, line, side, comments: [{ author, body: '' }] })
const threads = [at('new', 6, 'RIGHT'), at('old', 6, 'LEFT'), at('far', 90, 'RIGHT'), at('gone', null, 'RIGHT')]
const session = { run: {}, fresh: new Set(), unfolded: new Map() }
const isRow = node => node.tagName === 'TR' && !node.html.includes('<details')
const rows = node => node.tagName === 'DETAILS' ? [`<${node.childNodes[0].text.split(' · ')[0]}>`]
  : isRow(node) ? [node.childNodes.map(cell => cell.text).join('|')] : (node.childNodes || []).flatMap(rows)
console.log(JSON.stringify([diff(file, threads, session).flatMap(rows), textOf(diff({ patch: null })), args[0].map(withoutHtml)]))"""
        cases = {
            "<!-- x --><details><summary><strong>3 issues</strong></summary>\n- <picture><source><img alt=\"High\"></picture> a": "**3 issues**\n\n- **High**  a",
            "`<b>` &lt;T&gt; List<String> <script>x</script> \\[P3\\]": "`<b>` <T> List<String> <script>x</script> [P3]",
            "```\n<b>\n```": "```\n<b>\n```",
        }
        table, binary, texts = self.js(run, list(cases))
        # Each thread under its line, on its side; what is no longer in the diff goes first.
        self.assertEqual(table, ["<far>", "<gone>", "@@ -5,3 +5,3 @@ f", "5|5| a", "6||-b", "<old>", "|6|+c", "<new>", "7|7| d"])
        self.assertIn("binario", binary)
        self.assertEqual(texts, list(cases.values()))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_comments_by_verdict(self):
        said = lambda i, team=True, body="x": {"id": i, "team": team, "body": body}
        live = {"threads": [{"id": "new", "resolved": False, "comments": [said("a")]}, {"id": "fixed", "resolved": False, "comments": [said("b"), said("c", body="Done.\n\n<!-- konstruct -->")]},
                            {"id": "again", "resolved": False, "comments": [said("d"), said("e")]}, {"id": "stranger", "resolved": False, "comments": [said("f", team=False)]},
                            {"id": "closed", "resolved": True, "comments": [said("g")]}],
                "talk": [said("general"), said("empty", body=" "), said("mine", body="Done.\n<!-- konstruct -->")]}
        known = {"fixed": {"verdict": "applies", "seen": ["b"], "reason": "r"}, "again": {"verdict": "rejected", "seen": ["d"], "reason": "r"},
                 "md-1": {"kind": "file", "author": "n.md", "text": "t", "verdict": "scope", "seen": ["md-1"], "reason": "r"}}
        run = """
const { groupComments } = await import('./model/comments.js'), [pull, judged] = args
const ids = groups => groups.map(([title, threads]) => [title, threads.map(thread => thread.id)])
console.log(JSON.stringify([ids(groupComments(pull, judged)), ids(groupComments({ error: 'network' }, judged))]))"""
        full, offline = self.js(run, live, known)
        self.assertEqual(full, [["Por revisar", ["new", "again", "general"]], ["Proceden", ["fixed"]], ["Necesitan tu decisión", ["md-1"]],
                                ["De personas sin acceso de escritura: nadie actúa sobre ellos", ["stranger"]], ["Resueltos en GitHub", ["closed"]]])
        # Without GitHub, the verdicts the run keeps.
        self.assertEqual(offline, [["Proceden", ["fixed"]], ["Necesitan tu decisión", ["md-1"]], ["No proceden", ["again"]]])

        # Among all the comments, only what still needs the person starts unfolded; in the code, every open thread does.
        run = """
const { threadBox } = await import('./views/threads.js'), [comments, threads] = args
const isOpen = place => thread => threadBox(thread, { run: { comments }, fresh: new Set(['news']), unfolded: new Map() }, place).open
console.log(JSON.stringify([threads.map(isOpen('list')), threads.map(isOpen('line'))]))"""
        thread = lambda i, resolved=False, comment="x": {"id": i, "resolved": resolved, "comments": [said(comment)]}
        threads = [thread("new"), thread("fixed"), thread("md-1"), thread("fixed", comment="news"), thread("closed", True)]
        self.assertEqual(self.js(run, known, threads), [[True, False, True, True, False], [True, True, True, True, False]])

    @unittest.skipUnless(sys.platform == "darwin", "launchd")
    def test_always_survives_plugin_updates(self):
        """With a fake launchctl that starts what the plist says: never touches the real launchd."""
        fake, port = self.tmp / "bin", "45918"
        fake.mkdir()
        (fake / "launchctl").write_text(f"""#!{sys.executable}
import plistlib, subprocess, sys
open("{self.tmp}/calls", "a").write(sys.argv[1] + "\\n")
if sys.argv[1] == "bootstrap":
    p = plistlib.load(open(sys.argv[3], "rb"))
    subprocess.run(["pkill", "-f", p["ProgramArguments"][1]])
    subprocess.Popen(p["ProgramArguments"], env=p["EnvironmentVariables"], start_new_session=True,
                     stdin=-3, stdout=-3, stderr=-3)
""")
        (fake / "launchctl").chmod(0o755)
        env = {**self.env, "HOME": str(self.tmp), "PATH": f"{fake}:{os.environ['PATH']}"}
        plist = self.tmp / "Library/LaunchAgents/tech.kodim.konstruct.board.plist"

        def board(action):
            r = subprocess.run([sys.executable, str(BOARD), action, "--port", port], env=env, capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            return r.stdout.strip()

        def calls():
            return (self.tmp / "calls").read_text().split().count("bootstrap")

        self.addCleanup(subprocess.run, [sys.executable, str(BOARD), "stop", "--port", port], env=env, capture_output=True)
        board("always")
        self.assertNotIn(str(ROOT), plist.read_text())  # nothing points at the versioned plugin folder
        board("start")
        self.assertEqual(calls(), 1)  # already running and up to date
        (self.tmp / "home/board/web/index.html").write_text("old version")
        board("start")
        self.assertEqual(calls(), 2)
        self.assertNotEqual((self.tmp / "home/board/web/index.html").read_text(), "old version")
        self.assertEqual(board("stop"), "stopped")
        self.assertFalse(plist.exists())
        self.assertEqual(board("stop"), "not running")


if __name__ == "__main__":
    unittest.main()
