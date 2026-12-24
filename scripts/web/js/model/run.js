// What the state of a run means.
import { list } from '../lib/format.js'
import { STAGES, STATUS, stageName } from './labels.js'
import { missingRepos } from './related.js'
import { pullOf } from './state.js'

export const stagesOf = run => Object.keys(STAGES).filter(stage => run.stages[stage]) // not every repo has QA
export const isOpen = run => run.status === 'running' || run.status === 'blocked'
export const commentsOf = run => Object.values(run.comments || {})
export const wasCorrectedNow = (run, comment) => comment.round >= run.reopened

// --- the permission: what was fixed for the comments is reviewed, and only the user can let it out.

export const reviewsPassed = run =>
  ['security', 'review', 'qa'].every(stage => !run.stages[stage] || run.stages[stage].status === 'done')

export const isPermitted = run => Boolean(run.permit) && run.permit === run.tree

// The retro looks at the comments that were fixed, before the permission.
export function owesRetro(run) {
  const hasCorrected = commentsOf(run).some(comment => wasCorrectedNow(run, comment))
  return hasCorrected && !run.lessons?.some(lesson => lesson.round === run.round)
}

export const needsPermission = run =>
  Boolean(run.ask) &&
  run.status === 'running' &&
  !isPermitted(run) &&
  run.stages.approve.status === 'pending' &&
  reviewsPassed(run) &&
  !owesRetro(run)

// --- the run in a few words

function activeStage(run) {
  const withStatus = status => stagesOf(run).filter(stage => run.stages[stage].status === status)
  return (
    withStatus('blocked')[0] ||
    withStatus('running')[0] ||
    withStatus('changes')[0] ||
    withStatus('done').at(-1) ||
    'intake'
  )
}

export function statusText(run) {
  if (run.status === 'abandoned') return 'Abandonada'
  if (run.status === 'done') {
    if (run.adopted && !run.classification) return 'PR de otros'
    const missing = missingRepos(run)
    if (missing.length) return `Espera a ${list(missing.map(need => need.name))}`
    return run.classification === 'safe' ? 'Seguro para merge' : 'Revisión humana'
  }
  if (needsPermission(run)) return 'Espera tu permiso para el push'
  const stage = activeStage(run)
  return `${stageName(stage)}: ${STATUS[run.stages[stage].status].toLowerCase()}`
}

export function statusTone(run) {
  if (run.status === 'done') return isSafe(run) ? 'done' : 'changes'
  return needsPermission(run) ? 'changes' : run.status
}

// Where the run is now: also what became of its pull request once delivered.
export function currentStatus(run) {
  const pull = run.status === 'done' && !missingRepos(run).length && pullOf(run)?.state
  if (pull === 'MERGED') return { text: 'PR unido', tone: 'done' }
  if (pull === 'CLOSED') return { text: 'PR cerrado sin unir', tone: 'abandoned' }
  return { text: statusText(run), tone: statusTone(run) }
}

export const isSafe = run => run.classification === 'safe' && !missingRepos(run).length
