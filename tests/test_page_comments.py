"""The comments of a pull request on the page: where they are, what each came to, and the diff they talk about."""
import unittest

from support.page import ATTENDED, FIXING, JUDGED, LESSON, PageBase, stages


def said(id, team=True, body="x"):
    return {"id": id, "team": team, "body": body}


def thread(id, *comments, resolved=False):
    return {"id": id, "resolved": resolved, "comments": list(comments)}


KNOWN = {"fixed": {"verdict": "applies", "seen": ["b"], "reason": "r"}, "again": {"verdict": "rejected", "seen": ["d"], "reason": "r"},
         "md-1": {"kind": "file", "author": "n.md", "text": "t", "verdict": "scope", "seen": ["md-1"], "reason": "r"}}


class State(PageBase):
    def test_as_a_stop_of_the_line(self):
        """From what gh reads to the permission."""
        attended = lambda **over: {**ATTENDED, "comments": {"T1": {**JUDGED, **over}}}
        cases = [
            (ATTENDED, False, ["pending", "En vivo"]), (ATTENDED, True, ["changes", "1 sin revisar"]), (attended(verdict=None), True, ["running", "Revisando"]),
            (attended(round=None), True, ["changes", "Espera tu respuesta"]), ({**FIXING, "stages": stages("pending")}, True, ["running", "Corrigiendo"]),
            (FIXING, True, ["running", "Corrigiendo"]), ({**FIXING, "lessons": [LESSON]}, True, ["changes", "Espera tu permiso"]),
            ({**FIXING, "lessons": [LESSON], "permit": "b"}, True, ["running", "Respondiendo"]), (attended(approved=True), True, ["done", "Atendidos"]),
            ({**FIXING, "lessons": [LESSON], "unasked": True}, True, ["running", "Corrigiendo"]),  # only Copilot wrote, and the repo lets that out
            ({**ATTENDED, "pr": None}, False, None)]
        got = self.draw("""
const { commentsState } = await import('./model/comments.js'), { currentStatus } = await import('./model/situation.js')
const pulls = { r: { state: 'OPEN', open: 1, last: { T1: 'a' } } }
answer(args[0].map(([run, isLive]) => {
  show([run], isLive ? pulls : {})
  const { tone, text } = commentsState(run) || {}
  return [tone ? [tone, text] : null, currentStatus(run).text === 'Falta tu permiso para subir las correcciones']
}))""", [[run, is_live] for run, is_live, _ in cases])
        self.assertEqual(got, [[want, want == ["changes", "Espera tu permiso"]] for _, _, want in cases])

    def test_a_new_message_in_an_attended_thread_counts(self):
        """Our own answer does not."""
        got = self.js("""
const { state } = await import('./model/state.js'), { commentsState } = await import('./model/comments.js')
const after = said => { state.pulls = { r: { state: 'OPEN', open: 1, last: { T1: said } } }; return commentsState(args[0]) }
answer([after('a'), after(null), after('new')].map(({ tone, text }) => [tone, text]))""", {**ATTENDED, "comments": {"T1": {**JUDGED, "approved": True}}})
        self.assertEqual(got, [["done", "Atendidos"], ["done", "Atendidos"], ["changes", "1 sin revisar"]])

    def test_one_row_for_all_and_what_it_opens(self):
        """What each came to and what it taught."""
        run = {**FIXING, "comments": {"T1": {**JUDGED, "kind": "copilot", "path": "calc.py", "line": 2, "evidence": ["calc.py:2"], "fix": "check it"},
                                      "T2": {"verdict": "nothing", "approved": None, "seen": [], "reason": "thanks"}}}
        before, after = self.draw("""
const { lessonBox, rulingBox } = await import('./views/threads.js')
answer(args[0].map(run => [show([run]), textOf(results(run)), textOf(Object.values(run.comments).map(rulingBox)), textOf((run.lessons || []).map(lessonBox))].join(' ')))""",
                                  [run, {**run, "lessons": [{**LESSON, "cause": "nobody tried zero"}]}])
        self.assertShows(before, "2 leídos: 1 procede y 1 no pide cambios", "check it", "corregido en la corrección 1; falta tu permiso")
        self.assertShows(after, "nobody tried zero")

    def test_a_round_that_asked_nobody_says_so(self):
        """In the report, in the rule it wrote and in why a person reviews the pull request."""
        lesson = {**LESSON, "approved": True, "rule": {"file": "conventions.md", "text": "- x", "under": "# A"}}
        run = {**ATTENDED, "ask": True, "unasked": True, "comments": {"T1": {**JUDGED, "approved": True}}, "lessons": [lesson],
               "reasons": ["fixes of Copilot's comments that went out without asking: 1"],
               "events": ATTENDED["events"] + [{"round": 1, "stage": "approve", "kind": "decision", "text": "unasked", "at": "2026-01-01T00:19:00Z"}]}
        shown = self.draw("""
const { lessonBox } = await import('./views/threads.js')
answer([showAll(args[0]), textOf(args[0].lessons.map(lessonBox))].join(' '))""", run)
        self.assertShows(shown, "No se te preguntó", "Se añadió a las reglas del repo", "se subieron sin preguntarte: 1")
        self.assertHides(shown, "unasked", "aprobaste", "tu permiso")


class Threads(PageBase):
    def test_grouped_by_verdict(self):
        live = {"threads": [thread("new", said("a")), thread("fixed", said("b"), said("c", body="Done.\n\n<!-- konstruct -->")), thread("again", said("d"), said("e")),
                            thread("stranger", said("f", team=False)), thread("closed", said("g"), resolved=True)],
                "talk": [said("general"), said("empty", body=" "), said("mine", body="Done.\n<!-- konstruct -->")]}
        full, offline = self.js("""
const { groupComments } = await import('./model/comments.js'), [pull, judged] = args
const ids = groups => groups.map(([title, threads]) => [title, threads.map(thread => thread.id)])
answer([ids(groupComments(pull, judged)), ids(groupComments({ error: 'network' }, judged))])""", live, KNOWN)
        self.assertEqual(full, [["Por revisar", ["new", "again", "general"]], ["Proceden", ["fixed"]], ["Necesitan tu decisión", ["md-1"]],
                                ["De personas sin acceso de escritura: nadie actúa sobre ellos", ["stranger"]], ["Resueltos en GitHub", ["closed"]]])
        # Without GitHub, the verdicts the run keeps.
        self.assertEqual(offline, [["Proceden", ["fixed"]], ["Necesitan tu decisión", ["md-1"]], ["No proceden", ["again"]]])

    def test_a_failed_check_is_shown_with_and_without_github(self):
        judged = {"ci-1": {"kind": "ci", "author": "rspec", "url": "https://ci/1", "seen": ["abc https://ci/1", "abc https://ci/2"], "verdict": "applies", "reason": "r"}}
        got = self.js("""
const { groupComments } = await import('./model/comments.js')
answer([{ threads: [], talk: [] }, { error: 'network' }].map(pull => groupComments(pull, args[0]).map(([title, threads]) => [title, threads.map(thread => thread.comments[0].body)])))""", judged)
        self.assertEqual(got, [[["Proceden", ["Este check falló. https://ci/1"]]]] * 2)

    def test_which_start_unfolded(self):
        """Among all the comments, only what still needs the person; in the code, every open thread."""
        threads = [thread("new", said("x")), thread("fixed", said("x")), thread("md-1", said("x")), thread("fixed", said("news")), thread("closed", said("x"), resolved=True)]
        in_list, in_code = self.js("""
const { threadBox } = await import('./views/threads.js'), [comments, threads] = args
const isOpen = place => thread => threadBox(thread, { run: { comments }, fresh: new Set(['news']), unfolded: new Map() }, place).open
answer([threads.map(isOpen('list')), threads.map(isOpen('line'))])""", KNOWN, threads)
        self.assertEqual((in_list, in_code), ([True, False, True, True, False], [True, True, True, True, False]))

    def test_each_under_its_line_of_the_diff(self):
        table, binary = self.js(r"""
const { diff } = await import('./views/diff.js')
const file = { patch: '@@ -5,3 +5,3 @@ f\n a\n-b\n+c\n d\n\\ No newline at end of file' }
const at = (author, line, side) => ({ id: author, line, side, comments: [{ author, body: '' }] })
const threads = [at('new', 6, 'RIGHT'), at('old', 6, 'LEFT'), at('far', 90, 'RIGHT'), at('gone', null, 'RIGHT')]
const session = { run: {}, fresh: new Set(), unfolded: new Map() }
const isRow = node => node.tagName === 'TR' && !node.html.includes('<details')
const rows = node => node.tagName === 'DETAILS' ? [`<${node.childNodes[0].text.split(' · ')[0]}>`]
  : isRow(node) ? [node.childNodes.map(cell => cell.text).join('|')] : (node.childNodes || []).flatMap(rows)
answer([diff(file, threads, session).flatMap(rows), textOf(diff({ patch: null }))])""")
        # On its side; what is no longer in the diff goes first.
        self.assertEqual(table, ["<far>", "<gone>", "@@ -5,3 +5,3 @@ f", "5|5| a", "6||-b", "<old>", "|6|+c", "<new>", "7|7| d"])
        self.assertIn("binario", binary)


if __name__ == "__main__":
    unittest.main()
