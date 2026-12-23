// One ticket may change several repos, with a run in each.
import { state } from './state.js'

const sameProject = (a, b) => a.client != null && a.client === b.client && a.project === b.project
const needsRepoOf = (run, other) => run.needs?.some(need => need.repo === other.repo)

function isSameTicket(a, b) {
  if (a.repo === b.repo || a.status === 'abandoned' || b.status === 'abandoned') return false
  if (a.ticket.toLowerCase() !== b.ticket.toLowerCase()) return false
  return sameProject(a, b) || needsRepoOf(a, b) || needsRepoOf(b, a)
}

export const relatedRuns = run => state.runs.filter(other => isSameTicket(other, run))

// The repos that this change needs and that still have no pull request.
export function missingRepos(run) {
  if (run.status === 'abandoned') return []
  const hasPull = need => relatedRuns(run).some(other => other.repo === need.repo && other.pr)
  return (run.needs || []).filter(need => !need.met && !hasPull(need))
}

// Lists of runs, one for each ticket, with the oldest run first.
export function groupByTicket(runs) {
  const groups = []
  for (const run of runs) {
    const group = groups.find(group => group.every(other => isSameTicket(other, run)))
    if (group) group.push(run)
    else groups.push([run])
  }
  const startOf = run => run.created || run.updated
  return groups.map(group => group.sort((a, b) => startOf(a).localeCompare(startOf(b))))
}
