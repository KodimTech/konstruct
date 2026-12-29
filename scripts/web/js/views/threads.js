// A thread of comments, with what the judge said of it and what it taught.
import { chip, el, foldable, link } from '../lib/dom.js'
import { dateAndHour } from '../lib/format.js'
import { inline, markdown, withoutHtml } from '../lib/markdown.js'
import { fateOf, isJudged } from '../model/comments.js'
import { STAGES, VERDICTS } from '../model/labels.js'

const REVIEWS = {
  APPROVED: { text: 'Aprobó', tone: 'done' },
  CHANGES_REQUESTED: { text: 'Pide cambios', tone: 'changes' },
  DISMISSED: { text: 'Descartada', tone: 'bot' },
}

export const authorOf = comment => (comment.kind === 'copilot' ? 'Copilot' : comment.author)

export const rulingOf = (run, id) => {
  const ruling = run.comments?.[id]
  return VERDICTS[ruling?.verdict] ? ruling : null
}

export const verdictChip = ruling =>
  ruling && chip(VERDICTS[ruling.verdict].name, VERDICTS[ruling.verdict].tone)

// `session`: the window that shows it, which knows the run, what is new and what the user unfolded.
// `place`: 'line', under its line of the diff; 'apart', out of the diff; 'list', among all the comments.
export function threadBox(thread, session, place) {
  const known = rulingOf(session.run, thread.id)
  // A check that failed again shows its runs of now: the old verdict would seem to be about it.
  const ruling = known?.kind === 'ci' && !isJudged(thread, known) ? null : known
  const isNew = thread.comments.some(comment => session.fresh.has(comment.id))
  // In the list, a comment with a verdict is told in short and opens only if it needs the person.
  const isBrief = place === 'list' && ruling != null
  const needsPerson = !thread.resolved && (!isBrief || ruling.verdict === 'scope')
  const details = el(
    'details',
    { class: `thread ${threadTone(thread)}` },
    el(
      'summary',
      (thread.resolved || !isBrief) && resolvedChip(thread),
      thread.outdated && chip('Desactualizado', 'bot'),
      verdictChip(ruling),
      el('span', threadTitle(thread, place)),
      isBrief && el('span', { class: 'gist' }, ...inline(ruling.reason)),
      isBrief && ruling.verdict !== 'nothing' && el('span', { class: 'fate' }, ...fateText(ruling)),
    ),
    place !== 'line' && thread.hunk && el('pre', thread.hunk.split('\n').slice(-5).join('\n')),
    ...thread.comments.map(comment => message(comment, session)),
    ruling && rulingBox(ruling),
  )
  return foldable(session.unfolded, thread.id, needsPerson || isNew, details)
}

// The comments outside the code have nothing to resolve: `resolved` is not there.
function threadTone({ resolved }) {
  if (resolved == null) return ''
  return resolved ? 'done' : 'changes'
}

function resolvedChip({ resolved }) {
  if (resolved == null) return null
  return resolved ? chip('Resuelto', 'done') : chip('Pendiente', 'changes')
}

function threadTitle({ comments, path, line, start }, place) {
  const lines = line && (start && start !== line ? `Líneas ${start}–${line}` : `Línea ${line}`)
  const size = comments.length > 1 && `${comments.length} mensajes`
  return [authorOf(comments[0]), place === 'list' && path, lines, size].filter(Boolean).join(' · ')
}

export const message = (comment, session) =>
  el(
    'div',
    { class: 'said' },
    el(
      'div',
      el('b', authorOf(comment)),
      comment.kind === 'bot' && chip('Bot', 'bot'),
      REVIEWS[comment.review] && chip(REVIEWS[comment.review].text, REVIEWS[comment.review].tone),
      session.fresh.has(comment.id) && chip('Nuevo', 'new'),
      comment.at && link(comment.url, dateAndHour(comment.at)),
    ),
    el('div', ...markdown(withoutHtml(comment.body))),
  )

const fateText = ruling => [el('b', 'En qué quedó: '), fateOf(ruling)]

export const rulingBox = ruling =>
  el(
    'div',
    { class: 'ruling' },
    el('p', el('b', 'Veredicto: '), ...inline(ruling.reason)),
    ruling.evidence?.length > 0 && el('p', el('b', 'Evidencia: '), ...evidenceText(ruling.evidence)),
    ruling.fix && el('p', el('b', 'Arreglo propuesto: '), ...inline(ruling.fix)),
    ruling.conflicts_with?.length > 0 && el('p', 'Se contradice con otro comentario.'),
    ruling.verdict !== 'nothing' && el('p', ...fateText(ruling)),
  )

const evidenceText = places => places.flatMap((place, i) => [i > 0 && ', ', el('code', place)])

// Why the line let a comment through, and what would stop the next one.
export function lessonBox({ stage, cause, also, rule, check, design, approved }) {
  const hasProposal = rule || check
  return el(
    'div',
    { class: 'ruling' },
    el('p', el('b', missedBy(stage)), ...inline(cause)),
    also?.length > 0 && el('p', el('b', 'También ocurría en: '), el('code', also.join(', '))),
    rule && el('p', ...ruleText(rule)),
    !rule && check && el('p', el('b', 'Check automático: '), ...inline(check)),
    design && el('p', el('b', 'Volvió a pasar. Cambio de diseño propuesto: '), ...inline(design)),
    hasProposal && approved != null && el('p', approved ? adoptedText(rule) : 'No la aprobaste.'),
  )
}

// Nobody chooses among them any more: the ones declined are of older runs.
const adoptedText = rule =>
  rule ? 'Se añadió a las reglas del repo, con las correcciones.' : 'Va como test con las correcciones, o como ticket.'

function missedBy(stage) {
  if (stage === 'outside') return 'No pasó por konstruct: '
  if (stage === 'none') return 'Ninguna etapa podía verlo: '
  return `Debió verlo ${STAGES[stage]?.name || stage}: `
}

const ruleText = ({ replaces, text, file }) => [
  el('b', replaces ? 'Regla más clara: ' : 'Regla nueva: '),
  ...inline(text.replace(/^\s*- /, '')),
  ' ',
  el('code', file),
]
