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
            (attended(round=None), True, ["running", "Buscando la causa"]), ({**attended(round=None), "lessons": [{**LESSON, "round": 2}]}, True, ["changes", "Espera tu respuesta"]),
            (attended(round=None, verdict="later"), True, ["changes", "Espera tu respuesta"]), ({**FIXING, "stages": stages("pending")}, True, ["running", "Corrigiendo"]),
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
                                      "T2": {"verdict": "nothing", "approved": None, "seen": [], "reason": "thanks"},
                                      "T3": {"verdict": "later", "approved": None, "seen": [], "reason": "rare"}}}
        before, after = self.draw("""
const { lessonBox, rulingBox } = await import('./views/threads.js')
answer(args[0].map(run => [show([run]), textOf(results(run)), textOf(Object.values(run.comments).map(rulingBox)), textOf((run.lessons || []).map(lessonBox))].join(' ')))""",
                                  [run, {**run, "lessons": [{**LESSON, "cause": "nobody tried zero", "also": ["fee.py:3"], "design": "one parser"}]}])
        self.assertShows(before, "3 leídos: 1 procede, 1 puede esperar y 1 no pide cambios", "check it", "corregido en la corrección 1; falta tu permiso")
        self.assertShows(after, "nobody tried zero", "También ocurría en", "fee.py:3", "one parser", "1 comentario puede esperar")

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


FLAKY = {"kind": "ci", "author": "rspec", "url": "https://ci/a", "seen": ["A T1", "B T1"], "verdict": "rejected", "approved": False,
         "reason": "flaky, run it again", "evidence": ["calc.py:2"]}
SEEN = {"name": "rspec", "url": "https://ci/b", "run": "B T1"}
NEW = {"name": "rspec", "url": "https://ci/c", "run": "C T1"}
SILENT = {"state": None, "threads": None, "talk": None, "checks": None, "error": "network"}  # GitHub never answered


class Window(PageBase):
    """«Comentarios del PR», as it is drawn: its header and its entries say the same."""

    def window(self, failed=(), comments=None, last=None, **pull):
        """What it shows and which entries start unfolded. `last`: the open threads that the list of runs knows of."""
        run = {**ATTENDED, "comments": {"ci-1": FLAKY} if comments is None else comments}
        pull = {"state": "OPEN", "threads": [], "talk": [], "checks": {"state": "FAILURE", "failed": failed, "total": 3}, **pull}
        return self.js("""
const { state } = await import('./model/state.js'), { drawComments } = await import('./views/comments.js'), [run, pull, last] = args
state.pulls = { r: { state: pull.state || 'OPEN', open: 1, last } }
const session = { run, pull, doc: new Fake('div'), toc: new Fake('div'), fresh: new Set(), unfolded: new Map() }
drawComments(session, null)
const entries = node => (node.tagName === 'DETAILS' ? [node] : (node.childNodes || []).flatMap(entries))
answer([session.doc.text, entries(session.doc).map(entry => entry.open)])""", run, pull, last or {})

    def test_a_check_that_failed_again_is_drawn_without_its_old_verdict(self):
        """That verdict was for another run: next to the new link, it would tell that nobody has to look at it."""
        old = "No procede", "flaky, run it again", "no se cambia el código", "calc.py:2"
        for failed, links in (([NEW], ["https://ci/c"]), ([SEEN, NEW], ["https://ci/b", "https://ci/c"])):
            shown, unfolded = self.window(failed)
            self.assertShows(shown, "Por revisar (1)", "rspec", *links)
            self.assertHides(shown, *old)
            self.assertEqual(unfolded, [True])
        for pull, link in (({"failed": [SEEN]}, "https://ci/b"), ({}, "https://ci/a"), (SILENT, "https://ci/a")):
            shown, unfolded = self.window(**pull)
            self.assertShows(shown, "No proceden (1)", link, *old)
            self.assertEqual(unfolded, [False])
        # In a thread, what the judge read is still there, above the new message: its verdict stays.
        shown, unfolded = self.window(comments={"T1": {**FLAKY, "kind": "person", "seen": ["a"]}}, threads=[thread("T1", said("a"), said("b", body="I still see it"))])
        self.assertShows(shown, "Por revisar (1)", "I still see it", *old)
        self.assertEqual(unfolded, [False])

    def test_its_header_counts_what_waits_for_the_judge(self):
        """The list of runs knows only of threads: the window has everything in front."""
        talk = [{**said("G"), "author": "ana"}]
        late = {"threads": [thread("T9", said("x"))], "last": {"T9": "x"}}
        for name, wanted, others, given in (
                ("failed again", "1 sin revisar", ["Atendidos"], {"failed": [NEW]}),
                ("and a thread", "2 sin revisar", ["Atendidos", "1 sin revisar"], {"failed": [NEW], **late}),
                ("nothing judged yet", "1 sin revisar", ["Sin hilos pendientes"], {"comments": {}, "talk": talk}),
                ("nothing new", "Atendidos", ["sin revisar"], {"failed": [SEEN]}),
                ("the user has to answer first", "Espera tu respuesta", ["sin revisar", "Atendidos"], {"failed": [NEW], "comments": {"ci-1": {**FLAKY, "approved": None}}}),
                ("only the list could be read", "1 sin revisar", ["Atendidos"], {**SILENT, "last": {"T9": "x"}}),
                # Nobody can attend what is left in a closed pull request.
                ("merged", "Sin hilos pendientes", ["sin revisar"], {"comments": {}, "talk": talk, "state": "MERGED"}),
                ("closed", "Sin hilos pendientes", ["sin revisar"], {"comments": {}, "talk": talk, "state": "CLOSED"}),
                ("merged in red", "Atendidos", ["sin revisar"], {"failed": [NEW], "state": "MERGED"})):
            with self.subTest(name):
                shown, _ = self.window(**given)
                self.assertShows(shown, wanted)
                self.assertHides(shown, *others)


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

    def test_a_check_that_failed_again_waits_for_the_judge(self):
        """Its verdict was for the runs the judge saw. Each run GitHub gives now is shown with its own link."""
        def failed(run, link, name="rspec"):
            return {"name": name, "url": link and f"https://ci/{link}", "run": run}

        judged = {"ci-1": {"kind": "ci", "author": "rspec", "url": "https://ci/a", "seen": ["A T1", "B T1"], "verdict": "rejected", "reason": "flaky"}}
        saved = [["No proceden", ["rspec https://ci/a"]]]
        cases = {
            "another run": ([failed("C T1", "c")], [["Por revisar", ["rspec https://ci/c"]]]),
            "the same link, later": ([failed("A T2", "a")], [["Por revisar", ["rspec https://ci/a"]]]),
            "one job seen and one new": ([failed("A T1", "a"), failed("C T1", "c")], [["Por revisar", ["rspec https://ci/a", "rspec https://ci/c"]]]),
            "a new one without a link": ([failed("D T1", None)], [["Por revisar", ["rspec"]]]),
            "only one the judge saw": ([failed("B T1", "b")], [["No proceden", ["rspec https://ci/b"]]]),
            "only another check, not judged": ([failed("E T1", "e", name="lint")], saved),
            "none fails now": ([], saved)}
        pulls = {name: {"threads": [], "talk": [], "checks": {"state": "FAILURE", "failed": runs, "total": 3}} for name, (runs, _) in cases.items()}
        pulls |= {"no CI": {"threads": [], "talk": [], "checks": None}, "no GitHub": {"error": "network"}}
        got = self.js("""
const { groupComments } = await import('./model/comments.js'), [pulls, judged] = args
const told = ({ author, body }) => [author, ...(body.match(/https:\\S+|null|undefined/g) || [])].join(' ')
answer(Object.fromEntries(Object.entries(pulls).map(([name, pull]) =>
  [name, groupComments(pull, judged).map(([title, threads]) => [title, threads.flatMap(thread => thread.comments.map(told))])])))""", pulls, judged)
        for name in pulls:
            self.assertEqual(got[name], cases[name][1] if name in cases else saved, name)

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
