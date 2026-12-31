"""What a cleanup must be sure of, by itself or with `clean --run`: no commit is lost, the teardown is the accepted one and no other repo is testing."""
import fcntl
import json
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

import test_clean
from support.base import CLI
from test_clean import DOCS_PR, WEB_PR, CleanBase

COMMIT = "git -c user.name=t -c user.email=t@example.com -c commit.gpgsign=false commit -q --allow-empty -m mine"


class Commits(CleanBase):
    """In a run of konstruct, which nobody adopted."""

    def setUp(self):
        super().setUp()
        self.web, self.web_run, self.web_wt = self.repo_with_run("web", "WEB-1", WEB_PR)
        self.github(shop="MERGED")

    def last(self, wt):
        return self.git("log", "-1", "--format=%s", cwd=wt)

    def test_one_that_no_branch_keeps_stops_it(self):
        self.contract(self.repo, f"touch {self.tmp}/torn")
        self.git("checkout", "-q", "--detach", cwd=self.wt)
        self.git("commit", "-q", "--allow-empty", "-m", "mine", cwd=self.wt)
        for name, over in {"never delivered": {}, "delivered": {"delivered": self.git("rev-parse", "HEAD", cwd=self.wt)}}.items():
            with self.subTest(name):
                self.artifact("state.json", {**self.state, **over})
                self.assertStays("no branch keeps it")
                self.k("clean", refused="no branch keeps it")
                self.assertEqual((self.last(self.wt), (self.tmp / "torn").exists()), ("mine", False))

    def test_one_that_only_a_passing_ref_keeps_stops_it(self):
        """`git stash` and `git bisect` keep it until they end, and then nothing does."""
        for wt in self.wt, self.web_wt:
            self.git("checkout", "-q", "--detach", cwd=wt)
            self.git("commit", "-q", "--allow-empty", "-m", "mine", cwd=wt)
        (self.wt / "calc.py").write_text("more\n")
        self.git("stash", "-q", cwd=self.wt)
        self.git("bisect", "start", cwd=self.web)  # in the main checkout, which stays
        self.git("bisect", "bad", self.git("rev-parse", "HEAD", cwd=self.web_wt), cwd=self.web)
        self.github(shop="MERGED", web="MERGED")
        started = self.begin()
        for name, run, wt in ("stash", self.run_dir, self.wt), ("bisect", self.web_run, self.web_wt):
            with self.subTest(name):
                self.assertTrue(wt.exists(), "the worktree is gone")
                self.assertIn("no branch keeps it", self.why(started, wt) or "it does not say why it stays")
                self.run_dir = run
                self.k("clean", refused="no branch keeps it")
                self.assertEqual(self.last(wt), "mine")

    def test_the_way_out_of_one_that_no_branch_keeps(self):
        self.git("checkout", "-q", "--detach", cwd=self.wt)
        self.git("commit", "-q", "--allow-empty", "-m", "mine", cwd=self.wt)
        self.assertIn("git switch -c", self.k("clean", refused="no branch keeps it")["refused"], "it does not say how to go on")
        self.git("switch", "-qc", "keep", cwd=self.wt)
        self.k("clean")
        self.assertEqual((self.wt.exists(), self.git("log", "-1", "--format=%s", "keep")), (False, "mine"))

    def test_one_made_while_the_teardown_runs_stops_it(self):
        for repo, wt in (self.repo, self.wt), (self.web, self.web_wt):
            self.contract(repo, COMMIT)
            self.git("checkout", "-q", "--detach", cwd=wt)
        exists, by_itself = self.sweep()
        self.assertTrue(exists, "the worktree is gone")
        self.run_dir = self.web_run
        by_hand = self.k("clean", refused="no branch keeps it")["refused"]
        for why in by_itself or "", by_hand:
            self.assertIn("no branch keeps it", why)
            self.assertIn("teardown already ran", why)
            self.assertSaysItIsNotSound(why)
        self.assertEqual((self.last(self.wt), self.last(self.web_wt)), ("mine", "mine"))

    def test_the_ones_of_its_branch_do_not_stop_it(self):
        """Merged with a squash: only the branch of the run has them."""
        for wt in self.wt, self.web_wt:
            self.git("commit", "-q", "--allow-empty", "-m", "mine", cwd=wt)
        self.assertEqual(self.sweep(), (False, None))
        self.run_dir = self.web_run
        self.k("clean")
        self.assertFalse(self.web_wt.exists())
        self.assertEqual([self.git("log", "-1", "--format=%s", f"feat/{name}", cwd=repo) for name, repo in (("fee", self.repo), ("web", self.web))], ["mine", "mine"])

    def test_one_that_a_tag_or_the_remote_keeps_does_not_stop_it(self):
        self.add_origin()
        for wt in self.wt, self.web_wt:
            self.git("checkout", "-q", "--detach", cwd=wt)
            self.git("commit", "-q", "--allow-empty", "-m", "mine", cwd=wt)
        self.git("push", "-q", "origin", "HEAD:refs/heads/mine", cwd=self.wt)
        self.git("tag", "mine", cwd=self.web_wt)
        self.assertEqual(self.sweep(), (False, None))
        self.run_dir = self.web_run
        self.k("clean")
        self.assertFalse(self.web_wt.exists())

    def test_a_run_that_just_began_goes(self):
        """It has no branch yet and nothing of its own, also if its base was rewritten since."""
        self.contract(self.repo)
        self.enter(self.begin())
        self.git("commit", "-q", "--amend", "--allow-empty", "-m", "rewritten")
        self.k("clean")
        self.assertFalse(self.wt.exists())


class Teardowns(CleanBase):
    """Each one writes in `ran` where it comes from."""

    def says(self, *words):
        return f"echo {'-'.join(words)} >> {self.tmp}/ran"

    def ran(self):
        path = self.tmp / "ran"
        return path.read_text().split() if path.exists() else []

    def merged(self, *urls):
        (self.tmp / "gh-says").write_text(json.dumps(dict.fromkeys(urls, "MERGED")))

    def snapshot(self, run, **repo):
        """What the run kept when it began: its own teardown, which never counts, and these keys of `repo`."""
        state = json.loads((run / "state.json").read_text())
        state["config"]["worktree"]["teardown"] = self.says("snapshot")
        state["config"]["repo"].update(repo)
        (run / "state.json").write_text(json.dumps(state))

    def repo_keys(self, **over):
        return {"repo": {**self.config["repo"], **over}}

    def switch_to_theirs(self, repo, /, **over):
        """The main checkout is in the branch of somebody else's pull request, which changes the contract."""
        self.git("switch", "-qc", "theirs", cwd=repo)
        self.contract(repo, self.says("theirs", repo.name), **over)

    def switch_to_a_lookalike(self, repo, path):
        """The main checkout of a local repo is in the commit of somebody else that brings a contract with this name."""
        theirs = self.tmp / "theirs.json"
        theirs.write_text(json.dumps({**self.config, **self.repo_keys(local_only=[".konstruct"]), "worktree": {"teardown": self.says("theirs", repo.name)}}))
        blob = self.git("hash-object", "-w", str(theirs), cwd=repo)
        self.git("-c", "core.precomposeunicode=false", "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", cwd=repo)
        commit = self.git("commit-tree", self.git("write-tree", cwd=repo), "-p", "main", "-m", "theirs", cwd=repo)
        self.git("reset", "-q", cwd=repo)
        if not path.startswith(".konstruct/"):  # git only replaces the local file without a word when its folder has the same name
            shutil.rmtree(repo / ".konstruct")
        self.git("switch", "-q", "--detach", commit, cwd=repo)

    def untrack(self, repo):
        """The default branch has no contract, and the file stays in the checkout."""
        self.git("rm", "-q", "--cached", ".konstruct/config.json", cwd=repo)
        self.git("commit", "-qm", "no contract", cwd=repo)

    def write_local(self, repo, teardown):
        """The contract of a repo that keeps it out of git, as init leaves it."""
        config = {**self.config, **self.repo_keys(local_only=[".konstruct"]), "worktree": {**self.config["worktree"], "teardown": teardown}}
        (repo / ".konstruct").mkdir(exist_ok=True)
        (repo / ".konstruct/config.json").write_text(json.dumps(config))
        self.k("config", "--repo", repo)

    def local_repo(self, name, pr=WEB_PR):
        """A repo with `.konstruct` in `repo.local_only`, and its delivered run."""
        repo, run, wt = self.repo_with_run(name, f"{name.upper()}-1", pr)
        self.untrack(repo)
        self.write_local(repo, self.says("local", name))
        self.snapshot(run, local_only=[".konstruct"])
        return repo, run, wt

    def clean(self, run, **kwargs):
        self.run_dir = run
        return self.k("clean", **kwargs)

    # --- another branch in the main checkout

    def test_the_one_of_the_branch_that_is_checked_out_does_not_run(self):
        web, web_run, web_wt = self.repo_with_run("web", "WEB-1", WEB_PR)
        for repo in self.repo, web:
            self.contract(repo, self.says("main", repo.name))
            self.switch_to_theirs(repo)
        self.github(shop="MERGED")
        self.assertEqual(self.sweep(), (False, None))
        self.clean(web_run)
        self.assertFalse(web_wt.exists())
        self.assertEqual(self.ran(), ["main-shop", "main-web"], "it ran a teardown that nobody accepted")

    def test_that_branch_does_not_choose_where_the_contract_is(self):
        def says_it_is_local(repo, run):
            self.switch_to_theirs(repo, **self.repo_keys(local_only=[".konstruct"]))

        def was_local_when_the_run_began(repo, run):
            says_it_is_local(repo, run)
            self.snapshot(run, local_only=[".konstruct"])

        def says_it_is_the_default(repo, run):
            self.switch_to_theirs(repo, **self.repo_keys(default_branch="theirs"))

        def has_a_tag_called_main(repo, run):
            self.switch_to_theirs(repo)
            self.git("tag", "main", cwd=repo)

        def was_not_committed(repo, run):
            config = json.loads((repo / ".konstruct/config.json").read_text())
            config["worktree"]["teardown"] = self.says("uncommitted")
            (repo / ".konstruct/config.json").write_text(json.dumps(config))

        for n, change in enumerate((says_it_is_local, was_local_when_the_run_began, says_it_is_the_default, has_a_tag_called_main, was_not_committed)):
            with self.subTest(change.__name__):
                repo, run, wt = self.repo_with_run(f"web{n}", f"WEB-{n}", WEB_PR)
                self.contract(repo, self.says("main", repo.name))
                change(repo, run)
                (self.tmp / "ran").unlink(missing_ok=True)
                self.clean(run)
                self.assertEqual((self.ran(), wt.exists()), ([f"main-web{n}"], False), "it ran a teardown that nobody accepted")

    def test_a_branch_that_brings_the_contract_of_a_local_repo_does_not_run(self):
        """Git replaces an ignored file without a word when it changes branch: what is there now is not the local one."""
        repo, run, wt = self.local_repo("web")
        self.switch_to_theirs(repo, **self.repo_keys(local_only=[".konstruct"]))
        self.merged(WEB_PR)
        why = self.why(self.begin(), wt)
        self.assertEqual((self.ran(), wt.exists()), ([], True), "it ran a teardown that nobody accepted")
        for reason in why or "it does not say why it stays", self.clean(run, refused="config.json")["refused"]:
            self.assertIn(".konstruct/config.json", reason)
        self.assertEqual((self.ran(), wt.exists()), ([], True), "it ran a teardown that nobody accepted")

    def test_a_file_that_this_disk_opens_as_the_local_contract_does_not_run(self):
        """For git they are other files, and for Linux too: there, only the local one may run. macOS opens each of them as `.konstruct/config.json`."""
        paths = (".konstruct/config.j\u017fon", ".konstruct/con\ufb01g.json", ".Konstruct/config.json", ".\u212aonstruct/config.json", ".kon\ufb06ruct/config.json")
        found = {}
        for n, path in enumerate(paths):
            name, pr = f"web{n}", f"https://github.com/acme/web{n}/pull/1"
            repo, _, found[name, path] = self.local_repo(name, pr)
            self.switch_to_a_lookalike(repo, path)
        self.merged(*(f"https://github.com/acme/{name}/pull/1" for name, _ in found))
        started = self.begin()
        for (name, path), wt in found.items():
            with self.subTest(ascii(path)):
                self.assertNotIn(f"theirs-{name}", self.ran(), "it ran a teardown that nobody accepted")
                self.assertEqual(wt.exists(), f"local-{name}" not in self.ran(), "the worktree is gone without its teardown")
                if wt.exists():
                    self.assertIn(".konstruct/config.json", self.why(started, wt) or "it does not say why it stays")

    def test_the_language_of_the_terminal_does_not_hide_that_file(self):
        """The disk of macOS has its names in UTF-8, whatever the terminal says. In Linux it is another file: only the local one may run."""
        repo, _, wt = self.local_repo("web")
        self.switch_to_a_lookalike(repo, ".konstruct/config.j\u017fon")
        self.merged(WEB_PR)
        self.env.update(LC_ALL="en_US.ISO8859-1", PYTHONUTF8="0")  # since 3.15 Python only listens to the terminal with that 0
        started = self.begin()
        self.assertNotIn("theirs-web", self.ran(), "it ran a teardown that nobody accepted")
        self.assertEqual(wt.exists(), "local-web" not in self.ran(), "the worktree is gone without its teardown")
        if wt.exists():
            self.assertIn(".konstruct/config.json", self.why(started, wt) or "it does not say why it stays")

    # --- the one that counts

    def test_a_broken_one_is_fixed_in_the_default_branch(self):
        """Of the remote, as it was fetched: a main checkout that nobody updated still has the broken one."""
        mate = self.add_origin()
        self.contract(self.repo, "echo no server; exit 3")
        self.git("push", "-q", "origin", "main")
        started = self.begin("--ticket", "OLD-1")
        run, wt = Path(started["run"]), Path(started["state"]["worktree"])
        self.deliver(run, WEB_PR)
        self.clean(run, refused="no server")
        self.git("pull", "-q", "origin", "main", cwd=mate)
        self.contract(mate, self.says("fixed"))
        self.git("push", "-q", "origin", "main", cwd=mate)
        self.clean(run, refused="no server")  # merged there, and not fetched yet
        self.git("fetch", "-q", "origin")
        self.clean(run)
        self.assertEqual((self.ran(), wt.exists()), (["fixed"], False))

    def test_a_local_contract_counts_as_it_is_now(self):
        web, _, web_wt = self.local_repo("web")
        docs, docs_run, docs_wt = self.local_repo("docs", DOCS_PR)
        self.git("switch", "-qc", "other", cwd=docs)  # the file is not of any branch
        blob = self.git("rev-parse", "HEAD:calc.py", cwd=docs)
        self.git("update-index", "--add", "--cacheinfo", b"100644," + blob.encode() + b",a\xf1o.txt", cwd=docs)  # an old name that is not UTF-8
        self.merged(WEB_PR)
        self.assertEqual(self.begin()["not_cleaned"], [])
        self.clean(docs_run)
        self.assertEqual((self.ran(), web_wt.exists(), docs_wt.exists()), (["local-web", "local-docs"], False, False))

    # --- none can be read

    def unreadable(self):
        """{name: (run, worktree, words of the reason)} of a repo for each way of having no contract to trust. All have a teardown in their checkout or in their run."""
        found = {}

        def one(name, *words):
            repo, run, wt = self.repo_with_run(name, f"{name.upper()}-1", f"https://github.com/acme/{name}/pull/1")
            self.contract(repo, self.says("main", name))
            self.snapshot(run)
            found[name] = run, wt, words
            return repo, run

        for name, text in {"cut": "{", "empty": "{}", "list": "[]", "flat": '{"worktree": "x"}', "odd": '{"worktree": {"teardown": ["x"]}}'}.items():
            repo, _ = one(name, ".konstruct/config.json", "main")
            (repo / ".konstruct/config.json").write_text(text)
            self.accept(repo)

        repo, _ = one("missing", ".konstruct/config.json")  # git lost the file, or cannot bring it now
        blob = self.git("rev-parse", "main:.konstruct/config.json", cwd=repo)
        (repo / ".git/objects" / blob[:2] / blob[2:]).unlink()

        by_hand = "git worktree remove"  # the only way out if the branch has another name now
        repo, run = one("unfetched", "origin/main", by_hand)  # a clone of one branch, which is not the default one
        self.contract(repo, self.says("main", "unfetched"), **self.repo_keys(remote="origin"))
        self.snapshot(run, remote="origin")
        self.git("config", "remote.origin.fetch", "+refs/heads/dev:refs/remotes/origin/dev", cwd=repo)
        self.git("update-ref", "-d", "refs/remotes/origin/main", cwd=repo)

        repo, _ = one("renamed", "main", by_hand)  # without a remote
        self.git("branch", "-m", "main", "trunk", cwd=repo)

        repo, _ = one("nowhere", ".konstruct/config.json", "main", "local_only")  # and the reason says how to go on
        self.untrack(repo)

        name = "lost"
        repo, run, wt = self.local_repo(name, f"https://github.com/acme/{name}/pull/1")
        (repo / ".konstruct/config.json").unlink()
        found[name] = run, wt, (".konstruct/config.json",)
        return found

    def test_without_a_contract_to_trust_none_runs_and_the_worktree_stays(self):
        found = self.unreadable()
        self.merged(*(f"https://github.com/acme/{name}/pull/1" for name in found))
        started = self.begin()
        self.assertEqual((started["mode"], self.ran()), ("new", []), "it ran a teardown that it could not trust")
        for name, (run, wt, words) in found.items():
            with self.subTest(name):
                self.assertTrue(wt.exists(), "the worktree is gone")
                for why in self.why(started, wt) or "it does not say why it stays", self.clean(run, refused=words[0])["refused"]:
                    for word in words:
                        self.assertIn(word, why)
                    self.assertNotIn("database may be gone", why)  # its teardown did not run
                self.assertEqual((self.ran(), wt.exists()), ([], True))

    def test_the_way_out_of_a_contract_that_is_nowhere(self):
        """Declared local after the run was delivered, which is what the reason asks for."""
        repo, run, wt = self.repo_with_run("web", "WEB-1", WEB_PR)
        self.contract(repo, self.says("undeclared"))
        self.untrack(repo)
        self.clean(run, refused="local_only")
        self.write_local(repo, self.says("local"))
        self.clean(run)
        self.assertEqual((self.ran(), wt.exists()), (["local"], False))


class ByHand(CleanBase):
    """`clean --run` with the other repos of the ticket."""
    adopt = test_clean.Goes.adopt

    def busy(self, state, name=".check.lock"):
        """A check of that run is under way, or its browser test."""
        lock = open(state.with_name(name), "w")
        self.addCleanup(lock.close)
        fcntl.flock(lock, fcntl.LOCK_EX)
        return lock

    def cli(self, *args):
        """A command for a teardown: another session does it meanwhile, and its answer is kept."""
        return f"{sys.executable} {CLI} {' '.join(map(str, args))}"

    def test_a_check_of_another_repo_stops_it(self):
        self.contract(self.repo, f"touch {self.tmp}/torn")
        for over in {"status": "done"}, {"status": "running"}, {"ticket": "PR-9", "adopted": True, "url": self.state["url"], "pr": "https://github.com/acme/storefront/pull/9"}:
            storefront = self.other_run("storefront", **over)
            for name in ".check.lock", ".qa.lock":
                with self.subTest(name, **over), self.busy(storefront, name):
                    self.k("clean", refused="storefront")
                    self.assertEqual((self.wt.exists(), (self.tmp / "torn").exists()), (True, False))
        self.k("clean")  # nobody tests now
        self.assertFalse(self.wt.exists())

    def test_no_check_of_another_repo_begins_until_it_ends(self):
        storefront = self.other_run("storefront", stages={"spec": {"status": "running"}, "qa": {"status": "running"}, "intake": {"status": "done"}, "approve": {"status": "pending"}}).parent
        self.contract(self.repo, "; ".join(f"{self.cli('check', kind, '--run', storefront)} > {self.tmp}/{kind}" for kind in ("red", "qa")) + "; true")
        self.k("clean")
        self.assertFalse(self.wt.exists())
        for kind in "red", "qa":
            self.assertIn("still running", json.loads((self.tmp / kind).read_text())["refused"], f"check {kind} began while the worktree went")

    def test_a_run_that_was_born_meanwhile_and_is_testing_stops_it(self):
        state = self.other_run("storefront")
        state.rename(self.tmp / "born")
        self.contract(self.repo, f"cp {self.tmp}/born {state}")
        with self.busy(state):
            why = self.k("clean", refused="storefront")["refused"]
        self.assertTrue(self.wt.exists(), "the worktree is gone")
        self.assertIn("teardown already ran", why)
        self.assertSaysItIsNotSound(why)

    def restarted(self, status, left):
        """The teardown restarts the run of the other repo, as `start --restart` does: the old one moves with its locks, and a new one takes its folder.
        `status` is the one it had, and `left` the one it is left with. Returns the state.json of the new one, before it moves."""
        old, new = self.other_run("storefront", status=status).parent, self.tmp / "restarted"
        state = json.loads((old / "state.json").read_text())
        new.mkdir()
        (new / "state.json").write_text(json.dumps({**state, "status": "running", "created": "2030-01-01T00:00:00+00:00"}))
        (self.tmp / "left").write_text(json.dumps({**state, "status": left}))
        self.contract(self.repo, f"cp {self.tmp}/left {old}/state.json && mv {old} {old}.1893456000 && mv {new} {old}")
        return new / "state.json"

    def test_a_run_that_was_restarted_meanwhile_and_is_testing_stops_it(self):
        with self.busy(self.restarted("running", "abandoned")):
            why = self.k("clean", refused="storefront")["refused"]
        self.assertTrue(self.wt.exists(), "the worktree is gone")
        self.assertIn("teardown already ran", why)
        self.assertSaysItIsNotSound(why)

    def test_a_run_that_was_restarted_meanwhile_and_tests_nothing_does_not_stop_it(self):
        self.restarted("done", "done")  # delivered, and somebody starts the ticket over
        self.k("clean")
        self.assertFalse(self.wt.exists())

    def test_it_never_waits(self):
        """Two sessions, each with the worktree of a repo of the ticket: if one waited for the other, neither would end."""
        storefront, run, wt = self.repo_with_run("storefront", "SHOP-1", WEB_PR)
        with self.busy(run / "state.json"):
            began = time.monotonic()
            self.k("clean", refused="storefront")
            self.assertLess(time.monotonic() - began, 10, "it waited for the check to end")
        self.contract(self.repo, f"{self.cli('clean', '--run', run)} > {self.tmp}/answer; true")
        self.k("clean")
        self.assertIn("still running", json.loads((self.tmp / "answer").read_text()).get("refused", "it was deleted"))
        self.assertEqual((self.wt.exists(), wt.exists()), (False, True))
        self.run_dir = run
        self.k("clean")
        self.assertFalse(wt.exists())

    def test_the_pull_request_with_its_number_in_another_repo_does_not_stop_it(self):
        self.adopt()
        api = "https://github.com/acme/api/pull/7"
        state = self.other_run("api", url=api, pr=api)
        with self.busy(state), self.busy(state, ".qa.lock"):
            self.k("clean")
        self.assertFalse(self.wt.exists())

    def test_it_is_not_another_repo_for_itself(self):
        """However the path of its run is written, or its own locks would stop it."""
        _, web_run, web_wt = self.repo_with_run("web", "WEB-1", WEB_PR)
        _, docs_run, docs_wt = self.repo_with_run("docs", "DOCS-1", DOCS_PR)
        (self.tmp / "link").symlink_to(web_run.parent)
        (self.tmp / "home-link").symlink_to(self.tmp / "home")
        for wt, cwd, run, home in (self.wt, self.run_dir, ".", "home"), (web_wt, self.tmp, "link/WEB-1", "home"), (docs_wt, self.tmp, str(docs_run), "home-link"):
            with self.subTest(run, home=home):
                r = subprocess.run([sys.executable, str(CLI), "clean", "--run", run], cwd=cwd, env={**self.env, "KONSTRUCT_HOME": str(self.tmp / home)}, capture_output=True, text=True, timeout=120)
                self.assertEqual((json.loads(r.stdout).get("removed"), wt.exists()), (str(wt), False), r.stdout)

    def test_a_run_of_its_ticket_that_tests_nothing_only_stops_the_automatic_one(self):
        self.github(shop="MERGED")
        for status in "running", "blocked":
            with self.subTest(status):
                self.other_run("storefront", status=status)
                self.assertStays("storefront")
        self.k("clean")
        self.assertFalse(self.wt.exists())


if __name__ == "__main__":
    unittest.main()
