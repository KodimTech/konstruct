"""What the page offers once a run is delivered: answer the review, approve the draft and merge."""
import json
import unittest

from support.page import ATTENDED, DELIVERED, PageBase

SAFE = {**ATTENDED, "classification": "safe", "guide": [], "comments": {}, "repo_name": "x", "pr": "https://github.com/a/x/pull/9"}
OFFER = {"stop": None, "base": "main", "method": "SQUASH", "checks": None}


class Review(PageBase):
    """Every answer given: the page says what is next."""

    def answered(self, asks_for_a_fix, state="OPEN", draft=False):
        answers = [{"label": "Yes", "fix": asks_for_a_fix}, {"label": "Works", "fix": False}]
        return self.draw("localStorage['review:r:abc'] = args[1]; answer(show([args[0]], { r: args[2] }))", DELIVERED, json.dumps(answers), {"state": state, "draft": draft, "open": 0})

    def test_a_fix_was_asked_for(self):
        shown = self.answered(True)
        self.assertShows(shown, "Falta pedir 1 corrección", "Ver y copiar el pedido", "Se corrige antes de unir (1)", "Sin cambios (1)", "Tu respuesta: Yes")
        self.assertHides(shown, "Aprobar")
        self.assertHides(self.answered(True, draft=True), "Aprobar")

    def test_nothing_to_fix(self):
        shown = self.answered(False)
        self.assertShows(shown, "No pediste cambios", "Abrir el PR en GitHub")
        self.assertHides(shown, "Ver y copiar el pedido", "Aprobar")

    def test_a_draft_is_approved_here(self):
        shown = self.answered(False, draft=True)
        self.assertShows(shown, "Aprobar")
        self.assertHides(shown, "Abrir el PR en GitHub")

    def test_a_merged_one_asks_for_nothing(self):
        shown = self.answered(True, state="MERGED")
        self.assertShows(shown, "ya está unido")
        self.assertHides(shown, "Ver y copiar el pedido", "Aprobar")


class Merge(PageBase):
    BUTTONS = """
const buttons = node => node.tagName === 'BUTTON' ? [node] : (node.childNodes || []).flatMap(buttons)
const press = name => buttons(byId.main).find(button => button.text === name).onclick()
const names = () => buttons(byId.main).filter(button => ['Unir el PR', 'Cancelar', 'Sí, unir'].includes(button.text)).map(button => button.text)
const open = (run, merge) => show([run], { r: { state: 'OPEN', open: 0, last: {}, merge } })
"""

    def offered(self, run, merge):
        """The text of the page and its merge buttons."""
        return self.draw(self.BUTTONS + "answer([open(...args), names()])", run, merge)

    def test_the_button_only_when_it_can_be(self):
        shown, buttons = self.offered(SAFE, None)  # turned off in this repo
        self.assertHides(shown, "Ya puedes unir")
        self.assertEqual(buttons, [])
        shown, buttons = self.offered(SAFE, {**OFFER, "stop": "order", "repo": "api"})
        self.assertShows(shown, "Une primero api")
        self.assertEqual(buttons, [])
        shown, buttons = self.offered(SAFE, OFFER)
        self.assertShows(shown, "Ya puedes unir el PR.")
        self.assertEqual(buttons, ["Unir el PR"])

    def test_a_stacked_one_says_which_goes_first(self):
        run = {**DELIVERED, "stacked": True, "base": "feat/pay"}
        reviewed = "localStorage['review:r:abc'] = JSON.stringify([{ label: 'Yes', fix: false }, { label: 'Works', fix: false }])\n"
        without, button = self.draw(self.BUTTONS + reviewed + "answer([open(args[0], null), open(args[0], { stop: 'stacked', base: 'feat/pay' })])", run)
        self.assertShows(without, "Se une después de  feat/pay", "Une este PR en GitHub después del de feat/pay.")
        self.assertShows(button, "Todavía no se puede unir. Une primero el PR de feat/pay.")

    def test_asks_before_doing_it(self):
        """One Enter too many merges nothing."""
        question, asked, focused, cancelled, sent, posts, merged = self.draw(self.BUTTONS + """
const { onChange } = await import('./model/state.js'), posts = [], out = []
onChange(draw)
globalThis.setTimeout = () => {}
globalThis.fetch = async (url, options) => (options && posts.push(url), { ok: true, json: async () => options ? { error: null, stop: null } : {} })
open(...args)
press('Unir el PR'); out.push(byId.main.text, names(), buttons(byId.main).find(button => button.html.includes('data-key="merge"')).text)
press('Cancelar'); out.push(names(), posts.length)
press('Unir el PR'); await press('Sí, unir'); out.push(posts, byId.main.text)
answer(out)""", SAFE, OFFER)
        self.assertShows(question, "¿Unir x#9 a main?", "un squash", "no tiene CI")
        self.assertEqual((asked, focused, cancelled, sent, posts), (["Cancelar", "Sí, unir"], "Cancelar", ["Unir el PR"], 0, ["/api/merge?run=r"]))
        self.assertShows(merged, "El PR ya está unido")


if __name__ == "__main__":
    unittest.main()
