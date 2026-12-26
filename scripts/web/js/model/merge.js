// Merging a pull request from the board, only in the repos where the user turned it on.
// The server decides whether it can be merged, and looks at GitHub again before doing it.
import { githubError } from './labels.js'
import { readPulls } from './pulls.js'
import { change, pullOf, state } from './state.js'

// { stop, repo, base, method, checks }: `stop` says why it cannot be merged yet. Null where the board does not merge.
export const mergeOffer = run => pullOf(run)?.merge
export const canMerge = run => Boolean(mergeOffer(run)) && !mergeOffer(run).stop

const STOPS = {
  closed: () => 'El PR ya no está abierto.',
  review: () => 'Guardando tus respuestas…',
  comments: () => 'Hay comentarios del PR sin atender.',
  missing: ({ repo }) => `Falta el PR de ${repo}.`,
  order: ({ repo }) => `Une primero ${repo}: este cambio depende del suyo.`,
  stacked: ({ base }) =>
    `Une primero el PR de ${base}. Después, este tiene que apuntar a la rama donde se unió aquel.`,
  changed: () => 'Alguien subió cambios después de la revisión: míralos en GitHub.',
  draft: () => 'Todavía es un borrador.',
  conflicts: ({ base }) => `Tiene conflictos con ${base}.`,
  ci_failed: () => 'El CI falla.',
  ci_running: () => 'El CI no ha terminado.',
  changes_requested: () => 'Alguien pidió cambios en GitHub.',
  behind: ({ base }) => `Le faltan los últimos cambios de ${base}.`,
  rules: () => 'Falta algo que piden las reglas del repositorio, como una aprobación.',
  unknown: () => 'GitHub está comprobando si se puede.',
}

// Null when nothing stops it.
export function stopText(run) {
  const offer = mergeOffer(run)
  return offer?.stop ? STOPS[offer.stop](offer) : null
}

export function mergeText(run) {
  const stop = stopText(run)
  return stop ? `Todavía no se puede unir. ${stop}` : 'Ya puedes unir el PR.'
}

// --- the question before merging: { isSending, trouble } while it is on the page

const questions = new Map() // by the id of the run

export const questionOf = run => questions.get(run.id)

export function setQuestion(run, question) {
  if (question) questions.set(run.id, question)
  else questions.delete(run.id)
  change()
}

export async function mergePull(run) {
  setQuestion(run, { isSending: true })
  const { error, detail, stop } = await sendMerge(run)
  if (!error && !stop) {
    questions.delete(run.id)
    return change({ pulls: { ...state.pulls, [run.id]: { ...pullOf(run), state: 'MERGED', merge: null } } })
  }
  await readPulls() // it says why, and after a lost connection it may be merged
  setQuestion(run, error ? { trouble: `No se pudo unir. ${githubError(error)} ${detail || ''}` } : null)
}

async function sendMerge(run) {
  try {
    const response = await fetch(`/api/merge?${new URLSearchParams({ run: run.id })}`, { method: 'POST' })
    return response.ok ? await response.json() : { error: 'other' }
  } catch {
    return { error: 'network' }
  }
}
