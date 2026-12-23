// What a stage reached, in words, from what the script counted.
import { count, readRatio } from '../lib/format.js'
import { stagesOf } from './run.js'

const COUNTED = {
  build: {
    check: 'green',
    text: ({ ok, total }) => `Pasan los tests de ${ok} de ${count(total, 'criterio', 'criterios')}`,
  },
  verify: {
    check: 'mutate',
    text: ({ ok, total }) =>
      `Los tests notan ${ok} de ${count(total, 'error sembrado', 'errores sembrados')}`,
  },
  qa: {
    check: 'qa',
    text: ({ ok, total }) =>
      `${ok} de ${count(total, 'criterio se cumple', 'criterios se cumplen')} en el navegador`,
  },
}

const DONE = {
  intake: () => 'Dejó el ticket escrito como brief',
  spec: () => 'Escribió los tests',
  build: () => 'Escribió el código',
  verify: () => 'Puso a prueba los tests',
  security: () => 'Aprobó',
  review: () => 'Aprobó',
  qa: run => run.stages.qa.note || 'Lo probó en el navegador',
  approve: deliveredText,
}

// { tone, text }. Null: the stage has not said anything yet.
export function stageResult(run, stage) {
  const { status, skipped } = run.stages[stage]
  const ratio = lastRatio(run, COUNTED[stage]?.check)
  if (ratio) return { tone: ratio.ok === ratio.total ? 'done' : 'changes', text: COUNTED[stage].text(ratio) }
  if (stage === 'spec' && run.criteria) return { tone: 'done', text: criteriaText(run.criteria) }
  if (skipped) return null
  if (status === 'blocked') return { tone: status, text: 'Se detuvo' }
  if (status === 'changes') return { tone: status, text: 'Pidió cambios' }
  return status === 'done' ? { tone: status, text: DONE[stage](run) } : null
}

function lastRatio(run, check) {
  return check ? readRatio(run.events.findLast(event => event.kind === `check:${check}`)?.text) : null
}

function criteriaText({ tested, manual }) {
  const byHand = manual ? `, ${count(manual, 'se prueba', 'se prueban')} a mano` : ''
  return `${count(tested, 'criterio con test', 'criterios con test')}${byHand}`
}

function deliveredText(run) {
  const verdict = { safe: ': seguro para merge', human: ': pide revisión humana' }[run.classification] || ''
  return `Entregó ${run.pr ? 'el PR' : 'el commit'}${verdict}`
}

// The one that matters most: the first that did not go well, or else the last.
export function mainResult(run) {
  const isFromBefore = stage => run.round && run.stages[stage].status === 'pending'
  const results = stagesOf(run)
    .filter(stage => !isFromBefore(stage))
    .map(stage => stageResult(run, stage))
    .filter(Boolean)
  return results.find(result => result.tone !== 'done') || results.at(-1)
}
