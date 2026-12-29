"""What somebody new finds in the README, what stays in the guides, and that nothing between them is broken."""
import re
import shutil
import subprocess
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from support.base import ROOT
from support.docs import blocks, documents, files, prose, sections

STAGES = ("Intake", "Spec Writer", "Builder", "Security Review", "Code Review", "QA", "Approver")
KEYS = ("allow", "language", "rules", "commands.gate", "human_review", "limits", "worktree", "qa", "companions", "repo.local_only")
PERMISSIONS = ("push", "pr", "pr_ready", "thread_replies", "thread_resolve", "tracker_status", "tracker_comment", "issue_create")
HERE = re.compile(r"https://github\.com/KodimTech/konstruct/(?:blob|tree|raw)/[^/]+/", re.I)

# What the README of 9c1c9a1 explained, each with the words that no honest rewrite can lose. All of one entry go in the same section.
FACTS = {
    "solo código": ["PRD", "MVP"],
    "de dónde nace": ["github.com/lbarroeta/shipit"],
    "el brief usa el formato de Shipit": ["/shipit:task-create"],
    "los tests van antes que el código": ["Spec Writer", "antes (que el|del) código"],
    "cada test falla antes con el mensaje previsto": ["mensaje (previsto|esperado)"],
    "el Builder no toca los tests": [r"spec\.json"],
    "un comando que no corrió ningún test no cuenta": [r"no (corrió|corre|ejecutó) ningún test"],
    "en la última ronda solo lo grave pide otra": ["última", "solo lo grave"],
    "lo que hallan las revisiones se corrige junto": ["Security Review", "hallazgos", "juntos"],
    "con qué revisa el Code Review": ["ponytail-review"],
    "QA graba un video por criterio": ["video por criterio"],
    "QA no abre nada en pantalla": ["Playwright", "sin abrir"],
    "las etiquetas": ["Seguro para merge", "Revisión humana"],
    "el modelo y el esfuerzo": ["`opus`", "`high`"],
    "los agentes nunca hacen merge": ["nunca hacen merge"],
    "los requisitos": [r"Python 3\.10", "macOS", "Linux", "`gh`", "graphify"],
    "graphify se instala y se actualiza": ["graphify", "permiso", "última versión"],
    "cada run tiene su grafo": ["su propio grafo"],
    "Ponytail viene como dependencia": ["Ponytail", "dependencia"],
    "probar sin instalar": ["--plugin-dir"],
    "un ticket por run": ["un ticket por run", "sesión por ticket"],
    "un ticket es un ID, una URL o un archivo": ["/konstruct:run", "markdown"],
    "retomar un run": ["/konstruct:run", "a medias"],
    "run sobre un ticket entregado no cambia nada": ["no cambia nada", "/konstruct:fix"],
    "run ya no recibe la URL de un PR": ["/konstruct:run <URL del PR>"],
    "un juez examina cada comentario": ["juez", "evidencia"],
    "el juez no sabe de quién es": ["juez", "sin saber quién"],
    "qué se ve antes del push": ["veredictos", "respuestas", "retro"],
    "una sola pregunta antes del push": ["una sola vez", "antes del push"],
    "lo que cambia el alcance espera la decisión": ["alcance", "decisión"],
    "la vara de lo que se corrige": [r"worth-fixing\.md"],
    "qué se corrige ahora": ["causa daño", "uso normal", "regla escrita"],
    "un comentario que quedó para después se puede pedir": ["pídelo"],
    "lo que puede esperar queda anotado": ["issue_create", r"pr\.md"],
    "un check del CI nunca espera": ["check del CI nunca espera"],
    "Copilot sin preguntar es opcional": [r"rules\.copilot_fixes", "allowed", "por defecto", "ask"],
    "una tanda solo de Copilot sale sin el sí": ["solo de Copilot", "sin esperar tu sí", "queda para revisión humana"],
    "una palabra de una persona devuelve la pregunta": ["Copilot", "una palabra de una persona"],
    "no activarlo con gente de fuera": ["fuera del equipo"],
    "qué hilos se resuelven": ["hilos", "resuel", "bots"],
    "el hilo de una persona queda abierto": ["queda abierto"],
    "no se cierra si alguien escribió después": ["escribió después"],
    "el idioma de las respuestas": [r"language\.replies", "responde en inglés"],
    "un PR que no hizo konstruct": ["/konstruct:fix <URL del PR>", "adopta", "fork"],
    "de un adoptado no se revisa el resto": ["adopta", "descripción", "nunca abre otro"],
    "sin PR duplicados": ["duplicados", "Closes"],
    "PR apilados": [r"--base <rama>", "Depends on <URL del PR>"],
    "sin la rama base no se crea nada": ["no existe en el remoto"],
    "la base de un run no cambia": [r"--restart --base <rama>", "clean"],
    "cuando se une el PR de la base": ["squash", "tras un rebase", "borras la rama"],
    "si la base se une antes que el apilado se abra": ["antes de que", "donde se unió"],
    "de dónde se lee el CI": ["Semaphore", "CircleCI", "GitHub Actions"],
    "lo que ya fallaba no se toca": ["intermitente", "infraestructura"],
    "el CI no se vuelve a correr sin preguntar": ["nunca vuelve a correr"],
    "si el CI falla después del push": ["CI falla después del push"],
    "los conflictos se resuelven con un merge": ["conflictos", "nunca con un rebase", "push forzado"],
    "los dos lados se contradicen": ["conflicto", "contradicen", "pregunta"],
    "los conflictos siempre preguntan": ["conflicto", "siempre te pregunta antes del push"],
    "ninguna etapa cierra con un conflicto a medias": ["conflicto a medias", "sin commit"],
    "retomar tras unir la base repite la preparación": [r"worktree\.setup", "retomar"],
    "el merge lleva su propio sí": ["su propio sí"],
    "un PR solo atrasado no se toca": ["atrasado"],
    "comentarios en un archivo": [r"comentarios\.md", "formato libre", r"pr\.md"],
    "esos comentarios no tienen hilo": ["no tienen hilo"],
    "correcciones de la revisión propia": ["/konstruct:fix KATHY-142 <qué corregir>"],
    "el retro va antes del arreglo": ["retro", "causa", "misma ronda"],
    "el retro dice quién debió verlo": ["qué etapa debió ver"],
    "sin retro no hay corrección": ["no deja empezar la corrección"],
    "como máximo tres reglas por ronda": ["máximo tres"],
    "una causa que vuelve pide un test o un diseño": ["causa vuelve", "diseño"],
    "el cambio de diseño se pregunta antes": ["diseño", "antes de tocar el código", "solo esos casos"],
    "dónde se escriben las reglas": [r"conventions\.md", r"testing\.md", "checkout principal"],
    "las reglas se enseñan antes y salen con la corrección": ["te las enseña antes", "mismo commit"],
    "las reglas sin push quedan fuera del PR": ["fuera del PR", "el commit es tuyo"],
    "una regla del retro no obliga a revisión humana": ["no obliga por sí sola"],
    "dónde queda la evidencia de QA": ["carpeta `qa`"],
    "un ticket en varios repos": ["un run por repo"],
    "un cambio aquí obliga a otro allí": ["obliga a tocar el front"],
    "intake mira lo que la API ya ofrece": ["la API ya ofrece"],
    "cuándo se detiene": ["regla de negocio", "dependencia sin cumplir", "no convergen"],
    "qué llega al chat": ["clasificación", "guía completa", "cómo va el CI"],
    "el worktree se borra tras unir el PR": ["se borra solo", "teardown", "DATABASE_URL", "bin/rails db:drop"],
    "el teardown no recibe las variables de la sesión": ["variables exportadas", "valor por defecto"],
    "la rama se queda": ["la rama y el historial se quedan"],
    "el chat dice qué worktree quedó": ["GitHub no respondió"],
    "el teardown no ve otros repos en el PATH": ["`PATH`", r"\.konstruct/config\.json", "por su ruta"],
    "borrarlo a mano": [r"konstruct\.py clean --run <run>"],
    "cuándo no se borra": ["trabajo sin commit", "commit sin subir", "comprobación en marcha"],
    "avisar a un bot de Orca": ["Orca", "/konstruct:init avisa al bot", r"~/\.konstruct/notify\.json"],
    "con Orca cerrado el aviso espera": ["Orca está cerrado"],
    "el cliente y el proyecto": [r"~/\.konstruct/projects\.json", "nunca en el repo"],
    "dónde vive el estado": [r"~/\.konstruct/runs/", r"permissions\.additionalDirectories"],
    "el servicio antiguo sigue encendido": [r"tech\.kodim\.konstruct\.board", r"0\.31", "también en Linux", "sigue funcionando"],
    "qué debe verse al quitarlo": [r"tech\.kodim\.konstruct\.board", "no debe responder", "no encuentra algo"],
    "quién lo enciende otra vez": [r"tech\.kodim\.konstruct\.board", "enciende otra vez", "sesiones nuevas"],
    "qué se conserva y qué copia se borra": [r"tech\.kodim\.konstruct\.board", "Tus runs", "KONSTRUCT_HOME"],
    "los idiomas": ["`language`", "artefactos", "commits", "tracker"],
    "las reglas": ["`rules`", "`never`", "migraciones", "dependencias nuevas"],
    "la revisión humana": ["`human_review`", "rutas sensibles", "tamaño máximo"],
    "tests a la vez": ["`parallel`", "base de datos", "puertos"],
    "el worktree": ["`worktree`", "`setup`", "`teardown`", "ignorados"],
    "los servicios de qa": ["`qa`", "servicios", "front"],
    "los otros repos": ["`companions`", "`when`", "`provides`"],
    "carpetas fuera del repo": [r"`repo\.local_only`", "`.konstruct`", "`.kickoff`"],
    "un run no empieza sin todas las respuestas": ["no empieza si falta"],
    "sin push, un commit local": ["`push`", "commit local"],
    "sin pr_ready, un borrador": ["`pr_ready`", "borrador"],
    "init prueba un worktree": ["`init`", "con tu permiso", r"running\.md"],
    "init importa Shipit": [r"\.shipit/", "sin modificarlo"],
    "un run no relaja sus reglas": ["copia de la configuración"],
    "qué necesita QA": ["Node 20", "Chromium"],
    "QA usa los datos de la base local": ["base local", "para una persona"],
    "tras corregir una prueba de QA solo se repite esa": ["solo se repite esa"],
    "puertos fijos": ["puertos fijos", "de una en una"],
    "qué videos se guardan": ["última vuelta", "no salen de tu máquina"],
    "un teardown lento": ["5 minutos por worktree", r"limits\.command_timeout"],
    "los worktrees solo se borran al empezar un run o un fix": ["solo se borran al empezar"],
    "un teardown colgado cuesta en cada inicio": ["colgado", "en cada inicio"],
    "un programa por su nombre puede ser de otro proyecto": ["npm link", r"node_modules/\.bin/prisma"],
    "un worktree borrado a medias": ["git worktree remove --force <ruta>", "git worktree prune", "uncommitted work"],
    "GitHub Enterprise": ["GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "gh auth login --hostname <servidor>"],
    "los worktrees comparten la base de pruebas": ["comparten la base de datos", r"worktree\.setup"],
    "con la base compartida no van dos tickets": ["dos tickets a la vez"],
    "un test flojo puede pasar": ["test flojo"],
    "el costo de un ticket": ["9 líneas", "8 minutos", r"4,31 USD"],
    "también los tickets triviales pasan por todo": ["triviales"],
    "la etiqueta no es una garantía": ["Seguro para merge", "no una garantía"],
    "cómo se comprueba el plugin": [r"tests/run\.sh", r"claude plugin validate \."],
}


def flat(text):
    return " ".join(text.split())


def readme():
    return documents()["README.md"]


def part(title):
    """(what is before that heading of the README, what it covers), down to the next one of its level."""
    m = re.search(rf"(?mi)^(##+) [^\n]*{title}[^\n]*\n", readme())
    if not m:
        return None, None
    end = re.search(rf"(?m)^#{{2,{len(m[1])}}} ", readme()[m.end():])
    return readme()[:m.start()], readme()[m.end():m.end() + end.start() if end else None]


def items(text):
    """Every bullet and numbered step, with its own lines and paragraphs."""
    found, blank, inside = [], False, False
    for line in prose(text).splitlines():
        if re.match(r"\s*(?:[-*+]|\d+[.)])\s", line):
            found.append(re.sub(r"^\s*\S+\s+", "", line))
            inside = True
        elif not line.strip():
            blank = True
            continue
        elif re.match(r"\s*(?:#|\|)", line) or (blank and not line[0].isspace()):
            inside = False
        elif inside:
            found[-1] += " " + line.strip()
        blank = False
    return found


def sentences(text):
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"`[^`]*`", "X", text))
    return [s for s in re.split(r"(?<=[.!?…])[\"'»”)*_]*\s+(?=[\"'«“(*_¿¡]*[A-ZÁÉÍÓÚÑ0-9])|(?<=[.!?…][*_»”\")])\s+", text.strip()) if re.search(r"\w", s)]


def passages(text):
    """What is read at once: each bullet, paragraph, row or heading."""
    return [flat(p) for p in re.split(r"\n\s*\n|\n(?=\s*(?:[-*+|#]|\d+[.)])\s?)", prose(text)) if p.strip()]


def links(text):
    text = re.sub(r"`[^`\n]*`", "`x`", prose(text))
    found = re.findall(r"\]\(\s*<?([^)\s>]+)", text) + re.findall(r"(?m)^\s*\[[^\]]+\]:\s*<?([^\s>]+)", text) + re.findall(r"(?:href|src)=[\"']([^\"']+)", text)
    return [HERE.sub("/", x) for x in found if HERE.match(x) or not re.match(r"[a-z][a-z+.-]*:|//", x, re.I)]


def anchors(text):
    """The ones that GitHub gives to its headings."""
    found = set(re.findall(r"(?:id|name)=[\"']([^\"']+)", text))
    for title in re.findall(r"(?m)^#{1,6} +(.+?)[ #]*$", prose(text)):
        title = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", title)
        slug, n = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-"), 0
        while (name := f"{slug}-{n}" if n else slug) in found:
            n += 1
        found.add(name)
    return found


def target(origin, link):
    """(the file or folder that a link opens, its anchor)."""
    path, _, anchor = urllib.parse.unquote(link).partition("#")
    if not path:
        return origin, anchor
    base = ROOT if path.startswith("/") else (ROOT / origin).parent
    full = Path(re.sub(r"/+$", "", str(base / path.lstrip("/"))))
    parts = []
    for step in full.relative_to(ROOT).parts if full.is_relative_to(ROOT) else ("..",):
        parts = parts[:-1] if step == ".." and parts else [*parts, step]
    return "/".join(parts), anchor


class FirstReading(unittest.TestCase):
    def test_before_installing_it_says_what_it_does_what_you_get_and_what_it_never_does(self):
        before, _ = part("instal")
        self.assertIsNotNone(before, "the README has no section to install it")
        text = flat(prose(before))
        for fact, words in {
            "that it takes a ticket to a pull request": r"ticket.{0,80}pull request",
            "that the pull request comes classified": r"Seguro para merge.*Revisión humana",
            "that its agents never merge": r"nunca hacen merge",
            "that it creates no tickets": r"\b(?:no|ni|nunca|tampoco) crean? (?:\w+ )?tickets?\b",
        }.items():
            with self.subTest(fact):
                self.assertRegex(text, re.compile(words, re.I), f"before installing, the README does not say {fact}")
        diagram = next((b for b in blocks(before) if "→" in b), "")
        for stage in STAGES:
            with self.subTest(stage):
                self.assertIn(stage, diagram, "the diagram of the line lost a stage")
                self.assertIn(stage, text, "the diagram names a stage that nobody explains")


class Install(unittest.TestCase):
    def test_the_commands_work_as_they_are_copied(self):
        """In a shell where `claude` only writes down what it was asked. The real one was tried by hand: see the spec."""
        with tempfile.TemporaryDirectory() as tmp:
            for name in "claude", "git", "gh", "python3", "node":
                (Path(tmp) / name).write_text(f'#!/bin/sh\n[ {name} != claude ] || echo "$*" >> "{tmp}/calls"\n')
                (Path(tmp) / name).chmod(0o755)
            for block in blocks(readme()):
                if re.search(r"(?m)^\W*claude plugin ", block):
                    r = subprocess.run(["/bin/sh", "-ec", block], cwd=tmp, env={"PATH": tmp, "HOME": tmp}, capture_output=True, text=True, timeout=20)
                    self.assertEqual((r.returncode, r.stderr), (0, ""), f"copied as they are, these commands fail:\n{block}")
            calls = (Path(tmp) / "calls").read_text().splitlines()
        install = [c for c in calls if " update " not in f"{c} "]
        self.assertEqual(sorted(install[:2]), ["plugin marketplace add DietrichGebert/ponytail", "plugin marketplace add KodimTech/konstruct"])
        self.assertEqual(install[2:3], ["plugin install konstruct@konstruct"])
        update = [re.sub(r"@konstruct$", "", c) for c in calls if " update " in f"{c} "]
        self.assertIn(update, (["plugin marketplace update konstruct", "plugin update konstruct"], ["plugin marketplace update", "plugin update konstruct"]),
                      "the README does not say how to update the plugin")

    def test_who_installs_graphify_by_hand_gets_the_official_package(self):
        """`graphify`, with one `y`, is a name of somebody else."""
        for name, text in documents().items():
            for p in [*passages(text), *map(flat, blocks(text))]:
                if re.search(r"\buv\b|\bpipx\b|\bpip install\b", p):
                    self.assertIn("graphifyy", p, f"{name} names the installer and not the official package")
                self.assertNotRegex(p, r"\binstall graphify\b", name)


class FirstTicket(unittest.TestCase):
    def test_the_walkthrough_goes_from_an_empty_repo_to_the_comments_of_the_pull_request(self):
        """That it really gets there is for a person: AC3 of the spec."""
        before, steps = part("primer ticket")
        self.assertIsNotNone(steps, "the README has no walkthrough of the first ticket")
        self.assertRegex(before, r"(?mi)^##+ .*instal", "the first ticket comes before installing")
        at = [steps.find(f"/konstruct:{name}") for name in ("init", "run", "fix")]
        self.assertNotIn(-1, at, "the walkthrough misses a command")
        self.assertEqual(at, sorted(at), "the commands are not in the order they are used")
        init, run, fix = (flat(prose(steps[a:b])) for a, b in zip(at, [*at[1:], None]))
        for step, text, words in ("init", init, r"pregunt|entrevist"), ("run", run, r"(?s)(?=.*(?:pregunt|detiene)).*(?:pull request|\bPR\b)"), ("fix", fix, r"(?=.*comentarios).*pregunt"):
            with self.subTest(step):
                self.assertRegex(text, re.compile(words, re.I), f"/konstruct:{step}: when it asks or what it gives is missing")

    def test_the_folders_that_need_permission_are_named_before_running(self):
        """Claude Code asks for each file outside the open folder, and `run` writes in two of them."""
        _, steps = part("primer ticket")
        before = flat(steps[:steps.find("/konstruct:fix")])
        guides = [flat(s) for name, text in documents().items() if name != "README.md" for s in sections(text) if "additionalDirectories" in s]
        self.assertTrue(guides, "no guide says it")
        for where, text, words in [("the walkthrough", before, ()), *(("the guide", g, [r"worktree\.root"]) for g in guides)]:
            for word in (r"permissions\.additionalDirectories", r"~/\.konstruct/runs", r"\.\./worktrees/<", *words):
                with self.subTest(where, word=word):
                    self.assertRegex(text, word, f"{where} does not name the folders that run writes in")

    def test_those_folders_exist_when_the_session_opens(self):
        """Claude Code ignores the ones that do not, also if `run` creates them later: see the round 2 of the spec."""
        places = {name: [p for p in passages(text) if "additionalDirectories" in p] for name, text in documents().items()}
        self.assertTrue(places["README.md"], "the README does not name the setting")
        guides = {name: flat(s) for name, text in documents().items() if name != "README.md" for s in sections(text) if "additionalDirectories" in s}
        for name, text in {"README.md": " ".join(places["README.md"]), **guides}.items():
            for what, words in ("to create them", r"\bcr[eé]a"), ("to open a new session after it", r"sesión nueva|nueva sesión|otra sesión"):
                with self.subTest(name, what=what):
                    self.assertRegex(text, re.compile(words, re.I), f"{name} does not say {what}")
        for name, text in guides.items():
            with self.subTest(name):
                self.assertIn("acceptEdits", text, "the guide does not say in which mode the edits there stop asking")

    def test_the_command_of_the_guide_creates_them(self):
        """Copied as it is, from the repo: the folders of `home()` and `new_worktree` in scripts/konstruct.py."""
        found = [b for name, text in documents().items() if name != "README.md" for s in sections(text) if "additionalDirectories" in s for b in blocks(s) if "mkdir" in b]
        self.assertEqual(len(found), 1, "the guide has no command to create the folders")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            for name in "bin", "person", "code/my shop":
                (tmp / name).mkdir(parents=True)
            for name in "mkdir", "basename", "pwd":
                (tmp / "bin" / name).symlink_to(shutil.which(name))
            r = subprocess.run(["/bin/sh", "-ec", found[0]], cwd=tmp / "code/my shop", env={"PATH": str(tmp / "bin"), "HOME": str(tmp / "person")}, capture_output=True, text=True, timeout=20)
            self.assertEqual((r.returncode, r.stderr), (0, ""), f"copied as it is, it fails:\n{found[0]}")
            for folder in "person/.konstruct/runs", "code/worktrees/my shop":
                self.assertTrue((tmp / folder).is_dir(), f"{folder} is not there")


class Size(unittest.TestCase):
    def test_the_readme_stays_short(self):
        self.assertLessEqual(len(readme().split()), 1200, "words in the README: the detail goes in a guide")

    def test_no_bullet_goes_over_two_sentences(self):
        long = [f"{len(sentences(x))} sentences: {x[:100]}" for x in items(readme()) if len(sentences(x)) > 2]
        self.assertFalse(long, "bullets of the README over two sentences:\n" + "\n".join(long))


class NothingLost(unittest.TestCase):
    def test_every_behaviour_and_limit_is_still_explained(self):
        parts = [flat(s) for text in documents().values() for s in sections(text)]
        lost = [f"{fact}: {words}" for fact, words in FACTS.items() if not any(all(re.search(w, p, re.I) for w in words) for p in parts)]
        self.assertFalse(lost, "no section of the README or of a guide says:\n" + "\n".join(lost))

    def test_every_key_and_permission_has_its_explanation(self):
        """A row, a bullet, a heading or a paragraph that begins with its name."""
        text = "\n".join(documents().values())
        lost = [name for name in (*KEYS, *PERMISSIONS) if not re.search(rf"(?m)^\s*(?:[|*+-]|#+|\d+\.)?\s*\**`{re.escape(name)}`\W.*\w{{3}}", text)]
        self.assertFalse(lost, "nobody explains them")

    def test_no_text_hides_a_push_that_does_not_ask(self):
        """Copilot's fixes, where the repo allows it, and what the user asks for in their own words (tests/test_start.py: `ask` False)."""
        for name in "README.md", "docs/pull-requests.md":
            with self.subTest(name):
                said = [p for p in passages(documents()[name]) if re.search(r"<qué corregir>|tu propia revisión|tus (?:propias )?palabras", p)]
                self.assertTrue([p for p in said if re.search(r"sin (?:otra pregunta|pregunta|espera)|no espera", p) and re.search(r"comentarios", p) and "conflictos" in p],
                                "it does not say that your own correction is pushed without asking, unless comments or conflicts wait for you")
                self.assertFalse([p for p in passages(documents()[name]) if re.search(r"\b(?:solo|únicamente) las (?:correcciones|de) (?:de )?Copilot", p, re.I)], "it says that only Copilot's fixes are pushed without asking")


class Links(unittest.TestCase):
    def test_every_guide_is_reached_from_the_readme(self):
        docs, seen, todo = documents(), set(), ["README.md"]
        while todo:
            seen.add(name := todo.pop())
            todo += {target(name, x)[0] for x in links(docs[name])} & set(docs) - seen
        self.assertGreater(len(docs), 1, "there are no guides")
        self.assertEqual(sorted(set(docs) - seen), [], "no link of the README leads to them")

    def test_the_advanced_case_is_one_link_away(self):
        """A ticket over the branch of another pull request."""
        near = {target("README.md", x)[0] for x in links(readme())} & set(documents()) - {"README.md"}
        self.assertTrue([n for n in near if "--base <rama>" in documents()[n]], f"no guide linked in the README explains --base: {sorted(near)}")

    def test_no_internal_link_is_broken_on_github(self):
        there = files()
        texts = documents() | {n: (ROOT / n).read_text() for n in there if re.match(r"\.konstruct/.*\.md$", n)}
        broken = []
        for name, text in texts.items():
            for link in links(text):
                path, anchor = target(name, link)
                if path not in there and not any(f.startswith(f"{path}/") for f in there):
                    broken.append(f"{name}: {link}: no such file")
                elif anchor and path.endswith(".md") and anchor not in anchors((ROOT / path).read_text()):
                    broken.append(f"{name}: {link}: no such heading")
        self.assertFalse(broken, "\n".join(broken))


class Contract(unittest.TestCase):
    """What .konstruct/ says of these documents. Every agent reads it before it writes."""

    def rules(self, name="conventions.md"):
        return (ROOT / ".konstruct" / name).read_text().splitlines()

    def named(self, line):
        """The documents that a line names, by their path or by their folder."""
        return [n for n in documents() if n in line or ("/" in n and re.search(rf"(?<![\w/.-]){re.escape(n.rpartition('/')[0])}/(?![\w-])", line)) or (n == "README.md" and "README" in line)]

    def test_the_conventions_say_what_goes_in_the_readme_and_what_in_the_guides(self):
        both = [x for x in self.rules() if "README" in x and set(self.named(x)) - {"README.md"}]
        self.assertTrue(both, "conventions.md: no rule names the README and where the guides are")
        change = [x for x in self.rules() if re.search("cambio de comportamiento", x, re.I)]
        self.assertTrue([x for x in change if re.search(r"gu[ií]a", x, re.I) or set(self.named(x)) - {"README.md"}],
                        "conventions.md: a change of behaviour still goes only to the README")

    def test_a_new_key_is_sent_to_the_document_that_explains_them(self):
        rule = next(x for x in self.rules() if "load_config" in x and "clave nueva" in x)
        explains = [n for n in self.named(rule) if all(re.search(rf"(?m)^\W*`{re.escape(k)}`", documents()[n]) for k in KEYS)]
        self.assertTrue(explains, f"the keys are not where conventions.md sends a new one: {rule}")
        if "tabla del README" in rule:
            self.assertIn("README.md", explains)

    def test_the_evidence_of_the_stack_is_where_it_says(self):
        docs, wrong = documents(), []
        for row, proof in ("| Python |", "3.10"), ("| Node |", "Node 20"):
            line = next(x for x in self.rules("stack.md") if x.startswith(row))
            for name, n in re.findall(r"`([\w./-]+\.md)(?::(\d+))?`", line):
                lines = docs.get(name, "").splitlines()
                if proof not in (docs.get(name, "") if not n else (lines[int(n) - 1:int(n)] or [""])[0]):
                    wrong.append(f"{name}{':' + n if n else ''} does not say {proof}")
        self.assertFalse(wrong, "stack.md: " + "; ".join(wrong))

    def test_every_line_it_cites_exists(self):
        docs, wrong = documents(), []
        for path in (ROOT / ".konstruct").glob("*.md"):
            for name, n in re.findall(r"`([\w./-]+\.md):(\d+)", path.read_text()):
                if name in docs or not (ROOT / name).is_file():
                    if not (docs.get(name, "").splitlines()[int(n) - 1:int(n)] or [""])[0].strip():
                        wrong.append(f"{path.name}: {name}:{n}")
        self.assertFalse(wrong, "there is nothing there:\n" + "\n".join(wrong))

    def test_it_knows_where_the_commands_that_the_tests_run_are(self):
        note = next(n for n, text in documents().items() if "launchctl bootout" in text)
        rule = next(x for x in self.rules("testing.md") if "tests/test_plugin.py" in x)
        self.assertIn(note, self.named(rule), "testing.md: the commands of tests/test_plugin.py are not there any more")


if __name__ == "__main__":
    unittest.main()
