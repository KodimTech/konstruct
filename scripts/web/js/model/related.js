// One ticket may change several repos, with a run in each.
import { list } from '../lib/format.js'
import { state } from './state.js'

const sameProject = (a, b) => a.client != null && a.client === b.client && a.project === b.project
const needsRepoOf = (run, other) => run.needs?.some(need => need.repo === other.repo)
const isSameProduct = (a, b) => sameProject(a, b) || needsRepoOf(a, b) || needsRepoOf(b, a)

// An adopted pull request is called PR-7: only its address says which ticket it is for. The rule of `is_same_ticket` in board.py.
const urlOf = run => run.url?.toLowerCase().replace(/\/+$/, '')
const hasSameTicket = (a, b) =>
  a.ticket.toLowerCase() === b.ticket.toLowerCase() || Boolean(a.url && urlOf(a) === urlOf(b))

function isSameTicket(a, b) {
  if (a.repo === b.repo || a.status === 'abandoned' || b.status === 'abandoned') return false
  return hasSameTicket(a, b) && isSameProduct(a, b)
}

// In a list, also what was tried before in the same repo.
const goTogether = (a, b) => hasSameTicket(a, b) && (a.repo === b.repo || isSameProduct(a, b))

export const relatedRuns = run => state.runs.filter(other => isSameTicket(other, run))

// The repos that this change needs and that still have no pull request.
export function missingRepos(run) {
  if (run.status === 'abandoned') return []
  const hasPull = need => relatedRuns(run).some(other => other.repo === need.repo && other.pr)
  return (run.needs || []).filter(need => !need.met && !hasPull(need))
}

export const missingText = run => `Espera a ${list(missingRepos(run).map(need => need.name))}`

// Lists of runs, one for each ticket, with the oldest run first.
export function groupByTicket(runs) {
  let groups = []
  for (const run of runs) {
    const [first, ...rest] = groups.filter(group => group.some(other => goTogether(other, run)))
    if (first) first.push(run, ...rest.flat()) // a run may join groups that had nothing in common until now
    else groups.push([run])
    groups = groups.filter(group => !rest.includes(group))
  }
  const startOf = run => run.created || run.updated
  return groups.map(group => group.sort((a, b) => startOf(a).localeCompare(startOf(b))))
}
