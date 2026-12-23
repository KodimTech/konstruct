// The button that merges, and what it asks before doing it.
import { el } from '../lib/dom.js'
import { canMerge, mergeOffer, mergePull, questionOf, setQuestion } from '../model/merge.js'

const METHODS = { MERGE: 'un merge commit', SQUASH: 'un squash', REBASE: 'un rebase' }

export const mergeButton = run =>
  el('button', { class: 'act', 'data-key': 'merge', onclick: () => setQuestion(run, {}) }, 'Unir el PR')

// "Cancelar" has the key of the button that opened this, so it gets the focus: pressing Enter twice merges nothing.
export function mergeQuestion(run) {
  if (!questionOf(run) || !canMerge(run)) return null
  const { base, method, checks } = mergeOffer(run)
  const { isSending, trouble } = questionOf(run)
  const title = `¿Unir ${run.repo_name}#${run.pr.split('/').pop()} a ${base}?`
  const disabled = isSending ? '' : null
  return el(
    'div',
    { class: 'confirm', role: 'group', 'aria-label': title },
    el('h3', title),
    el(
      'p',
      `Se une con ${METHODS[method]} y la cuenta de gh de este board. Desde aquí no se puede deshacer.`,
    ),
    !checks && el('p', 'Este PR no tiene CI: GitHub no ha corrido ningún test.'),
    el(
      'div',
      { class: 'nav' },
      el('button', { 'data-key': 'merge', disabled, onclick: () => setQuestion(run, null) }, 'Cancelar'),
      el(
        'button',
        { class: 'act', disabled, onclick: () => mergePull(run) },
        isSending ? 'Uniendo…' : 'Sí, unir',
      ),
    ),
    el('p', { role: 'status' }, trouble),
  )
}
