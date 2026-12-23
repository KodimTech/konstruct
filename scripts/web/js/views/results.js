// "Resultados por etapa": what each agent reached, with the documents it left.
import { el } from '../lib/dom.js'
import { inline } from '../lib/markdown.js'
import { FILES, STAGES } from '../model/labels.js'
import { stagesOf } from '../model/run.js'
import { stageResult } from '../model/stage-result.js'
import { opener } from './pieces.js'

const filesOf = stage => [STAGES[stage].doc, ...STAGES[stage].extra]

// Everything with a place of its own: the review guide opens from its panel, not from here.
const PLACED = ['guide.json', 'guide-code.json', ...Object.keys(STAGES).flatMap(filesOf)]

export function results(run) {
  const groups = stagesOf(run)
    .map(stage => stageGroup(run, stage))
    .filter(Boolean)
  const others = run.files.filter(file => !PLACED.includes(file))
  if (others.length) groups.push(el('div', el('h3', 'Otros'), fileButtons(run, others)))
  if (!groups.length) return [el('p', { class: 'meta' }, 'Los agentes todavía no han escrito nada.')]
  return [el('div', { class: 'files' }, ...groups)]
}

function stageGroup(run, stage) {
  const files = filesOf(stage).filter(file => run.files.includes(file))
  if (!files.length) return null
  const { status, note } = run.stages[stage]
  const isFromBefore = run.round > 0 && status === 'pending'
  const result = stageResult(run, stage)
  const hasNote = note && ['done', 'changes'].includes(status)
  return el(
    'div',
    { class: status },
    el(
      'h3',
      el('span', { class: 'dot' }),
      el('span', STAGES[stage].name, isFromBefore && el('small', 'de la vuelta anterior')),
    ),
    el(
      'div',
      result && el('p', { class: `got ${isFromBefore ? '' : result.tone}` }, result.text),
      hasNote && el('p', { class: 'told' }, ...inline(note)),
      fileButtons(run, files),
    ),
  )
}

const fileButtons = (run, files) =>
  el(
    'div',
    { class: 'proof' },
    ...files.map(file => opener(run, file, { title: file }, el('span', FILES[file] || file))),
  )
