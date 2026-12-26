// A delivered run: whether it can be merged or a person has to review it, and how that review goes.
import { el, foldable, link } from '../lib/dom.js'
import { goTo } from '../model/address.js'
import { answersOf } from '../model/answers.js'
import { githubError } from '../model/labels.js'
import { reasonsInWords } from '../model/reasons.js'
import { canMerge, mergeOffer, questionOf } from '../model/merge.js'
import { readPulls } from '../model/pulls.js'
import { missingRepos, missingText } from '../model/related.js'
import {
  answerTone,
  hasAnswer,
  isDraft,
  isMerged,
  isOverWithoutPull,
  NO_PULL,
  readyText,
  reviewProgress,
} from '../model/review.js'
import { isOfOthers, isSafe } from '../model/run.js'
import { situationOf } from '../model/situation.js'
import { change, pullOf, state, unfolded } from '../model/state.js'
import { mergeButton, mergeQuestion } from './merge.js'
import { commentsNotice, stepNumber } from './now-panel.js'

export function reviewPanel(run) {
  if (!run.classification) return null
  // With something else to do now, the panel above already says the step and the comments.
  const isAlone = !situationOf(run)
  const hasGuide = run.classification === 'human' && run.guide?.length > 0
  const { tone, body } = hasGuide ? guidedReview(run) : plainReview(run)
  return el(
    'div',
    { class: `verdict now ${tone}` },
    isAlone && stepNumber(run),
    ...body,
    isAlone && commentsNotice(run),
  )
}

// --- without steps to follow

function plainReview(run) {
  const { tone = 'changes', title, about } = plainText(run)
  const reasons = reasonsInWords(run.reasons)
  const action = canFinishHere(run) ? finishButton(run) : pullLink(run)
  return {
    tone,
    body: [ask(title, about, action), mergeQuestion(run), reasons.length > 0 && reasonList(reasons)],
  }
}

// With nothing for a person to review, the pull request can go in from here.
const canFinishHere = run => isSafe(run) && mergeOffer(run)

function plainText(run) {
  if (isMerged(run)) return { tone: 'done', title: 'El PR ya está unido', about: 'No queda nada por hacer.' }
  if (missingRepos(run).length) {
    return {
      title: missingText(run),
      about: 'Este cambio necesita otro en ese repositorio antes de unirse.',
    }
  }
  if (isSafe(run)) {
    const clean = 'Los agentes no encontraron nada que deba mirar una persona.'
    if (!run.pr) return { tone: 'done', title: 'Entregada sin PR', about: `${clean} ${NO_PULL}` }
    return {
      tone: 'done',
      title: 'Listo para unir',
      about: `${clean}${mergeOffer(run) ? ` ${readyText(run)}` : ''}`,
    }
  }
  if (isOfOthers(run)) {
    return {
      tone: 'pending',
      title: 'La revisión es de quien abrió el PR',
      about: 'Antes de unirlo, tiene que mirar esto:',
    }
  }
  return {
    title: 'Falta que lo revise una persona',
    about: 'Los agentes terminaron, pero esto lo tiene que mirar alguien antes de unir:',
  }
}

// --- with the steps of the guide

function guidedReview(run) {
  const answers = answersOf(run)
  const progress = reviewProgress(run, answers)
  const reasons = reasonsInWords(run.reasons)
  const isFinished = isMerged(run) || (!progress.left && !progress.fixes)
  return {
    tone: isMerged(run) || isOverWithoutPull(run) ? 'done' : 'changes',
    body: [
      ask(
        progress.title,
        progress.about,
        isFinished ? finishButton(run) : continueButton(run, answers, progress),
      ),
      isFinished && mergeQuestion(run),
      ...checklist(run, answers),
      reasons.length > 0 && foldedReasons(run, reasons),
    ],
  }
}

function continueButton(run, answers, { left }) {
  const total = run.guide.length
  const next = left ? run.guide.findIndex((_, i) => !hasAnswer(answers[i])) : total
  const props = {
    class: 'act',
    'data-key': 'review',
    'aria-haspopup': 'dialog',
    onclick: () => goToGuideStep(run, next),
  }
  return el('button', props, continueText(left, total))
}

function continueText(left, total) {
  if (left === total) return 'Empezar la revisión'
  return left ? 'Continuar' : 'Ver y copiar el pedido'
}

export const goToGuideStep = (run, step) => goTo({ run: run.id, file: 'guide.json', step })

const TASKS = {
  decide: 'Decidir: eliges una de las opciones',
  try: 'Probar: sigues los comandos que te da y dices si funciona',
  read: 'Leer: miras un trozo del código y dices si está bien',
}

// The steps by what comes out of them, each answer under its question.
export function checklist(run, answers) {
  const steps = run.guide.map((step, i) => ({ ...step, number: i, answer: answers[i] }))
  const section = (title, belongs) => {
    const found = steps.filter(step => belongs(step.answer))
    if (!found.length) return []
    const items = found.map(step => el('li', stepButton(run, step)))
    return [el('h3', `${title} (${found.length})`), el('ol', { class: 'todo' }, ...items)]
  }
  return [
    ...section('Por responder', answer => !hasAnswer(answer)),
    ...section('Se corrige antes de unir', answer => hasAnswer(answer) && answer.fix),
    ...section('Sin cambios', answer => hasAnswer(answer) && !answer.fix),
  ]
}

const stepButton = (run, { number, kind, title, answer }) =>
  el(
    'button',
    {
      class: answerTone(answer),
      'data-key': `step-${number}`,
      onclick: () => goToGuideStep(run, number),
    },
    el('span', { class: 'dot' }),
    el('span', title, el('small', hasAnswer(answer) ? `Tu respuesta: ${answer.label}` : TASKS[kind])),
    el('small', { class: 'go' }, hasAnswer(answer) ? 'Cambiar' : 'Responder'),
  )

// --- the last step: a draft is approved from here, and merged where the user turned it on. The rest is done in GitHub.

export function finishButton(run) {
  if (isDraft(run)) return approveButton(run)
  if (!canMerge(run)) return pullLink(run)
  return questionOf(run) ? null : mergeButton(run)
}

const pullLink = run => run.pr && link(run.pr, 'Abrir el PR en GitHub', 'act')

function approveButton(run) {
  const note = el('p', { role: 'status' })
  const approve = async () => {
    button.disabled = true
    button.textContent = 'Aprobando…'
    note.textContent = ''
    const { error, detail } = await markReady(run)
    if (error) {
      button.disabled = false
      button.textContent = 'Aprobar'
      note.textContent = `No se pudo aprobar. ${githubError(error)} ${detail || ''}`
      return
    }
    change({ pulls: { ...state.pulls, [run.id]: { ...pullOf(run), draft: false } } })
    readPulls() // whether it can be merged now
  }
  const button = el('button', { class: 'act', 'data-key': 'ready', onclick: approve }, 'Aprobar')
  return el('div', button, note)
}

async function markReady(run) {
  try {
    const response = await fetch(`/api/ready?${new URLSearchParams({ run: run.id })}`, { method: 'POST' })
    return response.ok ? await response.json() : { error: 'other' }
  } catch {
    return { error: 'network' }
  }
}

// --- pieces

const ask = (title, about, action) =>
  el('div', { class: 'ask' }, el('div', el('h2', title), el('p', about)), action)

const reasonList = reasons => el('ul', ...reasons.map(reason => el('li', reason)))

function foldedReasons(run, reasons) {
  const summary = el('summary', { 'data-key': 'because' }, 'Por qué la revisa una persona')
  const details = el('details', { class: 'because' }, summary, reasonList(reasons))
  return foldable(unfolded, `${run.id}/because`, false, details)
}
