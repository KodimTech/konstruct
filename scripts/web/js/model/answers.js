// The answers to a review live with the run, so every browser shows the same.
// They belong to one version of the code: another one starts again.
// This browser only keeps what the board has not confirmed yet, so a lost connection loses nothing.
import { state } from './state.js'

const keyOf = run => `review:${run.id}:${run.guide_tree}`

export function unsentAnswers(run) {
  try {
    return JSON.parse(localStorage[keyOf(run)])
  } catch {
    return {}
  }
}

export function answersOf(run) {
  const stored = state.runs.find(other => other.id === run.id)?.answers
  return { ...stored, ...unsentAnswers(run) }
}

// What tells if a review on screen is still the same.
export const answersVersion = run => JSON.stringify([run.guide_tree, answersOf(run)])

export function saveAnswer(run, step, given) {
  const answer = { ...answersOf(run)[step], ...given }
  localStorage[keyOf(run)] = JSON.stringify({ ...unsentAnswers(run), [step]: answer })
}

let sending = false

export async function sendAnswers() {
  if (sending) return
  sending = true
  const tried = new Set()
  const next = () => pendingRequests().find(({ url, body }) => !tried.has(url + body))
  try {
    let request
    while ((request = next())) {
      tried.add(request.url + request.body)
      await fetch(request.url, { method: 'POST', body: request.body, keepalive: true })
    }
  } catch {} // the next poll tries again
  sending = false
}

const pendingRequests = () =>
  state.runs.flatMap(run =>
    Object.entries(unsentAnswers(run))
      .filter(([step]) => run.guide?.[step])
      .map(([step, answer]) => ({
        url: `/api/answer?${new URLSearchParams({ run: run.id, tree: run.guide_tree, step })}`,
        body: JSON.stringify(answer),
      })),
  )

// Forgets here what the board already shows. True if there was something.
export function forgetStoredAnswers() {
  let forgot = false
  for (const run of state.runs) {
    const mine = Object.entries(unsentAnswers(run))
    const left = mine.filter(
      ([step, answer]) => JSON.stringify(answer) !== JSON.stringify(run.answers?.[step]),
    )
    if (left.length === mine.length) continue
    forgot = true
    if (left.length) localStorage[keyOf(run)] = JSON.stringify(Object.fromEntries(left))
    else delete localStorage[keyOf(run)]
  }
  return forgot
}
