"""The browser stage, with a fake browser (support/fake_playwright.py); the real one is `qa.config.js` and `qa.js`."""
import json
import shutil
import subprocess
import sys
import unittest

from support.base import AC1, ROOT, Base

SERVER = f"{sys.executable} -m http.server --bind 127.0.0.1"


def check(title, body="passes", tag="'@together'"):
    """One test of checks.js. What its body says is what the fake browser does."""
    return f"test('{title}', {{ tag: {tag} }}, {body})\n"


class QaBase(Base):
    def setUp(self):
        super().setUp()
        self.config["qa"] = {"enabled": True, "services": [{"name": "web", "run": f"{SERVER} {{web}}", "url": "http://localhost:{web}/calc.py"}]}
        self.save_config()

    def to_qa(self, *more_criteria, browser=True):
        """QA under way, with the two reviews also open."""
        self.to_review(browser=browser)
        out = self.k("stage", "qa", "start")
        if more_criteria:
            self.criteria(*({**AC1, "browser": True, "id": i} for i in ("AC1", *more_criteria)))
        return out

    def checks(self, *tests):
        (self.run_dir / "qa").mkdir(exist_ok=True)
        (self.run_dir / "qa/checks.js").write_text("".join(tests))

    def qa(self, *only, refused=None):
        return self.k("check", "qa", *(("--only", *only) if only else ()), refused=refused)

    def approve_qa(self):
        self.artifact("qa.md")
        self.k("stage", "qa", "done", "--verdict", "approved")

    def deliver(self):
        self.approve_reviews()
        self.start_approve()
        self.commit()

    def browsed(self):
        return (self.tmp / "browsed").read_text().splitlines()


class Verdict(QaBase):
    def test_a_failure_goes_back_to_the_spec(self):
        self.to_qa()
        self.qa(refused="checks.js")
        self.checks("test('AC2: other', passes)")
        self.qa(refused="AC1")
        self.checks(check("AC1: the fee shows", "fails"))
        out = self.qa()
        self.assertEqual((out["ok"], out["failed"][0]["criterion"], out["services"][0]["repo"]), (False, "the fee shows", "shop"))
        self.assertTrue(out["failed"][0]["why"].startswith("def fee"))  # without the terminal's colors
        self.assertIn("return x * 10", out["failed"][0]["why"])  # the code of the worktree, not of the checkout
        self.artifact("qa.md")
        self.k("stage", "qa", "done", "--verdict", "approved", refused="did not pass")
        self.k("stage", "qa", "done", "--verdict", "changes")
        self.k("stage", "approve", "start", refused="qa done first")
        self.repair(reason="AC1 fails in the browser", refused="still running")  # the findings of the three go together
        self.approve_reviews()
        self.assertEqual(self.repair(reason="AC1 fails in the browser")["next"], "spec")
        self.assertEqual({n: x["status"] for n, x in self.k("show")["stages"].items() if x["status"] != "done"},
                         dict.fromkeys(("spec", "build", "security", "review", "qa", "approve"), "pending"))

    def test_a_proven_criterion_leaves_its_video(self):
        self.to_qa()
        self.checks(check("AC1: the fee shows"))
        self.assertTrue(self.qa()["ok"])
        self.approve_qa()
        self.deliver()
        self.assertEqual(self.k("risk")["reasons"], [])
        self.assertTrue((self.run_dir / "qa/AC1.webm").exists())

    def test_manual_needs_a_person(self):
        self.to_qa()
        (self.run_dir / "qa").mkdir()
        (self.run_dir / "qa/manual.json").write_text('{"AC1": "needs a real phone"}')
        self.assertEqual(self.qa()["services"], [])  # nothing to open
        self.approve_qa()
        self.assertIn("could not prove: AC1", self.k("risk")["reasons"][0])

    def test_app_that_does_not_come_up_needs_a_person(self):
        self.config["qa"]["services"][0]["run"] = "echo no database; exit 1"
        self.save_config()
        self.to_qa()
        self.checks(check("AC1: the fee shows"))
        self.assertIn("no database", self.qa()["down"])
        self.approve_qa()
        self.deliver()
        self.finish("safe", refused="QA could not open the app")

    def test_only_for_what_shows_on_a_screen(self):
        self.assertEqual(self.to_qa(browser=False)["status"], "done")
        self.deliver()
        self.finish("safe")

    def test_spec_says_what_shows(self):
        self.intake()
        self.k("stage", "spec", "start")
        self.criteria(AC1)
        self.k("check", "red", refused="needs `browser`")

    def test_other_repos_have_no_qa(self):
        self.config["qa"] = {"enabled": False}
        self.save_config()
        self.start()
        self.k("stage", "qa", "start", refused="no qa stage")


class Checks(QaBase):
    """Which tests of checks.js count, and as what."""

    def test_a_test_that_does_not_run_proves_nothing(self):
        self.to_qa()
        for body, why in (("skips", "ended as skipped"), ("stranger", "import test and expect from 'qa'"), ("vanishes", "did not run")):
            self.checks(check("AC1: the fee shows", body))
            self.assertIn(why, self.qa()["failed"][0]["why"])

    def test_each_criterion_has_one_test(self):
        self.to_qa()
        self.checks("// " + check("AC1: the fee shows"))
        self.qa(refused="no test in checks.js")
        self.checks(check("AC1: the fee shows") * 2)
        self.qa(refused="more than one test")
        self.playwright.unlink()
        self.qa(refused="npm install")

    def test_each_test_says_if_it_can_run_next_to_others(self):
        self.to_qa("AC2")
        together = check("AC2: b")
        for first, second in (("test('AC1: a', passes)\n", check("AC2: b", tag="'@alone'")),
                              ("test('AC1: a', () => {\n  // tag: '@alone'\n  passes })\n", check("AC2: b", tag="['@slow', '@alone']")),  # Playwright does not read it there
                              ("test('AC1: a', { /* tag: '@alone' */ }, passes)\n", together),
                              (check("AC1: a", tag="['@alone', '@together']"), together)):
            self.checks(first, second)
            self.qa(refused="tag AC1, as in")
        self.assertFalse((self.tmp / "browsed").exists())  # refused before running any

    def test_a_wrong_tag_never_fails_a_criterion(self):
        self.to_qa("AC2")
        self.checks(check("AC1: the fee shows"), check("AC2: b", "crowded"))
        out = self.qa()
        self.assertEqual((out["ok"], out["only_alone"]), (True, ["AC2"]))
        self.checks(check("AC1: the fee shows"), check("AC2: b", "crowded"))
        self.assertFalse(self.qa("AC2")["ok"])  # it was already by itself: no second chance

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_only_calling_expect_counts(self):
        fake = self.tmp / "node_modules/@playwright/test"
        fake.mkdir(parents=True)
        (fake / "index.js").write_text("""
const make = () => Object.assign(() => {}, { soft() {}, poll() {}, configure: make, extend: make })
module.exports = { expect: make(), test: { extend: (fixtures) => fixtures.proof[0] } }""")
        (self.tmp / "count.js").write_text("""
const { test: proof, expect } = require(process.argv[2])
const { soft, poll } = expect, slow = expect.configure({})
const page = { url: () => '', waitForTimeout() {}, screenshot() {} }
const proves = (body) => proof({ page }, body, { annotations: [], attachments: [], outputPath: () => '', status: 'passed' }).then(() => true, () => false)
const calls = [() => expect(1), () => soft(1), () => poll(1), () => slow(1), () => slow.soft(1)]
const mentions = [() => expect.soft, () => expect.poll, () => {}]
;(async () => {
  const out = []
  for (const body of [...calls, ...mentions]) out.push(await proves(async () => { body() }))
  console.log(JSON.stringify(out))
})()""")
        r = subprocess.run(["node", self.tmp / "count.js", ROOT / "scripts/qa.js"], env={**self.env, "NODE_PATH": str(self.tmp / "node_modules")}, capture_output=True, text=True)
        self.assertEqual((r.stderr, json.loads(r.stdout or "[]")), ("", [True] * 5 + [False] * 3))


class Only(QaBase):
    """`--only`: again what failed, while the rest was proven with this same code."""

    def with_api(self):
        api = self.other_repo("api")
        self.config["qa"]["services"].insert(0, {"name": "api", "repo": "../api", "run": f"{SERVER} {{api}}", "url": "http://localhost:{api}"})
        self.save_config()
        return api

    def test_runs_again_only_what_failed(self):
        self.to_qa("AC11", "AC2")
        first = check("AC1: the fee shows before AC11: b")  # to mention a criterion is not to be its test
        last = check("AC2: c", tag="'@alone'")
        self.checks(first, check("AC11: b", "fails"), last)
        self.qa("AC11", refused="without --only")
        self.assertEqual(self.qa()["passed"], 2)
        self.assertEqual(self.browsed(), ["AC1", "AC11", "AC11 alone", "AC2 alone"])
        self.checks(first, check("AC11: b"), last)
        self.qa("AC9", refused="no test for AC9")
        out = self.qa("AC11")
        self.assertEqual((out["ok"], out["passed"], out["total"]), (True, 3, 3))
        self.assertEqual(self.browsed()[4:], ["AC11"])
        self.assertTrue(all((self.run_dir / f"qa/{i}.webm").exists() for i in ("AC1", "AC11", "AC2")))
        (self.wt / "calc.py").write_text("def fee(x):\n    return x * 11\n")
        self.qa("AC11", refused="without --only")  # the others were proven with other code

    def test_not_after_the_app_changes_the_code(self):
        self.config["qa"]["services"][0]["run"] = f"echo > made_by_the_app; {SERVER} {{web}}"
        self.save_config()
        self.to_qa("AC2")
        self.checks(check("AC1: a"), check("AC2: b"))
        self.assertIn("tree_changed", self.qa())
        self.qa("AC2", refused="without --only")  # AC1 was proven before the app wrote its file
        self.assertTrue(self.qa()["ok"])
        self.assertTrue(self.qa("AC2")["ok"])

    def test_not_after_a_change_in_another_repo(self):
        api = self.with_api()
        self.to_qa("AC2")
        self.checks(check("AC1: a"), check("AC2: b"))
        self.assertTrue(self.qa()["ok"])
        (api / "schema.graphql").write_text("type Query { a: String }\n")
        self.qa("AC2", refused="without --only")

    def test_not_after_an_edit_while_it_runs(self):
        api = self.with_api()
        self.to_qa("AC2")
        self.checks(check("AC1: a"), check("AC2: b"))
        self.assertTrue(self.qa()["ok"])
        self.checks(check("AC1: a"), check("AC2: b", f"passes) // runs and edits {api}/schema.graphql\n"))
        out = self.qa("AC2")
        self.assertEqual((out["ok"], "../api" in out["tree_changed"]), (False, True))  # AC1 was proven with the code before that edit
        self.qa("AC2", refused="without --only")
        self.assertTrue(self.qa()["ok"])
        self.checks(check("AC1: a"), check("AC2: b", f"passes) // lists and edits {self.wt}/calc.py\n"))
        self.assertIn("this repo", self.qa("AC2")["tree_changed"])  # an edit right after it starts


if __name__ == "__main__":
    unittest.main()
