"""The page of one run: its state, its report, its steps and what it asks of the person."""
import unittest

from support.page import ATTENDED, DELIVERED, FIRST_ROUND, FIXING, JUDGED, LESSON, SECOND_ROUND, STARTED, PageBase, a_run, stages

LINE = ("Entender el ticket", "Escribir el código", "Revisar el cambio", "Entregar el PR", "Unir el PR")
FIX = ("Juzgar comentarios", "Corregir el código", "Revisar el cambio", "Dar tu permiso", "Subir al PR", "Unir el PR")
# Somebody else's pull request, with its comment fixed and delivered, as the CLI leaves it.
FIXED = {**ATTENDED, "adopted": True, "guide": [], "comments": {"T1": {**JUDGED, "approved": True}},
         "reasons": ["konstruct did not write or review the rest of this pull request", "criteria that the browser could not prove: AC2"]}
NEEDS_WEB = [{"repo": "/web", "name": "web", "branch": "feat/x", "files": ["schema.graphql"], "met": None}]
YOU_MERGE = "Lo revisas y lo unes tú: los agentes nunca lo hacen."  # what the last step says of itself
THEY_MERGE = "Lo revisa y lo une quien lo abrió: los agentes nunca lo hacen."
ASKED = {**JUDGED, "verdict": "scope", "round": None}  # judged, and it waits for the answer of the person


def steps(names, statuses):
    """`>` marks the step where the run is."""
    return [f"{'>' if status[0] == '>' else ''}{name}:{status.strip('>')}" for name, status in zip(names, statuses.split(), strict=True)]


def pull(*open_threads, state="OPEN"):
    return {"state": state, "open": len(open_threads), "last": dict.fromkeys(open_threads, "a")}


class States(PageBase):
    def each(self, runs):
        """Each run with all the text of its page."""
        for run, shown in zip(runs, self.draw("answer(args[0].map(showAll))", runs)):
            with self.subTest(status=run["status"], events=len(run["events"])):
                yield run, shown

    def assertShowsOnly(self, shown, when, *texts):
        for text in texts:
            self.assertEqual(text in shown, bool(when), text)

    def test_every_state_in_every_round(self):
        rounds = [], FIRST_ROUND, FIRST_ROUND + SECOND_ROUND
        for run, shown in self.each([a_run(status, events) for events in rounds for status in ("running", "blocked", "done", "abandoned")]):
            status, came_back = run["status"], run["round"] == 1
            self.assertShows(shown, "Resultados por etapa")
            self.assertShowsOnly(shown, run["pr"], "Cambios en el código")
            # What happens now, unless the review of a delivered run already says it; and what each stage reached.
            self.assertShowsOnly(shown, status == "running", "no tienes que hacer nada")
            self.assertShowsOnly(shown, status == "blocked", "te necesita")
            self.assertShowsOnly(shown, status == "abandoned", "Abandonada")
            self.assertShowsOnly(shown, status == "done", "Dejó el ticket escrito como brief")
            if run["guide"]:
                self.assertShows(shown, "Te falta 1 de 2" if run["events"] else "2 puntos")
            self.assertShowsOnly(shown, came_back and status in ("running", "blocked"), "Ver por qué")
            # The report: how many times it came back and through whom, and each round told as why, what, how it was checked and how it ended.
            self.assertShowsOnly(shown, run["events"], "Informe", "Los tests notan 1 de 2 errores sembrados", "Primera vuelta",
                                 "Cobertura   puso 2 errores a propósito en el código: los tests notaron 1.", "Cómo acabó Cobertura pidió cambios")
            self.assertShowsOnly(shown, came_back, "Volvió atrás 1 vez; la última, por Cobertura", "El trabajo volvió atrás 1 vez: 1 por Cobertura.",
                                 "Corrección 1: los tests no notaban 1 error", "Por qué a test is missing", "Cómo acabó Entregado")

    def test_the_agents_own_sentence_wins(self):
        """Over what the script counted; and an introduction gives way to what it announces."""
        words = {"changes": "Two cases had no test.", "repair": "Must fix (see security.md):\n\n1. `a` hangs\n\n2. b"}
        [shown] = self.draw("answer(args[0].map(showAll))", [{**DELIVERED, "events": [{**e, "text": words.get(e["kind"], e["text"])} for e in DELIVERED["events"]]}])
        self.assertShows(shown, "Two cases had no test.", "Por qué")
        self.assertHides(shown, "a propósito")
        self.assertEqual(shown.count("Must fix (see security.md)"), 1)  # once, by the clock

    def test_what_it_delivered_in_the_words_of_the_pr(self):
        """Before there is one, what the brief asks for."""
        run = {**DELIVERED, "files": ["spec.md", "build.md"], "criteria": {"tested": 1, "manual": 2}, "summary": "It adds **fees**.", "goal": "Charge them.",
               "stages": stages("done", build={"status": "done", "note": "Orders over 100 pay `10%`."})}
        after, before = self.draw("answer(args[0].map(showAll))", [run, {**run, "summary": None, "pr": None}])
        self.assertShows(after, "1 criterio con test, 2 se prueban a mano", "fees")
        self.assertHides(after, "Qué se busca")
        self.assertShows(before, "Charge them.")
        self.assertShows(after, "Escribió el código Orders over 100 pay")  # the stage's own sentence, under what the script knows

    def test_somebody_elses_pull_request(self):
        """The stages it never went through do not look done."""
        skipped = {name: {"status": "done", "skipped": True} for name in stages("done")}
        run = {**ATTENDED, "adopted": True, "classification": None, "stages": {**skipped, "intake": {"status": "done"}}}
        shown, state = self.draw("const { currentStatus } = await import('./model/situation.js'); answer([show(args), currentStatus(args[0]).text])", run)
        self.assertEqual((shown.count("Fuera de konstruct"), shown.count("Listo"), state), (3, 1, "PR de otros"))
        self.assertShows(shown, "PR adoptado")

    def test_the_command_each_run_asks_for(self):
        """Another repo always builds its part."""
        run = {"ticket": "T-1", "status": "running", "reopened": 0}
        said = self.draw("""
const { runCommand, missingRepoText } = await import('./views/pieces.js')
answer(args[0].map(run => [runCommand(run), textOf(missingRepoText(run, { name: 'web', files: [], note: 'n' }))]))""",
                         [run, {**run, "status": "blocked"}, {**run, "status": "done"}, {**run, "adopted": True}, {**run, "reopened": 1}])
        self.assertEqual([command for command, _ in said], ["/konstruct:run T-1"] * 2 + ["/konstruct:fix T-1"] * 3)
        for _, text in said:
            self.assertShows(text, "/konstruct:run T-1")


class Steps(PageBase):
    """The steps in the order they happen, with one at most under way, and what each asks of the person."""

    def check(self, run, pull, want, says=(), never=()):
        got, shown = self.draw("""
const { stepsOf } = await import('./model/steps.js'), [run, pull] = args
const text = show([run], pull ? { r: pull } : {})
answer([stepsOf(run).map(step => `${step.here ? '>' : ''}${step.name}:${step.status}`), text])""", run, pull)
        self.assertEqual(got, want)
        self.assertShows(shown, *says)
        self.assertHides(shown, *never)

    def test_first_time(self):
        self.check({**STARTED, "stages": stages("pending", intake={"status": "done"})}, None, steps(LINE, "done >running pending pending pending"),
                   says=["Sigue Spec Writer", "no tienes que hacer nada", "revisar el PR y unirlo"], never=["No hace falta mandar"])

    def test_fixing_the_comments(self):
        no_code_yet = {**FIXING, "lessons": [LESSON], "tree": None, "adopted": True, "stages": stages("pending", intake={"status": "done"})}  # nothing is permitted
        self.check(no_code_yet, pull("T1"), steps(FIX, "done >running pending pending pending pending"), says=["dar tu permiso", "No hace falta mandar comentarios a revisar"])
        judged = {**ATTENDED, "comments": {"T1": {**JUDGED, "round": None}}}  # the retro goes before the code
        self.check(judged, pull("T1"), [">Juzgar comentarios:running", *steps(LINE[1:], "pending pending pending pending")], says=["Retro"], never=["Falta tu respuesta"])
        stopped = {**FIXING, "lessons": [LESSON], "status": "blocked", "stages": {**FIXING["stages"], "review": {"status": "blocked"}}}
        self.check(stopped, pull("T1"), steps(FIX, "done done >blocked pending pending pending"), says=["te necesita"])

    def test_waiting_for_permission(self):
        ready = {**FIXING, "lessons": [LESSON], "qa": {"down": "`api` answers 500", "manual": ["AC2", "AC6", "AC7"]}, "stages": {**FIXING["stages"], "qa": {"status": "done"}}}
        waits = steps(FIX, "done done done >changes pending pending")
        self.check(ready, pull("T1"), waits, never=["no tienes que hacer nada"],
                   says=["Paso 4 de 6", "1 comentario corregido", "QA no pudo abrir la app", "AC2, AC6 y AC7", "No hace falta mandar"])
        self.check(ready, pull("T1", "T2"), waits, says=["1 comentario llegó"], never=["No hace falta mandar"])
        self.check(ready, None, waits, says=["ya tiene veredicto"], never=["No hace falta mandar"])  # GitHub is silent
        self.check({**ready, "permit": "b"}, pull("T1"), steps(FIX, "done done done done >running pending"), says=["Sigue Approver", "revisar el PR y unirlo"])
        # Every comment was Copilot's and the repo lets those out: the step is not there.
        self.check({**ready, "unasked": True}, pull("T1"), steps([name for name in FIX if name != "Dar tu permiso"], "done done done >running pending"),
                   says=["Paso 4 de 5", "revisar el PR y unirlo"], never=["tu permiso", "Qué apruebas"])

    def test_solving_only_conflicts(self):
        """Nobody commented and nobody reviewed: it was the base branch."""
        sent_back = [{"round": 1, "stage": "approve", "kind": "conflicts", "text": "main", "at": "2026-01-01T00:20:00Z"},
                     {"round": 2, "stage": "spec", "kind": "repair", "text": "main changed the same lines", "at": "2026-01-01T00:20:01Z"}]
        run = {**FIXING, "comments": {}, "round": 2, "reopened": 2, "conflicts": {"base": "main", "sha": "a", "files": ["calc.py"]}, "events": DELIVERED["events"] + sent_back}
        self.check(run, pull(), steps(FIX, "done done done >changes pending pending"), says=["Conflictos con main resueltos"], never=["comentario corregido"])
        [shown] = self.draw("answer(args[0].map(showAll))", [run])
        self.assertShows(shown, "por los conflictos con la rama base", "main changed the same lines")
        self.assertHides(shown, "tu revisión lo devolvió", "lo que pediste en tu revisión", "por tu revisión")

    def test_a_judged_check_may_have_failed_again(self):
        """The page is not told which runs fail now, so it cannot say that there is nothing to send."""
        check = {**JUDGED, "kind": "ci", "author": "rspec", "verdict": "rejected", "approved": False, "round": None}
        attended = {"T1": {**JUDGED, "approved": True}}
        delivered = {**FIXED, "reasons": []}
        nothing_to_send = "No hace falta mandar comentarios a revisar"
        for name, run, says, never in (
                ("only the check", {**delivered, "comments": {"ci-1": check}}, "El único leído ya tiene veredicto.", nothing_to_send),
                ("and a thread", {**delivered, "comments": {**attended, "ci-1": check}}, "Los 2 leídos ya tienen veredicto.", nothing_to_send),
                ("while it is fixed", {**FIXING, "comments": {"T1": JUDGED, "ci-1": check}}, "Los 2 leídos ya tienen veredicto.", nothing_to_send),
                ("no check", delivered, f"{nothing_to_send}: el único leído ya tiene veredicto.", "El único leído")):
            with self.subTest(name):
                shown = self.draw("answer(show([args[0]], { r: args[1] }))", run, pull(*{"T1"} & {*run["comments"]}))
                self.assertShows(shown, says)
                self.assertHides(shown, never)

    def test_delivered(self):
        last = steps(LINE, "done done done done >changes")
        self.check(ATTENDED, pull("T1", "T2"), last, says=["Hay 2 comentarios sin revisar en el PR", "Mándalos a revisar", "/konstruct:fix T-1"])
        self.check({**ATTENDED, "comments": {"T1": {**JUDGED, "verdict": None}}}, pull("T1"), steps((FIX[0], *LINE[1:]), ">running pending pending pending pending"),
                   says=["Revisando los comentarios"], never=["No hace falta mandar"])
        self.check({**ATTENDED, "classification": "safe", "guide": []}, pull(), last, says=["Listo para unir"])
        self.check(ATTENDED, pull(state="MERGED"), steps(LINE, "done done done done done"), says=["ya está unido"], never=["Te toca"])


class TwoRepos(PageBase):
    def test_a_card_says_what_is_missing_until_its_pr_exists(self):
        api = {**DELIVERED, "id": "api", "repo": "/api", "repo_name": "api", "needs": [{"repo": "/web", "name": "web", "branch": "feat/x", "files": ["schema.graphql"], "met": None}]}
        web = {**STARTED, "id": "web", "repo": "/web", "repo_name": "web", "ticket": "t-1", "stages": stages("running", qa={"status": "running"})}
        alone, both, met, shown = self.draw("""
const [api, web] = args, list = (...runs) => show(runs, {}, '')
answer([list(api), list(api, web), list(api, { ...web, pr: 'https://x' }), show([api, web], {}, '#run=web')])""", api, web)
        self.assertShows(alone, "Te toca 1", "Falta su PR", "Espera a web", "feat/x", "/konstruct:run T-1")
        self.assertShows(both, "Te toca 0", "En curso 1", "Espera a web")
        self.assertHides(both, "Falta su PR")
        self.assertShows(met, "Une primero api")
        self.assertHides(met, "Espera a")
        self.assertShows(shown, "Prueba la app en un navegador", "También en")

    def test_waiting_for_a_repo_where_no_agent_works_is_up_to_the_person(self):
        """The change of `api` needs others: it is only under way while the agents work in every repo that has no pull request yet."""
        need = lambda name: {"repo": f"/{name}", "name": name, "branch": "feat/x", "files": ["schema.graphql"], "met": None}
        run = lambda name, base, **over: {**base, "id": name, "repo": f"/{name}", "repo_name": name, "pr": None, **over}
        working, stopped = run("web", STARTED), run("web", a_run("blocked", []))
        asks = run("web", FIXING, lessons=[LESSON])
        unpublished = run("web", DELIVERED, classification="safe")
        cases = [
            ("the agents work", ["web"], [working], "En curso"), ("stopped", ["web"], [stopped], "Te toca"),
            ("waits for permission", ["web"], [asks], "Te toca"), ("ended without a PR", ["web"], [unpublished], "Te toca"),
            ("one of two is stopped", ["web", "ios"], [working, {**stopped, "id": "ios", "repo": "/ios"}], "Te toca"),
            ("stopped once, and now they work", ["web"], [{**stopped, "id": "old"}, working], "En curso")]
        lists = self.draw("answer(args[0].map(runs => show(runs, {}, '#repo=/api')))",
                          [[{**run("api", DELIVERED, needs=[need(name) for name in names]), "pr": "https://x"}, *others] for _, names, others, _ in cases])
        for (name, _, _, phase), shown in zip(cases, lists, strict=True):
            with self.subTest(name):
                self.assertShows(shown, "Espera a web", *(f"{title} {int(title == phase)}" for title in ("Te toca", "En curso")))

    def test_what_is_under_way_says_how_long_ago_it_changed(self):
        """Every card in "En curso", also the one that waits for another repo; the rest say the day and the hour."""
        api = lambda base, **over: {**base, "id": "api", "repo": "/api", "repo_name": "api", "updated": "2026-01-01T15:30:00", **over}
        web = lambda base: {**base, "id": "web", "repo": "/web", "repo_name": "web", "pr": None}
        waits, safe = api(DELIVERED, needs=NEEDS_WEB), api(DELIVERED, classification="safe")
        ago, day = "Última novedad: hace", "1 ene, 15:30"
        cases = [
            ("the agents work", [api(STARTED)], None, "En curso", ago),
            ("the comments are being judged", [api(ATTENDED, comments={"T1": {**JUDGED, "verdict": None}})], pull("T1"), "En curso", ago),
            ("the agents work in the repo it waits for", [waits, web(STARTED)], pull(), "En curso", ago),
            ("nobody works in the repo it waits for", [waits, web(a_run("blocked", []))], pull(), "Te toca", day),
            ("waits for permission", [api(FIXING, lessons=[LESSON])], pull("T1"), "Te toca", day),
            ("can be merged", [safe], pull(), "Por unir", day),
            ("is merged", [safe], pull(state="MERGED"), "Terminadas", day)]
        lists = self.draw("answer(args[0].map(([runs, api]) => show(runs, api ? { api } : {}, '#repo=/api')))", [[runs, pull] for _, runs, pull, *_ in cases])
        for (name, _, _, phase, when), shown in zip(cases, lists, strict=True):
            with self.subTest(name):
                self.assertShows(shown, f"{phase} 1")
                self.assertEqual([text for text in (ago, day) if text in shown], [when])

    def test_adopted_prs_of_one_ticket_go_together(self):
        """Their names differ, PR-7 and PR-8: the address of the ticket joins them, with what was tried before in the same repo."""
        place = {"client": "Acme", "project": "Store"}
        api = {**ATTENDED, **place, "id": "api", "repo": "/api", "repo_name": "api", "ticket": "PR-7", "adopted": True, "url": "https://t/LAW-1/"}
        web = {**api, "id": "web", "repo": "/web", "repo_name": "web", "ticket": "PR-8", "url": "https://t/LAW-1"}
        old = {**a_run("abandoned", []), **place, "id": "old", "repo": "/api", "repo_name": "api", "ticket": "LAW-1", "title": "LAW-1", "url": "https://t/LAW-1"}
        other = {**api, "id": "other", "ticket": "PR-9", "url": "https://t/LAW-2", "client": "Zeta"}
        shown, inside, page = self.draw("""
const pulls = { api: { state: 'MERGED' }, web: { state: 'CLOSED' } }
answer([show(args, pulls, ''), show(args, pulls, '#client=Acme&project=Store'), show(args, pulls, '#run=api')])""", old, api, web, other)
        self.assertShows(shown, "Te toca 1", "Terminadas 1", "Acme / Store", "Zeta / Store", "PR unido", "PR cerrado sin unir", "Abandonada", "Falta tu revisión: 2 puntos")
        self.assertShows(inside, "Terminadas 1", "LAW-1 Title", "PR-7", "PR-8")
        self.assertHides(inside, "· Acme / Store")
        self.assertEqual(page.count("También en"), 1)

    def test_the_comments_of_a_delivered_pr_are_work_in_progress(self):
        adopted = {**ATTENDED, "adopted": True, "classification": None, "round": 0}
        judged = lambda **over: {**adopted, "comments": {"T1": {**JUDGED, "round": None, **over}}}
        runs = [adopted, judged(verdict=None), judged(verdict="scope"), judged(approved=False)]
        nobody, judge, person, over, merged = self.draw("""
const list = (run, state = 'OPEN') => show([run], { r: { state, open: 0, last: {} } }, '')
answer([...args.map(run => list(run)), list(args[2], 'MERGED')])""", *runs)
        self.assertShows(nobody, "Terminadas 1", "PR de otros")
        self.assertShows(judge, "En curso 1", "Revisando los comentarios", "Paso 1 de 5: Juzgar comentarios")
        self.assertShows(person, "Te toca 1", "Falta tu respuesta")
        self.assertHides(person, "Paso")
        self.assertShows(over, "Terminadas 1", "PR de otros")
        self.assertShows(merged, "Terminadas 1", "PR unido")

    def assertPhases(self, cases):
        """Each case: the run, what GitHub says of its pull request, and the phase and the label it must have."""
        got = self.js("""
const { state } = await import('./model/state.js'), { currentStatus } = await import('./model/situation.js')
answer(args[0].map(([run, pull]) => { Object.assign(state, { runs: [run], pulls: pull ? { r: pull } : {} }); const { phase, text } = currentStatus(run); return [phase, text] }))""",
                      [[run, pull] for run, pull, *_ in cases])
        self.assertEqual(got, [want for _, _, *want in cases])

    def test_the_phase_says_who_has_to_do_something(self):
        """A delivered pull request is not over until it is merged or closed."""
        guide = lambda *answers: {**DELIVERED, "answers": {str(i): a for i, a in enumerate(answers)}}
        yes, fix, safe = {"label": "Yes"}, {"label": "No", "fix": True}, {**DELIVERED, "classification": "safe"}
        busy = {**STARTED, "stages": stages("done", security={"status": "running"}, review={"status": "running"}, approve={"status": "pending"})}
        open_, draft = pull(), {**pull(), "draft": True}
        cases = [
            (busy, None, "working", "En curso: Security Review y Code Review"), (a_run("blocked", []), None, "turn", "Detenida en Intake: te necesita"),
            (guide(), open_, "turn", "Falta tu revisión: 2 puntos"), (guide(yes), open_, "turn", "Falta tu revisión: 1 de 2 puntos"),
            ({**DELIVERED, "guide": []}, open_, "turn", "Falta tu revisión"), (guide(yes, fix), open_, "turn", "Falta pedir 1 corrección"),
            (guide(yes, yes), open_, "ready", "Falta unir el PR"), (guide(yes, yes), draft, "ready", "Por unir: todavía es un borrador"),
            # Only where the board merges it knows that nothing stops the pull request.
            (safe, {**open_, "merge": None}, "ready", "Falta unir el PR"), (safe, None, "ready", "Falta unir el PR"),
            (safe, {**open_, "merge": {"stop": None}}, "ready", "Listo para unir"), (safe, {**open_, "merge": {"stop": "ci_failed"}}, "ready", "Por unir: el CI falla"),
            (safe, pull("T1"), "turn", "Hay 1 comentario sin revisar en el PR"), (guide(), pull(state="MERGED"), "over", "PR unido"),
            (a_run("abandoned", []), None, "over", "Abandonada")]
        self.assertPhases(cases)

    def test_a_delivery_without_a_pr_is_over_once_it_is_reviewed(self):
        """Where nobody allowed pull requests the delivery is a commit: there is nothing to merge."""
        local = {**DELIVERED, "pr": None}
        yes, fix = {"label": "Yes"}, {"label": "No", "fix": True}
        self.assertPhases([
            ({**local, "classification": "safe"}, None, "over", "Entregada sin PR"),
            ({**local, "answers": {"0": yes, "1": yes}}, None, "over", "Entregada sin PR"),
            (local, None, "turn", "Falta tu revisión: 2 puntos"),
            ({**local, "answers": {"0": yes, "1": fix}}, None, "turn", "Falta pedir 1 corrección")])

    def test_an_attended_pr_of_somebody_else_is_over(self):
        """Its review belongs to who opened it, also while a comment waits for the person: that is all there is to do."""
        cases = [
            ("nothing is left", FIXED, pull("T1"), "over", "PR de otros", True),
            ("a new comment", FIXED, pull("T1", "T2"), "turn", "Hay 1 comentario sin revisar en el PR", True),
            ("a comment waits for an answer", {**FIXED, "comments": {"T1": ASKED}}, pull("T1"), "turn", "Falta tu respuesta sobre los comentarios", True),
            ("another repo has no PR", {**FIXED, "needs": NEEDS_WEB}, pull("T1"), "turn", "Espera a web", False),
            ("another repo has no PR and nothing was fixed", {**FIXED, "needs": NEEDS_WEB, "classification": None}, pull("T1"), "turn", "Espera a web", False),
            ("a guide with one answer of two", {**FIXED, "guide": DELIVERED["guide"]}, pull("T1"), "turn", "Falta tu revisión: 1 de 2 puntos", False),
            ("the PR is konstruct's", {**FIXED, "adopted": False}, pull("T1"), "turn", "Falta tu revisión", False)]
        found = self.draw("""
const { currentStatus } = await import('./model/situation.js')
answer(args[0].map(([run, pull]) => { const page = show([run], { r: pull }), { phase, text } = currentStatus(run); return [phase, text, page.includes('Lo une quien lo abrió')] }))""",
                          [[run, pull] for _, run, pull, *_ in cases])
        for (name, _, _, *want), got in zip(cases, found, strict=True):
            with self.subTest(name):
                self.assertEqual(got, want)

    def test_the_review_of_an_attended_pr_is_asked_of_who_opened_it(self):
        """The panel of the task and its report agree with the list, and the reasons for that review stay in sight."""
        theirs, waits = "La revisión es de quien abrió el PR", "Entregado: falta que lo revise una persona"
        cases = [
            ("nothing is left", FIXED, pull("T1"), "pending", theirs, "Entregado: la revisión es de quien abrió el PR"),
            ("a new comment", FIXED, pull("T1", "T2"), "pending", theirs, "Hay 1 comentario sin revisar en el PR"),
            ("another repo has no PR", {**FIXED, "needs": NEEDS_WEB}, pull("T1"), "changes", "Espera a web", waits),
            ("a guide with one answer of two", {**FIXED, "guide": DELIVERED["guide"]}, pull("T1"), "changes", "Te falta 1 de 2", waits),
            ("it is merged", FIXED, pull("T1", state="MERGED"), "done", "El PR ya está unido", "El PR ya está unido"),
            ("the PR is konstruct's", {**FIXED, "adopted": False}, pull("T1"), "changes", "Falta que lo revise una persona", waits)]
        found = self.draw("""
const inSight = node => (node.tagName === 'DETAILS' ? '' : (node.childNodes?.map(inSight).join(' ') ?? node)) // without what is folded
answer(args[0].map(([run, pull]) => {
  show([run], { r: pull })
  const [, tone, title] = [...byId.main.html.matchAll(/class="verdict now (\\w+)".*?<h2>(.*?)<\\/h2>/g)].at(-1) || [] // a new comment has its own panel, above
  return [tone, title, inSight(byId.main), textOf(report(run))]
}))""", [[run, pull] for _, run, pull, *_ in cases])
        for (name, run, _, *panel, progress), (*drawn, page, told) in zip(cases, found, strict=True):
            with self.subTest(name):
                self.assertEqual(drawn, panel)
                self.assertShows(told, f"Cómo va {progress}")
                self.assertEqual("Antes de unirlo, tiene que mirar esto:" in page, panel[0] == "pending")
                self.assertEqual("lo tiene que mirar alguien" in page, not run["adopted"])
                if not run["guide"]:  # with one, they are folded under its steps
                    self.assertShows(page, "konstruct no escribió ni revisó el resto de este PR", "QA no pudo probar en el navegador: AC2", "Abrir el PR en GitHub")

    def assertScreens(self, cases):
        """Each case: the runs, the first one on screen, and what GitHub says of it. Then what the list, the step "Unir el PR", the panel and the report must say, or None for what the case is not about."""
        found = self.draw("""
const { currentStatus } = await import('./model/situation.js')
const lastOf = (pattern, html) => [...html.matchAll(pattern)].at(-1)?.slice(1)
answer(args[0].map(([runs, pull]) => {
  show(runs, pull ? { r: pull } : {})
  const [run] = runs, { html } = byId.main, { phase, text } = currentStatus(run)
  return [[phase, text], lastOf(/<li class="stop (\\w+) [^>]*><i[^>]*>[^<]*<\\/i><b>Unir el PR<\\/b><span[^>]*>(.*?)<\\/span><p>(.*?)<\\/p>/g, html),
    lastOf(/class="verdict now (\\w+)".*?<h2>(.*?)<\\/h2><p>(.*?)<\\/p>/g, html), textOf(report(run)).match(/Cómo va (.*?) \\./)[1]]
}))""", [[runs, pull] for _, runs, pull, *_ in cases])
        for (name, _, _, *want), got in zip(cases, found, strict=True):
            for screen, said, wanted in zip(("list", "step", "panel", "report"), got, want, strict=True):
                if wanted is not None:
                    with self.subTest(name, screen=screen):
                        self.assertEqual(said, wanted)

    def test_a_delivery_without_a_pr_asks_nobody_to_merge_it(self):
        """The list, the panel and the report say what is left, and the last step never asks for a merge. With a pull request nothing changes."""
        yes, fix = {"label": "Yes"}, {"label": "No", "fix": True}
        guided = lambda *answers, **over: {**DELIVERED, "guide_tree": "new", "answers": {str(i): a for i, a in enumerate(answers)}, **over}
        safe = {**DELIVERED, "classification": "safe", "guide": [], "reasons": []}
        local, asked = {**safe, "pr": None}, {"md-1": {**ASKED, "kind": "file"}}
        web = {**STARTED, "id": "web", "repo": "/web", "repo_name": "web"}
        nothing, yours = ["skipped", "Entregada sin PR", "No hay PR que unir."], ["changes", "Te toca", YOU_MERGE]
        clean, review = "Los agentes no encontraron nada que deba mirar una persona.", "Entregado: falta que lo revise una persona"
        over, none = ["over", "Entregada sin PR"], "Entregado: no hay PR que unir"
        finished = ["changes", "Terminaste. No pediste cambios", "No hay PR que unir."]
        points = ["changes", "Falta tu revisión: 2 puntos",
                  "Los agentes terminaron el cambio y ya lo revisaron. Aquí queda solo lo que no pudieron comprobar o no les toca decidir. Al terminar sabrás si se puede unir o qué pedirles que corrijan."]
        self.assertScreens([
            ("safe", [local], None, over, nothing, ["done", "Entregada sin PR", f"{clean} No hay PR que unir."], none),
            ("reviewed", [guided(yes, yes, pr=None)], None, over, nothing, ["done", "Terminaste. No pediste cambios", "No hay PR que unir."], none),
            # Something is left, and it is never the merge.
            ("not reviewed", [guided(pr=None)], None, ["turn", "Falta tu revisión: 2 puntos"], nothing, points, review),
            ("a fix to ask for", [guided(yes, fix, pr=None)], None, ["turn", "Falta pedir 1 corrección"], nothing,
             ["changes", "Terminaste. Falta pedir 1 corrección", "Pega el pedido en Claude Code, en el repositorio. Los agentes lo corrigen y actualizan el PR."], review),
            ("a comment waits for an answer", [{**local, "comments": asked}], None, ["turn", "Falta tu respuesta sobre los comentarios"], nothing,
             ["done", "Entregada sin PR", f"{clean} No hay PR que unir."], "Falta tu respuesta sobre los comentarios"),
            ("another repo has no PR", [{**local, "needs": NEEDS_WEB}], None, ["turn", "Espera a web"], nothing,
             ["changes", "Espera a web", "Este cambio necesita otro en ese repositorio antes de unirse."], "Entregado: listo para unir"),
            ("reviewed, and another repo has no PR", [guided(yes, yes, pr=None, needs=NEEDS_WEB)], None, ["turn", "Espera a web"], nothing, finished, review),
            ("reviewed, and a comment waits for an answer", [guided(yes, yes, pr=None, comments=asked)], None, ["turn", "Falta tu respuesta sobre los comentarios"], nothing, finished,
             "Falta tu respuesta sobre los comentarios"),
            ("reviewed, and the judge reads a comment", [guided(yes, yes, pr=None, comments={"md-1": {**asked["md-1"], "verdict": None}})], None,
             ["working", "Revisando los comentarios del PR"], nothing, finished, "Revisando los comentarios del PR"),
            ("not reviewed, and it has no guide", [{**local, "classification": "human"}], None, ["turn", "Falta tu revisión"], nothing,
             ["changes", "Falta que lo revise una persona", "Los agentes terminaron, pero esto lo tiene que mirar alguien antes de unir:"], review),
            # Nobody knows yet whether it will have one.
            ("not delivered", [STARTED], None, None, ["pending", "Te tocará", YOU_MERGE], None, None),
            # There is a pull request.
            ("reviewed, with a PR", [guided(yes, yes)], pull(), ["ready", "Falta unir el PR"], yours, ["changes", "Terminaste. No pediste cambios", "Ya puedes unir el PR en GitHub."], review),
            ("GitHub is silent", [safe], None, ["ready", "Falta unir el PR"], yours, ["done", "Listo para unir", clean], "Entregado: listo para unir"),
            ("the CI fails", [safe], {**pull(), "merge": {"stop": "ci_failed"}}, ["ready", "Por unir: el CI falla"], yours,
             ["done", "Listo para unir", f"{clean} Todavía no se puede unir. El CI falla."], "Entregado: listo para unir"),
            ("closed", [safe], pull(state="CLOSED"), ["over", "PR cerrado sin unir"], ["skipped", "Cerrado sin unir", YOU_MERGE], ["done", "Listo para unir", clean], "Entregado: listo para unir"),
            ("not reviewed, and the agents work in another repo", [guided(needs=NEEDS_WEB), web], pull(), ["working", "Espera a web"], yours, points, review)])

    def test_the_result_of_a_review_without_a_pr_asks_nobody_to_merge_it(self):
        """The window of the guide, after its last step."""
        run = {**DELIVERED, "guide_tree": "new", "answers": {"0": {"label": "Yes"}, "1": {"label": "Works"}}}
        without, waiting, with_pr = self.draw("""
const { showGuide } = await import('./views/guide.js')
answer(args.map(run => {
  show([run], {}, '#run=r&file=guide.json&step=2')
  const session = { toc: new Fake('div'), doc: new Fake('div') }
  showGuide(session, run, JSON.stringify(run.guide))
  return session.doc.html.match(/<h1>(.*?)<\\/h1><p>(.*?)<\\/p>/).slice(1)
}))""", {**run, "pr": None}, {**run, "pr": None, "needs": NEEDS_WEB}, run)
        self.assertEqual(without, ["Terminaste. No pediste cambios", "No hay PR que unir."])
        self.assertEqual(waiting, without)
        self.assertEqual(with_pr, ["Terminaste. No pediste cambios", "Ya puedes unir el PR en GitHub."])

    def test_the_merge_step_of_an_attended_pr_is_not_for_the_person(self):
        """What the step says and its description agree."""
        theirs, yours = ["skipped", "Lo une quien lo abrió", THEY_MERGE], ["changes", "Te toca", YOU_MERGE]
        cases = [
            ("nothing is left", FIXED, pull("T1"), theirs), ("nothing was fixed", {**FIXED, "classification": None}, pull("T1"), theirs),
            ("a new comment", FIXED, pull("T1", "T2"), theirs), ("a new comment, and nothing was fixed", {**FIXED, "classification": None}, pull("T1", "T2"), theirs),
            ("a comment waits for an answer", {**FIXED, "comments": {"T1": ASKED}}, pull("T1"), theirs),
            ("a new comment in a PR of konstruct", {**FIXED, "adopted": False}, pull("T1", "T2"), yours), ("another repo has no PR", {**FIXED, "needs": NEEDS_WEB}, pull("T1"), yours),
            ("a guide with one answer of two", {**FIXED, "guide": DELIVERED["guide"]}, pull("T1"), yours),
            ("the PR is konstruct's", {**FIXED, "adopted": False}, pull("T1"), yours)]
        self.assertScreens([(name, [run], pull, None, step, None, None) for name, run, pull, step in cases])

    def test_the_merge_step_of_an_ended_pr_of_somebody_else_is_not_for_the_person(self):
        """Merged or closed, at any moment of the run. In a pull request of konstruct nothing changes."""
        pushing = {**FIXING, "guide": [], "adopted": True, "lessons": [LESSON], "permit": "b", "stages": stages("done", approve={"status": "running"})}
        stopped = {**pushing, "status": "blocked", "stages": stages("done", approve={"status": "blocked"})}
        judged = {**FIXED, "comments": {"T1": {**ASKED, "verdict": None}}}
        merged, closed = ["done", "Unido"], ["skipped", "Cerrado sin unir"]
        cases = [
            ("delivered", FIXED, "MERGED", merged, THEY_MERGE), ("delivered", FIXED, "CLOSED", closed, THEY_MERGE),
            ("another repo has no PR", {**FIXED, "needs": NEEDS_WEB}, "MERGED", merged, THEY_MERGE),
            ("it has a guide", {**FIXED, "guide": DELIVERED["guide"]}, "MERGED", merged, THEY_MERGE),
            ("the judge", judged, "MERGED", merged, THEY_MERGE), ("stopped", stopped, "MERGED", merged, THEY_MERGE),
            ("the push", pushing, "MERGED", merged, THEY_MERGE), ("the push", pushing, "CLOSED", closed, THEY_MERGE),
            ("the push, and another repo has no PR", {**pushing, "needs": NEEDS_WEB}, "MERGED", merged, THEY_MERGE),
            ("the PR is konstruct's", {**FIXED, "adopted": False}, "MERGED", merged, YOU_MERGE),
            ("the push in a PR of konstruct", {**pushing, "adopted": False}, "MERGED", ["pending", "Te tocará"], YOU_MERGE)]
        self.assertScreens([(f"{name}, {state}", [run], pull("T1", state=state), None, [*step, about], None, None) for name, run, state, step, about in cases])

    def test_working_on_the_pr_of_somebody_else_announces_no_merge(self):
        """From the first reading to the push, neither the panel nor the last step promise a review that will not come."""
        fixing = {**FIXING, "guide": [], "adopted": True}
        asks = {**fixing, "lessons": [LESSON]}
        pushing = {**asks, "permit": "b", "stages": stages("done", approve={"status": "running"})}
        reading = {**STARTED, "adopted": True, "pr": DELIVERED["pr"], "stages": {name: {"status": "done", "skipped": True} for name in stages("done")} | {"intake": {"status": "running"}}}
        stopped = {**fixing, "status": "blocked", "stages": {**fixing["stages"], "review": {"status": "blocked"}}}
        judged = {**FIXED, "comments": {"T1": {**JUDGED, "round": None, "verdict": None}}}
        theirs, yours = ["skipped", "Lo une quien lo abrió", THEY_MERGE], ["pending", "Te tocará", YOU_MERGE]
        rest = "Por ahora no tienes que hacer nada: "
        nothing, permission, merge = (rest + what for what in ("el PR lo revisa y lo une quien lo abrió.", "lo próximo que te toca es dar tu permiso para subir las correcciones.", "lo próximo que te toca es revisar el PR y unirlo."))
        cases = [
            ("the first reading", reading, "OPEN", theirs, ["running", "En curso: Intake", nothing]),
            ("the judge", judged, "OPEN", theirs, None),
            ("before the permission", fixing, "OPEN", theirs, ["running", "En curso: Retro", permission]),
            ("stopped", stopped, "OPEN", theirs, None),
            ("waiting for the permission", asks, "OPEN", theirs, ["changes", "Falta tu permiso para subir las correcciones", "Están hechas y revisadas, pero solo en tu máquina. Con tu sí, Approver las sube al PR."]),
            ("the push", pushing, "OPEN", theirs, ["running", "En curso: Approver", nothing]),
            # The person will have something to do with these.
            ("the PR is konstruct's", {**pushing, "adopted": False}, "OPEN", yours, ["running", "En curso: Approver", merge]),
            ("it has a guide", {**pushing, "guide": DELIVERED["guide"]}, "OPEN", yours, ["running", "En curso: Approver", merge]),
            ("another repo has no PR", {**pushing, "needs": NEEDS_WEB}, "OPEN", yours, ["running", "En curso: Approver", merge]),
            ("the PR is konstruct's and was merged while the judge reads", {**judged, "adopted": False}, "MERGED", yours, None)]
        self.assertScreens([(name, [run], pull("T1", state=state), None, step, panel, None) for name, run, state, step, panel in cases])

    def test_a_round_that_asks_nobody_waits_for_no_permission(self):
        """Every comment was Copilot's and the repo lets those out: no screen waits for a yes that nobody will ask for."""
        reviewed = {**FIXING, "lessons": [LESSON]}  # the reviews and the retro are done
        alone = {**reviewed, "unasked": True, "comments": {"T1": {**JUDGED, "approved": True}}}
        asks = ["changes", "Falta tu permiso para subir las correcciones", "Están hechas y revisadas, pero solo en tu máquina. Con tu sí, Approver las sube al PR."]
        works = ["running", "Sigue Approver", "Por ahora no tienes que hacer nada: lo próximo que te toca es revisar el PR y unirlo."]
        merge = ["pending", "Te tocará", YOU_MERGE]
        self.assertScreens([("asked", [reviewed], pull("T1"), ["turn", asks[1]], merge, asks, asks[1]),
                            ("nobody is asked", [alone], pull("T1"), ["working", works[1]], merge, works, works[1])])

    def test_filters_by_phase_and_project(self):
        """Each one keeps the other, and a ticket is found by the phase of any of its repos."""
        law, shop = {"client": "Acme", "project": "Law"}, {"client": "Acme", "project": "Shop"}
        api = {**DELIVERED, **law, "id": "api", "repo": "/api", "repo_name": "api", "title": "Two repos"}
        web = {**STARTED, **law, "id": "web", "repo": "/web", "repo_name": "web", "title": "Two repos"}
        cart = {**STARTED, **shop, "id": "cart", "repo": "/cart", "repo_name": "cart", "ticket": "T-2", "title": "Cart"}
        loose = {**DELIVERED, "id": "loose", "repo": "/loose", "ticket": "T-3", "title": "Loose"}
        every, working, both, none, several, unplaced, hashes = self.draw("""
const list = hash => show(args, {}, hash)
const find = (node, text) => (node.childNodes || []).flatMap(child => (child.tagName === 'BUTTON' && child.text.trim().startsWith(text) ? [child] : find(child, text)))
const click = (hash, text, root = 'main', n = 0) => { list(hash); find(byId[root], text)[n].onclick(); return location.hash }
answer([list(''), list('#status=working'), list('#status=working&client=Acme&project=Shop'), list('#status=ready'), list('#status=turn,working'), list('#client='),
  [click('#client=Acme&project=Law', 'En curso'), click('#status=working', 'Shop'), click('#status=working&client=Acme&project=Shop', 'En curso'), click('#status=working', 'Te toca'),
   click('#status=working&client=Acme&project=Shop', 'Todos', 'main', 1), click('#status=turn', 'Sin clasificar'), click('#status=turn&client=', 'Todas las tareas', 'nav')]])""", api, web, cart, loose)
        self.assertShows(" ".join(every.split()), "Todos 3", "Te toca 2", "En curso 2", "Law 1", "Shop 1", "Sin clasificar 1", "Loose")
        self.assertEqual([every.count("Two repos"), several.count("Two repos"), several.count("Loose")], [1, 1, 1])
        self.assertShows(working, "Two repos", "Cart", "Sin clasificar 0")
        self.assertHides(working, "Loose")
        self.assertShows(both, "Todos 1", "Cart")
        self.assertHides(both, "Two repos")
        self.assertShows(" ".join(every.split()), "Estado Todos", "Proyecto Todos")
        self.assertShows(" ".join(both.split()), "Estado En curso", "Proyecto Shop")
        self.assertShows(several, "Te toca y En curso")
        self.assertShows(none, "Ninguna tarea está en los estados elegidos")
        self.assertShows(unplaced, "Loose")
        self.assertHides(unplaced, "Cart")
        self.assertEqual(hashes, ["#client=Acme&project=Law&status=working", "#client=Acme&project=Shop&status=working", "#client=Acme&project=Shop", "#status=working%2Cturn", "#status=working", "#client=&status=turn", "#status=turn"])

    def test_two_projects_that_read_the_same_are_two_options(self):
        """A name may have a slash. Each option has its own key too, or it would lose the focus to the other when the list is drawn again."""
        runs = [{**STARTED, "id": repo, "repo": f"/{repo}", "ticket": repo, "client": client, "project": project} for repo, client, project in (("one", "A / B", "C"), ("two", "A", "B / C"))]
        options, keys = self.draw("""
const find = (node, isWanted) => (node.childNodes || []).flatMap(child => [...(isWanted(child) ? [child] : []), ...find(child, isWanted)])
show(args, {}, '')
const [menu] = find(byId.main, node => node.attributes?.includes('data-menu="menu-Proyecto"'))
const buttons = find(menu || {}, node => node.tagName === 'BUTTON')
const keyOf = button => button.attributes.split(' aria-pressed=')[0]
answer([buttons.map(button => { button.onclick(); return [button.text.trim().replace(/ +/g, ' '), location.hash] }), new Set(buttons.map(keyOf)).size])""", *runs)
        self.assertEqual(options, [["Todos 2", "#"], ["B / C 1", "#client=A&project=B+%2F+C"], ["C 1", "#client=A+%2F+B&project=C"]])
        self.assertEqual(keys, 3)

    def test_opening_a_task_keeps_the_filter_of_the_last_list(self):
        """The sidebar goes back to the list as it was, with its filter or without any."""
        hashes = self.draw("""
const backFrom = list => {
  for (const hash of [list, '#run=r', '#run=r']) show(args, {}, hash) // the open task is drawn again with every change
  byId.nav.childNodes[0].childNodes[0].onclick()
  return location.hash
}
answer([backFrom('#status=working'), backFrom('#')])""", STARTED)
        self.assertEqual(hashes, ["#status=working", "#"])

    def test_a_run_joins_the_groups_it_connects(self):
        place = {**ATTENDED, "client": "Acme", "project": "Store"}
        web = {**place, "id": "web", "repo": "/web", "ticket": "PR-7", "url": "https://t/LAW-1"}
        api = {**place, "id": "api", "repo": "/api", "ticket": "LAW-1", "url": None}
        groups = self.js("const { groupByTicket } = await import('./model/related.js'); answer(groupByTicket(args).map(group => group.map(run => run.id).sort()))",
                         web, api, {**place, "id": "other", "ticket": "LAW-2"}, {**api, "id": "old", "url": "https://t/LAW-1"})
        self.assertEqual(groups, [["api", "old", "web"], ["other"]])

    def test_the_menu_skips_levels_with_one_thing(self):
        """And marks the line that stands for the page on screen."""
        place = lambda repo, client, project: {"repo": f"/{repo}", "name": repo, "client": client, "project": project}
        repos = [place("api", "Arkus", "Law"), place("web", "Arkus", "Law"), place("kickoff", "Kodim", "Kick"), place("a", "Two", "P1"), place("b", "Two", "P2"), place("loose", None, None)]
        text, *marked = self.draw("""
state.repos = args
const here = hash => { show([], {}, hash); return byId.nav.childNodes.filter(node => / here /.test(node.attributes)).map(node => node.text.trim()) }
show([], {}, '')
answer([byId.nav.childNodes.map(node => node.text.trim().replace(/ +/g, ' ')), ...['', '#client=Kodim', '#client=Kodim&project=Kick&repo=/kickoff', '#client=Arkus', '#client=Arkus&project=Law&repo=/api'].map(here)])""", *repos)
        self.assertEqual(text, ["Todas las tareas", "Law Arkus", "api", "web", "Kick Kodim", "Two", "P1", "P2", "Sin clasificar", "loose"])
        self.assertEqual([[" ".join(x.split()) for x in found] for found in marked], [["Todas las tareas"], ["Kick Kodim"], ["Kick Kodim"], ["Law Arkus"], ["api"]])

    def test_deleting_asks_first_and_says_why_not(self):
        shown = self.draw("""
const { askRemoval, removeRun } = await import('./model/remove.js'), { onChange } = await import('./model/state.js')
const run = args[0], said = [], posts = [], list = () => said.push(byId.main.text)
let reply = { error: 'unsaved', worktree: '/w', files: ['a', 'b', 'c', 'd', 'e'] }
globalThis.fetch = async (url, { method }) => { posts.push([method, url]); return { ok: true, json: async () => reply } }
onChange(draw)
show([run], {}, ''); list()
askRemoval(run, {}); list()
await removeRun(run); list()
reply = { error: 'stuck' }
await removeRun(run); list()
reply = { error: null }
await removeRun(run); list()
answer([said, posts])""", STARTED)
        (before, asked, refused, stuck, gone), posts = shown
        self.assertHides(before, "¿Eliminar")
        self.assertShows(asked, "¿Eliminar T-1 de x?", "No ha terminado")
        self.assertShows(refused, "No se eliminó. Su worktree tiene 5 archivos sin commit", "a, b, c y 2 más")
        self.assertShows(stuck, "El worktree no responde")
        self.assertShows(gone, "Aún no hay tareas aquí")
        self.assertEqual(posts, [["POST", "/api/delete?run=r"]] * 3)

    def test_deleting_warns_while_a_session_may_be_working_on_it(self):
        """Also when the comments wait for an answer: the session of Claude Code is the one that asks."""
        judged = lambda **over: {**ATTENDED, "comments": {"T1": {**JUDGED, "round": None, **over}}}
        waits = "Falta tu respuesta sobre los comentarios"
        cases = [
            ("they wait for an answer", judged(verdict="scope"), pull("T1"), waits, waits, True),
            ("the judge reads them", judged(verdict=None), pull("T1"), "Revisando los comentarios del PR", "Revisando los comentarios del PR", True),
            ("nobody sent the new one", judged(approved=True, round=1), pull("T1", "T2"), "Hay 1 comentario sin revisar en el PR", "Hay 1 comentario sin revisar en el PR", False),
            ("merged before the answer", judged(verdict="scope"), pull("T1", state="MERGED"), "PR unido", waits, False)]
        found = self.draw("""
const { askRemoval } = await import('./model/remove.js')
answer(args[0].map(([run, pull]) => { askRemoval(run, {}); return [show([run], { r: pull }, ''), show([run], { r: pull })] }))""", [[run, pull] for _, run, pull, *_ in cases])
        for (name, _, _, label, title, warns), (shown, page) in zip(cases, found, strict=True):
            with self.subTest(name):
                self.assertShows(shown, "¿Eliminar T-1 de x?", label)
                self.assertShows(page, title)
                self.assertEqual("No ha terminado: si una sesión de Claude Code trabaja en esta tarea, ciérrala antes." in shown, warns)

    def test_the_browser_evidence_starts_with_what_fails(self):
        shown = self.draw("""
const { evidence } = await import('./views/evidence.js')
const check = { at: '2026-01-01T00:00:00Z', down: null, tree_changed: false, services: [{ name: 'app', repo: 'web', at: 'main' }], manual: [{ id: 'AC3', why: 'needs a phone' }],
  results: [{ id: 'AC1', ok: true, video: 'AC1.webm', seconds: 3 }, { id: 'AC2', ok: false, why: 'not there', video: 'AC2.webm', seconds: 3 }] }
answer(textOf(evidence(args[0], 'check-qa.json', check)))""", STARTED)
        self.assertShows(shown, "1 de 2 comprobados", "needs a phone", "web @ main")
        self.assertLess(shown.index("AC2"), shown.index("AC1"))


if __name__ == "__main__":
    unittest.main()
