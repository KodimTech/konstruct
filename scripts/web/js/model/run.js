// What the state of a run means.
import { STAGES } from './labels.js'
import { missingRepos } from './related.js'

export const stagesOf = run => Object.keys(STAGES).filter(stage => run.stages[stage]) // not every repo has QA
export const isOpen = run => run.status === 'running' || run.status === 'blocked'
export const commentsOf = run => Object.values(run.comments || {})
export const wasCorrectedNow = (run, comment) => comment.round >= run.reopened

// --- the permission: what was fixed for the comments is reviewed, and only the user can let it out.

export const reviewsPassed = run =>
  ['security', 'review', 'verify', 'qa'].every(stage => !run.stages[stage] || run.stages[stage].status === 'done')

export const isPermitted = run => Boolean(run.permit) && run.permit === run.tree

// The judge accepted it, or the user asked for it, and no round has taken it yet.
export const waitsForFix = ({ round, approved, verdict }) =>
  round == null && (approved || (approved == null && ['applies', 'other_fix'].includes(verdict)))

// The retro looks at each comment before it is fixed: once delivered, for the round that has not started.
export function owesRetro(run) {
  const isDelivered = run.status === 'done'
  const first = isDelivered ? run.round + 1 : run.reopened
  const lessons = (run.lessons || []).filter(lesson => lesson.round >= first)
  const isTold = id => lessons.some(lesson => lesson.comments.includes(id))
  const isIts = comment => waitsForFix(comment) || (!isDelivered && wasCorrectedNow(run, comment))
  return Object.entries(run.comments || {}).some(([id, comment]) => isIts(comment) && !isTold(id))
}

// `unasked`: every comment of the round is Copilot's and the repo lets those out, so nobody waits for the user.
export const needsPermission = run =>
  Boolean(run.ask) &&
  !run.unasked &&
  run.status === 'running' &&
  !isPermitted(run) &&
  run.stages.approve.status === 'pending' &&
  reviewsPassed(run) &&
  !owesRetro(run)

export const isSafe = run => run.classification === 'safe' && !missingRepos(run).length

// Whoever opened the pull request reviews and merges it: konstruct only attends its comments, and leaves no guide to follow.
export const endsWithOthers = run => run.adopted && !run.guide?.length && !missingRepos(run).length

// The same, once it is delivered.
export const isOfOthers = run =>
  run.status === 'done' && (endsWithOthers(run) || (!run.classification && !missingRepos(run).length))
