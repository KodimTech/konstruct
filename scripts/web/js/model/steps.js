// A run as a person follows it: six steps at most, in the order they happen.
// The comments open a new round, and the permission comes before the push.
import { isUnanswered } from './comments.js'
import { STAGES } from './labels.js'
import { NO_PULL } from './review.js'
import {
  commentsOf,
  endsWithOthers,
  isOfOthers,
  isOpen,
  isPermitted,
  needsPermission,
  owesRetro,
  waitsForFix,
  wasCorrectedNow,
} from './run.js'
import { pullOf } from './state.js'

// `changes` is always the person's turn.
export const STEP_STATUS = {
  pending: 'Pendiente',
  running: 'En curso',
  changes: 'Te toca',
  blocked: 'Detenido',
  done: 'Listo',
  skipped: 'Fuera de konstruct',
}

const isOver = step => step.status === 'done' || step.status === 'skipped'

export function stepsOf(run) {
  const steps = [
    readStep(run),
    writeStep(run),
    reviewStep(run),
    permissionStep(run),
    deliverStep(run),
    mergeStep(run),
  ]
  return markCurrent(run, steps.filter(Boolean))
}

export const currentStep = run => stepsOf(run).find(step => step.here)

// "Paso 2 de 6: Corregir el código". Null when nothing is under way.
export function stepText(steps) {
  const current = steps.findIndex(step => step.here)
  return current < 0 ? null : `Paso ${current + 1} de ${steps.length}: ${steps[current].name}`
}

function readStep(run) {
  const comments = commentsOf(run)
  const judge = comments.length > 0 && {
    name: 'Juez',
    does: 'Decide qué comentarios tienen razón',
    file: 'comments',
    status: comments.some(comment => !comment.verdict) ? 'running' : 'done',
  }
  const isAboutComments = run.adopted || run.ask || comments.some(isUnanswered)
  return crewStep(isAboutComments ? 'Juzgar comentarios' : 'Entender el ticket', [
    ...agents(run, 'intake'),
    judge,
    retro(run),
  ])
}

const writeStep = run =>
  crewStep(run.ask ? 'Corregir el código' : 'Escribir el código', agents(run, 'spec', 'build'))

function reviewStep(run) {
  const crew = agents(run, 'security', 'review', 'verify', 'qa')
  return { ...crewStep('Revisar el cambio', crew), note: '← Si algo falla, vuelve al paso 2.' }
}

// It works before the correction, only when there is something to correct.
function retro(run) {
  const comments = commentsOf(run)
  const hasCorrected = run.ask && comments.some(comment => wasCorrectedNow(run, comment))
  if (!hasCorrected && !comments.some(waitsForFix)) return null
  return {
    name: 'Retro',
    does: 'Busca la causa, dónde más ocurre y cómo evitarla',
    file: 'retro.json',
    status: owesRetro(run) ? 'running' : 'done',
  }
}

function permissionStep(run) {
  if (!run.ask || run.unasked) return null
  const isGiven = run.status === 'done' || isPermitted(run)
  const pending = needsPermission(run) ? 'changes' : 'pending'
  return {
    name: 'Dar tu permiso',
    does: 'Ves qué se corrigió y decides si se sube.',
    status: isGiven ? 'done' : pending,
  }
}

const deliverStep = run => crewStep(run.ask ? 'Subir al PR' : 'Entregar el PR', agents(run, 'approve'))

function mergeStep(run) {
  const step = {
    name: 'Unir el PR',
    does: 'Lo revisas y lo unes tú: los agentes nunca lo hacen.',
    status: 'changes',
    ...mergeOutcome(run),
  }
  return run.status === 'done' || step.isNotYours ? step : { ...step, status: 'pending' }
}

// `isNotYours`: the merge will never be the person's turn, so the step says the same at any moment of the run.
const BY_OTHERS = { isNotYours: true, does: 'Lo revisa y lo une quien lo abrió: los agentes nunca lo hacen.' }

// Null while the merge waits for the person.
function mergeOutcome(run) {
  const pull = pullOf(run)?.state
  const owner = run.adopted ? BY_OTHERS : {}
  if (pull === 'MERGED') return { status: 'done', says: 'Unido', ...owner }
  if (pull === 'CLOSED') return { status: 'skipped', says: 'Cerrado sin unir', ...owner }
  if (run.status === 'done' && !run.pr) {
    return { isNotYours: true, status: 'skipped', says: 'Entregada sin PR', does: NO_PULL }
  }
  const isTheirs = isOpen(run) ? endsWithOthers(run) : isOfOthers(run)
  return isTheirs ? { status: 'skipped', says: 'Lo une quien lo abrió', ...BY_OTHERS } : null
}

// --- the crew of a step

const agents = (run, ...stages) => stages.filter(stage => run.stages[stage]).map(stage => agent(run, stage))

function agent(run, stage) {
  const { status, skipped, started, note } = run.stages[stage]
  return {
    name: STAGES[stage].name,
    does: taskOf(run, stage),
    file: STAGES[stage].doc,
    status: skipped ? 'skipped' : status,
    since: status === 'running' && !skipped ? started : null,
    note,
    warning: stage === 'qa' && run.qa?.down ? 'No pudo abrir la app' : null,
  }
}

function taskOf(run, stage) {
  if (stage === 'intake' && run.adopted) return 'Lee el PR y qué cambia'
  if (stage === 'approve' && run.ask) return 'Hace el commit y lo sube al PR'
  return STAGES[stage].does
}

function crewStep(name, members) {
  const crew = members.filter(Boolean)
  return { name, crew, status: crewStatus(crew.map(member => member.status)) }
}

function crewStatus(statuses) {
  if (statuses.every(status => status === 'done')) return 'done'
  if (statuses.every(status => status === 'skipped')) return 'skipped'
  if (statuses.includes('blocked')) return 'blocked'
  return statuses.includes('running') || statuses.includes('changes') ? 'running' : 'pending'
}

// Only one step is under way. What comes after it belongs to an earlier delivery.
function markCurrent(run, steps) {
  const current = run.status === 'abandoned' ? -1 : steps.findIndex(step => !isOver(step))
  if (current < 0) return steps
  const asPending = item => ({ ...item, status: item.status === 'skipped' ? 'skipped' : 'pending' })
  return steps.map((step, i) => {
    if (i < current || step.isNotYours) return step
    if (i > current) return { ...asPending(step), says: null, crew: step.crew?.map(asPending) }
    return { ...step, here: true, status: step.status === 'pending' ? 'running' : step.status }
  })
}
