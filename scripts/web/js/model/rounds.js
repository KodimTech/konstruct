// The events of a run, told as rounds of work and as the deliveries that those rounds make.
//
// round:  { number, at, end, rows }
// row:    one pass through a stage { stage, kind, at, started, ended, text, check }, or any other event as it came.
// repair: the row that opens a round { …event, from, by, judged }: who sent the work back.
import { STATUS } from './labels.js'

// People may answer days after the work ended.
const ADDED_LATER = ['comments', 'verdicts', 'lessons', 'decision', 'resolved']
const NOT_TOLD = ['created', 'branch']

export function roundsOf(events) {
  const rounds = []
  for (const event of events) {
    if (rounds.at(-1)?.number !== event.round) rounds.push({ number: event.round, at: event.at, rows: [] })
    const round = rounds.at(-1)
    if (!ADDED_LATER.includes(event.kind)) round.end = event.at
    addEvent(round, event, rounds.at(-2))
  }
  return rounds
}

function addEvent({ rows }, event, previous) {
  const { kind, stage, at, text } = event
  const pass = rows.findLast(row => row.started && row.stage === stage && !row.ended)
  if (kind === 'running') rows.push({ stage, kind, at, started: at })
  else if (pass && kind.startsWith('check:')) pass.check = event
  else if (pass && STATUS[kind]) Object.assign(pass, { kind, text, ended: at })
  else if (kind === 'repair') rows.push({ ...event, ...senderOf(event, previous?.rows || []) })
  else if (!NOT_TOLD.includes(kind)) rows.push({ ...event })
}

// Who sent the work back. `from`: the stages that asked for changes in the round before, or the one that stopped it.
// `by`: when nobody in the line did, 'comments', 'review' (of what was delivered) or 'user' (when asked for the push).
function senderOf(repair, before) {
  const asked = stagesThatAsked(before)
  const from = asked.length ? asked : before.filter(row => row.started).slice(-1)
  const [last] = from
  if (asked.length || last?.kind !== 'done') return { from, by: null }
  const judged = before
    .slice(before.indexOf(last))
    .findLast(row => row.kind === 'verdicts' && /applies|other_fix|scope|later/.test(row.text))
  if (judged) return { from, by: 'comments', judged: judged.text }
  if (last.stage === 'approve') return { from, by: 'review' }
  return { from, by: repair.text.includes(' — user: ') ? 'user' : null }
}

// The stages whose last word in a round was to ask for changes.
export function stagesThatAsked(rows) {
  const comesBack = (row, i) => rows.some((other, j) => j > i && other.started && other.stage === row.stage)
  return rows.filter((row, i) => row.started && row.kind === 'changes' && !comesBack(row, i))
}

export const repairOf = round => round.rows.find(row => row.kind === 'repair')
export const lastPassOf = round => round.rows.findLast(row => row.started)
export const repairsOf = run => roundsOf(run.events).map(repairOf).filter(Boolean)

// A delivery is the rounds until the pull request is ready.
// Only people start another one: with their review or their comments.
export function deliveriesOf(events) {
  const deliveries = []
  for (const round of roundsOf(events)) {
    const by = repairOf(round)?.by
    if (!deliveries.length || by === 'comments' || by === 'review') deliveries.push({ by, rounds: [] })
    deliveries.at(-1).rounds.push(round)
  }
  return deliveries
}
