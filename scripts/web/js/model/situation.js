// What happens now with a run, and whether the person has something to do.
import { corrections, count, list, uncapitalize } from '../lib/format.js'
import { answersOf } from './answers.js'
import { commentsState, isUnanswered, unseenCount, waitingText } from './comments.js'
import { stageName } from './labels.js'
import { mergeOffer, stopText } from './merge.js'
import { missingRepos, missingText, relatedRuns } from './related.js'
import { isDraft, isOverWithoutPull, reviewProgress } from './review.js'
import { commentsOf, isOfOthers, isOpen, isSafe, needsPermission, stagesOf } from './run.js'
import { pullOf } from './state.js'
import { currentStep } from './steps.js'

// { kind, tone, title }. Null when a delivered run only waits for its review, which has its own panel.
export function situationOf(run) {
  if (run.status === 'abandoned') return { kind: 'abandoned', tone: 'pending', title: 'Abandonada' }
  if (run.status === 'blocked') {
    const stage = blockedStage(run)
    return {
      kind: 'blocked',
      tone: 'blocked',
      title: `Detenida${stage ? ` en ${stageName(stage)}` : ''}: te necesita`,
    }
  }
  if (needsPermission(run)) {
    return { kind: 'permission', tone: 'changes', title: 'Falta tu permiso para subir las correcciones' }
  }
  if (run.status === 'running') return { kind: 'working', tone: 'running', title: workText(run) }

  const comments = commentsState(run)
  if (comments?.tone === 'running') {
    return { kind: 'judging', tone: 'running', title: 'Revisando los comentarios del PR' }
  }
  if (comments?.tone === 'changes') {
    const hasNew = unseenCount(run) > 0 && !commentsOf(run).some(isUnanswered)
    return hasNew
      ? { kind: 'unsent', tone: 'changes', title: `Hay ${waitingText(run)} en el PR` }
      : { kind: 'unanswered', tone: 'changes', title: 'Falta tu respuesta sobre los comentarios' }
  }
  if (run.status === 'done' && !run.classification) {
    return { kind: 'nothing', tone: 'pending', title: 'No tienes nada pendiente aquí' }
  }
  return null
}

// --- the lists: every run is in one phase, by who has to do something with it

export const PHASES = { turn: 'Te toca', working: 'En curso', ready: 'Por unir', over: 'Terminadas' }

const PHASE_OF = {
  abandoned: 'over',
  blocked: 'turn',
  permission: 'turn',
  working: 'working',
  judging: 'working',
  unsent: 'turn',
  unanswered: 'turn',
}

const ENDED = {
  MERGED: { phase: 'over', text: 'PR unido', tone: 'done' },
  CLOSED: { phase: 'over', text: 'PR cerrado sin unir', tone: 'abandoned' },
}
const endOf = run => run.status === 'done' && ENDED[pullOf(run)?.state]

// { phase, text, tone }: where the run is now.
export function currentStatus(run) {
  const missing = missingRepos(run)
  if (endOf(run) && !missing.length) return endOf(run)
  const { kind, tone, title } = situationOf(run) || {}
  if (kind in PHASE_OF) return { phase: PHASE_OF[kind], text: title, tone }
  if (missing.length) {
    const isWorking = other => situationOf(other)?.tone === 'running'
    const isOnItsWay = need => relatedRuns(run).some(other => other.repo === need.repo && isWorking(other))
    return { phase: missing.every(isOnItsWay) ? 'working' : 'turn', text: missingText(run), tone: 'changes' }
  }
  return isOfOthers(run) ? { phase: 'over', text: 'PR de otros', tone: 'pending' } : reviewStatus(run)
}

function reviewStatus(run) {
  if (!isSafe(run)) {
    const total = run.guide?.length
    if (!total) return { phase: 'turn', text: 'Falta tu revisión', tone: 'changes' }
    const { left, fixes } = reviewProgress(run, answersOf(run))
    if (left) {
      const points = left === total ? count(total, 'punto', 'puntos') : `${left} de ${total} puntos`
      return { phase: 'turn', text: `Falta tu revisión: ${points}`, tone: 'changes' }
    }
    if (fixes) return { phase: 'turn', text: `Falta pedir ${corrections(fixes)}`, tone: 'changes' }
  }
  if (isOverWithoutPull(run)) return { phase: 'over', text: 'Entregada sin PR', tone: 'done' }
  const stop = stopText(run) || (isDraft(run) && 'Todavía es un borrador.')
  if (stop) return { phase: 'ready', text: `Por unir: ${uncapitalize(stop).slice(0, -1)}`, tone: 'changes' }
  // Without an offer the board does not know whether something stops it.
  if (!mergeOffer(run)) return { phase: 'ready', text: 'Falta unir el PR', tone: 'pending' }
  return { phase: 'ready', text: 'Listo para unir', tone: 'done' }
}

// The phase of a ticket is the first one among its runs. With only some phases on screen, the first of those.
export const phaseOf = (runs, phases = Object.keys(PHASES)) =>
  phases.find(phase => runs.some(run => currentStatus(run).phase === phase))

// A session of Claude Code may be working on it, or waiting for the answer about the comments.
export const isUnderWay = run =>
  isOpen(run) || (!endOf(run) && ['judging', 'unanswered'].includes(situationOf(run)?.kind))

export const blockedStage = run => stagesOf(run).find(stage => run.stages[stage].status === 'blocked')

function workText(run) {
  const { crew = [] } = currentStep(run) || {}
  const withStatus = status => crew.filter(member => member.status === status).map(member => member.name)
  const busy = withStatus('running')
  const asking = withStatus('changes')
  const [next] = withStatus('pending')
  if (busy.length) return `En curso: ${list(busy)}`
  if (asking.length) return `${list(asking)}: ${asking.length > 1 ? 'piden' : 'pide'} cambios`
  return next ? `Sigue ${next}` : 'En curso'
}
