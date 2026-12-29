// The rounds of a run in sentences.
import { count, list, readRatio, uncapitalize } from '../lib/format.js'
import { STATUS, stageName } from './labels.js'
import { lastPassOf, repairOf, stagesThatAsked } from './rounds.js'

const PEOPLE = {
  comments: 'Los comentarios del PR',
  conflicts: 'Los conflictos con la rama base',
  review: 'Tu revisión',
  user: 'Tu decisión',
}

const stageNames = rows => list(rows.map(row => stageName(row.stage)))

const senderName = repair => PEOPLE[repair.by] || stageNames(repair.from) || 'Una revisión'

// The same inside a sentence: the names of the stages keep their capital letter.
export function senderInSentence(repair) {
  const isStage = !PEOPLE[repair.by] && repair.from.length > 0
  return isStage ? senderName(repair) : uncapitalize(senderName(repair))
}

export function sentBackText(repair) {
  const areMany = ['comments', 'conflicts'].includes(repair.by) || (!repair.by && repair.from.length > 1)
  return `${senderName(repair)} ${areMany ? 'lo devolvieron' : 'lo devolvió'} a ${stageName(repair.stage)}`
}

// "Corrección 2: los tests no notaban 3 errores"
export function roundTitle(run, round) {
  const repair = repairOf(round)
  if (!repair) return run.adopted ? 'Qué se encontró en el PR' : 'Primera vuelta'
  return `Corrección ${round.number}: ${problemOf(repair)}`
}

function problemOf({ by, from }) {
  if (by === 'comments') return 'lo que pedían los comentarios del PR'
  if (by === 'conflicts') return 'los conflictos con la rama base'
  if (by === 'review') return 'lo que pediste en tu revisión'
  if (by === 'user') return 'los cambios que pediste'
  const [first] = from
  if (from.length === 1 && first.kind === 'changes') {
    if (first.stage === 'verify') return untestedText(readRatio(first.check?.text))
    if (first.stage === 'security') return 'un problema de seguridad'
    if (first.stage === 'review') return 'un problema en el código'
    if (first.stage === 'qa') return 'algo fallaba en el navegador'
  }
  if (first?.kind === 'blocked') return `${stageName(first.stage)} se había detenido`
  return `lo que pidieron ${stageNames(from)}`
}

function untestedText(ratio) {
  if (!ratio || ratio.ok >= ratio.total) return 'faltaban tests'
  return `los tests no notaban ${count(ratio.total - ratio.ok, 'error', 'errores')}`
}

// How a round ended, to finish the story of it. Null while it is under way.
export function endingText(round) {
  const last = lastPassOf(round)
  if (!last || last.kind === 'running') return null
  if (last.kind === 'blocked') return `se detuvo en ${stageName(last.stage)}`
  const asked = stagesThatAsked(round.rows)
  if (asked.length) return `${stageNames(asked)} ${asked.length > 1 ? 'pidieron' : 'pidió'} cambios`
  if (last.stage === 'approve') return 'entregado'
  if (['security', 'review', 'qa'].includes(last.stage)) return 'pasó las revisiones'
  return `${stageName(last.stage)} terminó`
}

// The same in a tag: { tone, text }. Null before any stage starts.
export function endingTag(round) {
  const last = lastPassOf(round)
  if (!last) return null
  return { tone: last.kind, text: tagText(last, stagesThatAsked(round.rows)) }
}

function tagText(last, asked) {
  if (last.kind === 'done' && last.stage === 'approve') return 'Entregado'
  if (last.kind === 'changes' && asked.length > 1) return `${stageNames(asked)}: piden cambios`
  return `${stageName(last.stage)}: ${STATUS[last.kind].toLowerCase()}`
}
