// The review of a delivered run: the steps that only a person can settle, and how far the person is.
import { corrections, count } from '../lib/format.js'
import { answersOf, unsentAnswers } from './answers.js'
import { isUnanswered, waitingText } from './comments.js'
import { mergeOffer, mergeText } from './merge.js'
import { missingRepos } from './related.js'
import { commentsOf, isSafe } from './run.js'
import { pullOf } from './state.js'

export const isMerged = run => pullOf(run)?.state === 'MERGED'
export const isDraft = run => pullOf(run)?.state === 'OPEN' && pullOf(run).draft

export const NO_PULL = 'No hay PR que unir.'

export const hasAnswer = answer => Boolean(answer?.label)

export function answerTone(answer) {
  if (!hasAnswer(answer)) return ''
  return answer.fix ? 'changes' : 'done'
}

const isReviewed = run =>
  run.guide?.length > 0 && run.guide.every((_, i) => answerTone(answersOf(run)[i]) === 'done')

// Delivered as a commit, with nothing left for the person: there is no pull request to merge.
export const isOverWithoutPull = run =>
  run.status === 'done' &&
  !run.pr &&
  !missingRepos(run).length &&
  !commentsOf(run).some(isUnanswered) &&
  (isSafe(run) || isReviewed(run))

// `left`: steps without an answer. `fixes`: answers that ask for a change. `title` and `about`: what to do now.
export function reviewProgress(run, answers) {
  const steps = run.guide.map((_, i) => answers[i])
  const left = steps.filter(answer => !hasAnswer(answer)).length
  const fixes = steps.filter(answer => answer?.fix).length
  return { left, fixes, ...reviewText(run, left, fixes) }
}

function reviewText(run, left, fixes) {
  const total = run.guide.length
  if (isMerged(run)) {
    return { title: 'El PR ya está unido', about: 'Lo que falte por corregir va en otro ticket.' }
  }
  if (left === total) {
    return {
      title: `Falta tu revisión: ${count(total, 'punto', 'puntos')}`,
      about:
        'Los agentes terminaron el cambio y ya lo revisaron. ' +
        'Aquí queda solo lo que no pudieron comprobar o no les toca decidir. ' +
        'Al terminar sabrás si se puede unir o qué pedirles que corrijan.',
    }
  }
  if (left) {
    const isSaving = Object.keys(unsentAnswers(run)).length > 0
    return {
      title: `Te ${left === 1 ? 'falta' : 'faltan'} ${left} de ${total}`,
      about: isSaving
        ? 'Guardando tus respuestas…'
        : 'Tus respuestas están guardadas con la tarea: puedes seguir desde otro dispositivo.',
    }
  }
  if (fixes) {
    return {
      title: `Terminaste. Falta pedir ${corrections(fixes)}`,
      about: 'Pega el pedido en Claude Code, en el repositorio. Los agentes lo corrigen y actualizan el PR.',
    }
  }
  return { title: 'Terminaste. No pediste cambios', about: run.pr ? readyText(run) : NO_PULL }
}

// Once nothing is left to review.
export function readyText(run) {
  const waiting = waitingText(run)
  if (isDraft(run)) {
    const notice = waiting ? `El PR tiene ${waiting}. ` : ''
    return `${notice}Al aprobar, deja de ser borrador y queda listo para revisión en GitHub.`
  }
  if (mergeOffer(run)) return `${mergeText(run)}${waiting ? ` Tiene ${waiting}.` : ''}`
  if (waiting) return `Antes de unir el PR, míralo: tiene ${waiting}.`
  return run.stacked ? `Une este PR en GitHub después del de ${run.base}.` : 'Ya puedes unir el PR en GitHub.'
}
