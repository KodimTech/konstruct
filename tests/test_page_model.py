"""The parts of the page that only turn data into other data: text, patches, rounds and stored answers."""
import unittest

from support.page import PageBase


class Text(PageBase):
    MARKDOWN = {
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
    HTML = {
        "<!-- x --><details><summary><strong>3 issues</strong></summary>\n- <picture><source><img alt=\"High\"></picture> a": "**3 issues**\n\n- **High**  a",
        "`<b>` &lt;T&gt; List<String> <script>x</script> \\[P3\\]": "`<b>` <T> List<String> <script>x</script> [P3]",
        "```\n<b>\n```": "```\n<b>\n```",
    }

    def test_markdown(self):
        shown = self.js("const { markdown } = await import('./lib/markdown.js'); answer(args[0].map(x => htmlOf(markdown(x))))", list(self.MARKDOWN))
        for (source, want), got in zip(self.MARKDOWN.items(), shown, strict=True):
            with self.subTest(source):
                self.assertEqual(got, want)

    def test_the_html_of_comments_is_read_as_markdown(self):
        self.assertEqual(self.js("const { withoutHtml } = await import('./lib/markdown.js'); answer(args[0].map(withoutHtml))", list(self.HTML)), list(self.HTML.values()))

    def test_a_review_shows_only_its_lines(self):
        patch = "@@ -1,9 +1,10 @@\n" + "".join(f" {n}\n" for n in range(1, 6)) + "-old\n+new\n+more\n" + "".join(f" {n}\n" for n in range(7, 11)) + "\\ No newline at end of file\n"
        near, top, none = self.js("const { excerpt } = await import('./lib/patch.js'); answer(args[1].map(([from, to]) => excerpt(args[0], from, to)))", patch, [[9, 9], [1, 1], [50, 60]])
        self.assertEqual(near.split("\n"), ["@@ -6 +6 @@", "-old", "+new", "+more", " 7", " 8", " 9", " 10"])
        self.assertEqual((top.split("\n"), none), (["@@ -1 +1 @@", " 1", " 2", " 3", " 4"], ""))

    def test_reasons_in_words(self):
        reasons = ["sensitive path: a/b.json (**/a/**)", "1890 changed lines, over the limit of 400", "criteria without an automated test: AC1, AC2", "mine"]
        self.assertEqual(self.js("const { reasonsInWords } = await import('./model/reasons.js'); answer(reasonsInWords(args[0]))", reasons),
                         ["1890 líneas cambiadas, sobre el límite de 400", "2 criterios sin test automático", "mine", "archivos delicados: a/b.json"])


def events(log):
    """Events one second apart, from (round, stage, kind, text)."""
    return [{"round": r, "stage": s, "kind": k, "text": t, "at": at} for at, (r, s, k, t) in enumerate(log, 1)]


class Rounds(PageBase):
    def test_activity_by_round(self):
        log = [(0, "intake", "created", ""), (0, "intake", "running", ""), (0, "intake", "branch", ""), (0, "intake", "blocked", "ask"), (0, "intake", "running", ""), (0, "intake", "done", ""),
               (0, "verify", "running", ""), (0, "verify", "check:mutate", "1/3 FAILED"), (0, "verify", "check:mutate", "2/3 FAILED"), (0, "verify", "changes", ""),
               (1, "build", "repair", "fix it"), (1, "security", "running", ""), (1, "review", "running", ""), (1, "security", "done", "")]
        rounds = self.js("""
const { roundsOf } = await import('./model/rounds.js')
const cells = row => [row.stage, row.kind, row.text || '', row.started || 0, row.ended || 0, row.from ? row.from.map(x => x.stage).join() : row.check?.text || '']
answer(roundsOf(args[0]).map(round => [round.number, round.at, round.end, round.rows.map(cells)]))""", events(log))
        self.assertEqual(rounds, [
            [0, 1, 10, [["intake", "blocked", "ask", 2, 4, ""], ["intake", "done", "", 5, 6, ""], ["verify", "changes", "", 7, 10, "2/3 FAILED"]]],
            [1, 11, 14, [["build", "repair", "fix it", 0, 0, "verify"], ["security", "done", "", 12, 14, ""], ["review", "running", "", 13, 0, ""]]]])

    def test_who_asked_for_each_and_the_deliveries_they_make(self):
        """Only people start another delivery."""
        ends = lambda n, stage, kind="done": [(n, stage, "running", ""), (n, stage, kind, "")]
        judged = lambda n, text: [(n, "approve", "comments", "2 pending"), (n, "approve", "verdicts", text)]
        log = [*ends(0, "verify", "changes"),
               (1, "spec", "repair", ""), *ends(1, "approve"), *judged(1, "2 nothing"),
               (2, "spec", "repair", "x — user: y"), *ends(2, "approve"), *judged(2, "1 applies, 1 nothing"),
               (3, "spec", "repair", ""), *ends(3, "review"),
               (4, "build", "repair", "x — user: undo it"), *ends(4, "approve", "blocked"),
               (5, "build", "repair", "x — user: go on")]
        adopted = [*ends(0, "intake"), *judged(0, "1 other_fix"), (1, "spec", "repair", ""), *ends(1, "approve")]
        deliveries = self.js("""
const { deliveriesOf } = await import('./model/rounds.js')
const cells = round => [round.number, round.end, round.rows.find(row => row.from)?.by || '']
answer(args.map(events => deliveriesOf(events).map(({ by, rounds }) => [by || '', rounds.map(cells)])))""", events(log), events(adopted))
        self.assertEqual(deliveries, [
            [["", [[0, 2, ""], [1, 5, ""]]], ["review", [[2, 10, "review"]]], ["comments", [[3, 15, "comments"], [4, 18, "user"], [5, 19, ""]]]],
            [["", [[0, 2, ""]]], ["comments", [[1, 7, "comments"]]]]])


class Answers(PageBase):
    def test_leave_the_browser_once_stored(self):
        """Offline they stay and show; sent is not enough: only what the board gives back is forgotten here."""
        offline, sent, stored = self.js("""
const { state } = await import('./model/state.js'), { answersOf, forgetStoredAnswers, sendAnswers } = await import('./model/answers.js')
const key = 'review:r:abc', posts = [], out = []
let isUp = false
globalThis.fetch = async (url, { body }) => { if (!isUp) throw 0; posts.push([url, body]) }
localStorage[key] = '{"0":{"label":"Yes"},"7":{"label":"gone"}}'
state.runs = [{ id: 'r', guide_tree: 'abc', guide: [{}, {}], answers: { 0: { label: 'No' }, 1: { label: 'Works' } } }]
const seen = () => [answersOf(state.runs[0])[0].label, answersOf(state.runs[0])[1].label]
await sendAnswers(); out.push([forgetStoredAnswers(), seen()])
isUp = true
await sendAnswers(); out.push([posts, forgetStoredAnswers(), seen()])
state.runs[0].answers[0] = { label: 'Yes' }
localStorage[key] = '{"0":{"label":"Yes"}}'
out.push([forgetStoredAnswers(), key in localStorage, seen(), forgetStoredAnswers()])
answer(out)""")
        self.assertEqual(offline, [False, ["Yes", "Works"]])
        self.assertEqual(sent, [[["/api/answer?run=r&tree=abc&step=0", '{"label":"Yes"}']], False, ["Yes", "Works"]])
        self.assertEqual(stored, [True, False, ["Yes", "Works"], False])


if __name__ == "__main__":
    unittest.main()
