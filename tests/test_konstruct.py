"""End-to-end over a real temporary repo. Run: tests/run.sh"""
import http.client
import json
import os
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
TEST = "import unittest\nfrom calc import fee\nclass T(unittest.TestCase):\n    def test_fee(self):\n        self.assertEqual(fee(100), {expected})\n"
RUN = f"{sys.executable} -m unittest test_fee"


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
        (self.tmp / "tools/uv").write_text(f'#!/bin/sh\necho "$@" >> {self.tmp}/upgrades\n')
        for tool in (self.graphify, self.tmp / "tools/uv"):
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

    def k(self, *args, refused=None):
        if args[0] not in ("start", "config", "list", "place"):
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
        self.assertTrue(self.mutate()["ok"])
        self.k("stage", "verify", "done", "--verdict", "approved")
        for name in ("security", "review"):
            self.k("stage", name, "start")
        for name in ("security", "review"):
            self.artifact(f"{name}.md")
            self.k("stage", name, "done", "--verdict", "approved")
        self.k("stage", "approve", "start")
        self.artifact("pr.md")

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

    def test_order_is_enforced(self):
        self.start()
        self.k("stage", "build", "start", refused="needs spec")
        self.k("stage", "intake", "done", refused="not running")
        self.k("stage", "intake", "start")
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
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("x"), refused="approved no comment")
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

        (self.tmp / "tools/gh").write_text(f'#!/bin/sh\ncase "$*" in */files*) echo "[[]]";; *) cat {self.tmp}/pr.json;; esac\n')
        (self.tmp / "tools/gh").chmod(0o755)
        pr(state="MERGED")
        self.assertEqual(self.k("comments"), {"state": "MERGED", "pending": []})
        pr(head="0" * 40)
        self.k("comments", refused="bring it up to date")
        pr()
        out = self.k("comments")
        self.assertEqual([(c["id"], c["author"]) for c in out["pending"]], [("T1", "boss"), ("T2", "copilot-pull-request-reviewer"), ("G", "boss")])
        self.assertEqual([c["author"] for c in out["outsiders"]], ["copilot-fan"])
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
        self.artifact("verdicts.json", good)
        (self.wt / "calc.py").write_text((self.wt / "calc.py").read_text() + "# judge\n")
        self.k("verdicts", refused="read-only")
        self.git("checkout", "-q", "calc.py", cwd=self.wt)
        self.assertEqual([v["author"] for v in self.k("verdicts")["verdicts"]], ["boss", "copilot-pull-request-reviewer", "boss"])
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("x"), refused="without the user's decision")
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
        self.k("repair", "--to", "build", "--pr-comments", "--reason", self.text("x"), refused="approved no comment")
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


class Board(Base):
    def test_board_serves_runs_and_nothing_else(self):
        self.intake()
        port = "45917"
        self.addCleanup(subprocess.run, [sys.executable, str(BOARD), "stop", "--port", port], env=self.env, capture_output=True)
        subprocess.run([sys.executable, str(BOARD), "start", "--port", port], env=self.env, check=True, capture_output=True)

        def get(path, host="localhost"):
            c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=5)
            c.request("GET", path, headers={"Host": f"{host}:{port}"})
            r = c.getresponse()
            return r.status, r.read()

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
        self.assertIn(b"AC1", get(f"/api/file?run={run['run']}&name=brief.md")[1])
        for name in ("state.json", "../../../../shop/.env", "/etc/passwd"):
            self.assertEqual(get(f"/api/file?run={run['run']}&name={name}")[0], 404)
        self.assertEqual(get("/api/file?run=../..&name=brief.md")[0], 404)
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
case "$*" in *pulls/7/files*) cat {answers}/files;; *p0:repository*) cat {answers}/counts;; *after=*) cat {answers}/page2;; *) cat {answers}/page1;; esac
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
        (answers / "counts").write_text(json.dumps({"data": {"p0": {"pullRequest": {"state": "OPEN", "reviewThreads": {"nodes": [{"isResolved": True}, {"isResolved": False}]}}}}}))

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
        self.assertEqual(ask("show(github.pending([u])); show(github.pending([u]))"), [{url: {"state": "OPEN", "open": 1}}] * 2)
        self.assertEqual(calls.read_text().count("graphql"), 1)
        # Through the board: only a run's own pull request can be read.
        port = "45919"
        self.addCleanup(subprocess.run, [sys.executable, str(BOARD), "stop", "--port", port], env=self.env, capture_output=True)
        subprocess.run([sys.executable, str(BOARD), "start", "--port", port], env=self.env, check=True, capture_output=True)

        def get(path):
            c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=10)
            c.request("GET", path)
            r = c.getresponse()
            return r.status, json.loads(r.read())

        run = get("/api/runs")[1]["runs"][0]["run"]
        self.assertEqual(get(f"/api/pr?run={run}")[1]["name"], "acme/shop#7")
        self.assertEqual(get("/api/pending")[1], {run: {"state": "OPEN", "open": 1}})
        self.assertEqual(get("/api/pr?run=" + url)[0], 404)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_markdown_reader(self):
        html = (ROOT / "scripts/board.html").read_text()
        code = html[html.index("function el("):html.index("const mins =")]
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
        dom = """
class N { constructor(t) { this.tagName = t.toUpperCase(); this.a = ''; this.childNodes = [] }
  setAttribute(k, v) { this.a += ` ${k}="${v}"` } append(...x) { this.childNodes.push(...x) }
  toString() { const t = this.tagName.toLowerCase(); return `<${t}${this.a}>${show(this.childNodes)}</${t}>` } }
const show = x => x.map(n => n instanceof N ? String(n) : n.replace(/</g, '&lt;')).join('')
const document = { createElement: t => new N(t) }
"""
        run = "\nconsole.log(JSON.stringify(JSON.parse(process.argv[1]).map(x => show(markdown(x)))))"
        r = subprocess.run(["node", "-e", dom + code + run, "--", json.dumps(list(cases))], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stderr, "")
        for (source, want), got in zip(cases.items(), json.loads(r.stdout)):
            with self.subTest(source):
                self.assertEqual(got, want)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_page_draws_a_run_in_every_state(self):
        html = (ROOT / "scripts/board.html").read_text()
        code = html[html.index("const STAGES ="):html.index("// The artifact on screen is part")] + html[html.index("function keep("):html.index("function diff(")]
        code += "\n" + next(line for line in html.splitlines() if line.startswith("const when ="))
        dom = """
class N { constructor(t) { this.t = t; this.childNodes = []; this.dataset = {} } get tagName() { return this.t.toUpperCase() }
  setAttribute() {} addEventListener() {} append(...x) { this.childNodes.push(...x) } replaceChildren(...x) { this.childNodes = x }
  querySelector() { return new N('summary') } get text() { return this.childNodes.map(n => n.text ?? n).join(' ') } }
const page_ = { main: new N('main'), nav: new N('nav') }
const document = { createElement: t => new N(t), getElementById: id => page_[id] }, localStorage = { "review:r:abc": '{"0":{"label":"Yes","fix":true}}' }, location = { hash: '#run=r' }, read = () => {}
"""
        passes = lambda n, *kinds: [{"round": n, "stage": s, "kind": k, "text": t, "at": f"2026-01-01T00:{n}{i}:00Z"} for i, (s, k, t) in enumerate(kinds)]
        first = passes(0, ("intake", "running", ""), ("intake", "done", ""), ("verify", "running", ""), ("verify", "check:mutate", "1/2 FAILED"), ("verify", "changes", ""))
        again = passes(1, ("spec", "repair", "a test is missing"), ("spec", "running", ""), ("approve", "running", ""), ("approve", "done", ""))
        stages = lambda s: {k: {"status": s} for k in ("intake", "spec", "build", "verify", "security", "review", "approve")}
        cases = [{"run": "r", "repo": "/x", "repo_name": "x", "title": "Title", "ticket": "T-1", "created": "2026-01-01T00:00:00Z", "updated": "2026-01-01T00:00:00Z", "reasons": ["why"],
                  "files": ["brief.md", "check-mutate.json", "odd.md"], "round": len(events) and events[-1]["round"], "events": events, "status": status, "stages": stages(stage), "pr": pr, "classification": kind,
                  "guide_tree": "abc" if events else "old", "guide": kind and [{"kind": "decide", "title": "Which one?"}, {"kind": "try", "title": "Run it"}]}
                 for events in ([], first, first + again) for status, stage, pr, kind in (("running", "running", None, None), ("blocked", "blocked", None, None),
                                                                                          ("done", "done", "https://github.com/a/b/pull/1", "human"), ("abandoned", "pending", None, None))]
        run = "\nconsole.log(JSON.stringify(JSON.parse(process.argv[1]).map(r => { runs = [r]; draw(); return page_.main.text })))"
        r = subprocess.run(["node", "-e", dom + code + run, "--", json.dumps(cases)], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stderr, "")
        for case, shown in zip(cases, json.loads(r.stdout)):
            with self.subTest(status=case["status"], events=len(case["events"])):
                self.assertIn("Artefactos", shown)
                if case["guide"]:
                    self.assertIn("Te falta 1 de 2" if case["events"] else "2 pasos", shown)
                self.assertEqual("Ver por qué" in shown, case["round"] == 1 and case["status"] in ("running", "blocked"))

        # Every answer given: the page says what is next, and a merged pull request asks for nothing.
        run = """
const r = JSON.parse(process.argv[1]), told = (fix, state) => { localStorage['review:r:abc'] = JSON.stringify([{ label: 'Yes', fix }, { label: 'Works', fix: false }]); pulls = { r: { state, open: 0 } }; runs = [r]; draw(); return page_.main.text }
console.log(JSON.stringify([told(true, 'OPEN'), told(false, 'OPEN'), told(true, 'MERGED')]))"""
        r = subprocess.run(["node", "-e", dom + code + run, "--", json.dumps(cases[-2])], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stderr, "")
        fix, clean, merged = json.loads(r.stdout)
        for text in ("Falta pedir 1 corrección", "Ver y copiar el pedido", "Se corrige antes de unir (1)", "Sin cambios (1)", "Tu respuesta: Yes"):
            self.assertIn(text, fix)
        self.assertIn("No pediste cambios", clean)
        self.assertNotIn("Ver y copiar el pedido", clean + merged)
        self.assertIn("ya está unido", merged)

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_review_shows_only_its_lines(self):
        html = (ROOT / "scripts/board.html").read_text()
        code = html[html.index("function because("):html.index("// The answers live")] + html[html.index("function piece("):html.index("// --- end your review")]
        patch = "@@ -1,9 +1,10 @@\n" + "".join(f" {n}\n" for n in range(1, 6)) + "-old\n+new\n+more\n" + "".join(f" {n}\n" for n in range(7, 11)) + "\\ No newline at end of file\n"
        run = "const [p, r] = JSON.parse(process.argv[1]); console.log(JSON.stringify([piece(p, 9, 9), piece(p, 1, 1), piece(p, 50, 60), because(r)]))"
        reasons = ["sensitive path: a/b.json (**/a/**)", "1890 changed lines, over the limit of 400", "criteria without an automated test: AC1, AC2", "mine"]
        r = subprocess.run(["node", "-e", code + run, "--", json.dumps([patch, reasons])], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stderr, "")
        near, top, none, why = json.loads(r.stdout)
        self.assertEqual(near.split("\n"), ["@@ -6 +6 @@", "-old", "+new", "+more", " 7", " 8", " 9", " 10"])
        self.assertEqual((top.split("\n"), none), (["@@ -1 +1 @@", " 1", " 2", " 3", " 4"], ""))
        self.assertEqual(why, ["1890 líneas cambiadas, sobre el límite de 400", "2 criterios sin test automático", "mine", "archivos delicados: a/b.json"])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_activity_by_round(self):
        html = (ROOT / "scripts/board.html").read_text()
        code = "const STATUS = { pending: 1, running: 1, done: 1, changes: 1, blocked: 1 };" + html[html.index("const askers ="):html.index("// --- end activity")]
        log = [(0, "intake", "created", ""), (0, "intake", "running", ""), (0, "intake", "branch", ""), (0, "intake", "blocked", "ask"), (0, "intake", "running", ""), (0, "intake", "done", ""),
               (0, "verify", "running", ""), (0, "verify", "check:mutate", "1/3 FAILED"), (0, "verify", "check:mutate", "2/3 FAILED"), (0, "verify", "changes", ""),
               (1, "build", "repair", "fix it"), (1, "security", "running", ""), (1, "review", "running", ""), (1, "security", "done", "")]
        events = [{"round": r, "stage": s, "kind": k, "text": t, "at": n} for n, (r, s, k, t) in enumerate(log, 1)]
        run = "console.log(JSON.stringify(rounds(JSON.parse(process.argv[1])).map(r => [r.n, r.at, r.end, r.rows.map(x => [x.stage, x.kind, x.text || '', x.started || 0, x.ended || 0, x.from ? x.from.map(p => p.stage).join() : x.check?.text || ''])])))"
        r = subprocess.run(["node", "-e", code + run, "--", json.dumps(events)], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stderr, "")
        self.assertEqual(json.loads(r.stdout), [
            [0, 1, 10, [["intake", "blocked", "ask", 2, 4, ""], ["intake", "done", "", 5, 6, ""], ["verify", "changes", "", 7, 10, "2/3 FAILED"]]],
            [1, 11, 14, [["build", "repair", "fix it", 0, 0, "verify"], ["security", "done", "", 12, 14, ""], ["review", "running", "", 13, 0, ""]]]])

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_pull_request_page(self):
        html = (ROOT / "scripts/board.html").read_text()
        code = html[html.index("const plain ="):html.index("const REVIEW =")] + html[html.index("function diff("):html.index("function drawPull(")]
        run = """
const el = (tag, p, ...kids) => tag === 'td' ? kids.join('') : tag === 'tr' ? kids.join('|') : tag === 'col' ? '' : kids.filter(Boolean).join('\\n').trim()
const thread = t => `<${t.id}>`
const file = { patch: '@@ -5,3 +5,3 @@ f\\n a\\n-b\\n+c\\n d\\n\\\\ No newline at end of file' }
const at = (id, line, side) => ({ id, line, side })
console.log(JSON.stringify([diff(file, [at('new', 6, 'RIGHT'), at('old', 6, 'LEFT'), at('far', 90, 'RIGHT'), at('gone', null, 'RIGHT')]).join('\\n'),
  diff({ patch: null }, [])[0], ...JSON.parse(process.argv[1]).map(plain)]))"""
        cases = {
            "<!-- x --><details><summary><strong>3 issues</strong></summary>\n- <picture><source><img alt=\"High\"></picture> a": "**3 issues**\n\n- **High**  a",
            "`<b>` &lt;T&gt; List<String> <script>x</script> \\[P3\\]": "`<b>` <T> List<String> <script>x</script> [P3]",
            "```\n<b>\n```": "```\n<b>\n```",
        }
        r = subprocess.run(["node", "-e", code + run, "--", json.dumps(list(cases))], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stderr, "")
        table, binary, *texts = json.loads(r.stdout)
        # Each thread under its line, on its side; what is no longer in the diff goes first.
        self.assertEqual(table.split("\n"), ["<far>", "<gone>", "@@ -5,3 +5,3 @@ f", "5|5| a", "6||-b", "<old>", "|6|+c", "<new>", "7|7| d"])
        self.assertIn("binario", binary)
        self.assertEqual(texts, list(cases.values()))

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
        (self.tmp / "home/board/board.html").write_text("old version")
        board("start")
        self.assertEqual(calls(), 2)
        self.assertNotEqual((self.tmp / "home/board/board.html").read_text(), "old version")
        self.assertEqual(board("stop"), "stopped")
        self.assertFalse(plist.exists())
        self.assertEqual(board("stop"), "not running")


if __name__ == "__main__":
    unittest.main()
