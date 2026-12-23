// What happens now with a run, and whether the person has something to do.
import { list } from '../lib/format.js'
import { commentsState, isUnanswered, unseenCount, waitingText } from './comments.js'
import { stageName } from './labels.js'
import { commentsOf, needsPermission, stagesOf } from './run.js'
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
