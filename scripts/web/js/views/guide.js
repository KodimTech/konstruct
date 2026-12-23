// Your review: what only a person can settle, one step at a time, and the result at the end.
import { chip, el, fill, withKey } from '../lib/dom.js'
import { inline, markdown } from '../lib/markdown.js'
import { excerpt } from '../lib/patch.js'
import { address } from '../model/address.js'
import { answersOf, answersVersion, saveAnswer, sendAnswers } from '../model/answers.js'
import { questionOf } from '../model/merge.js'
import { answerTone, hasAnswer, isMerged, reviewProgress } from '../model/review.js'
import { change, pullOf } from '../model/state.js'
import { diff } from './diff.js'
import { mergeQuestion } from './merge.js'
import { copyButton, runCommand } from './pieces.js'
import { checklist, finishButton, goToGuideStep } from './review-panel.js'

const TASK_NAMES = { decide: 'Decidir', try: 'Probar', read: 'Leer' }

const OPTIONS = {
  try: [
    { label: 'Funciona', fix: false },
    { label: 'Falla', fix: true },
  ],
  read: [
    { label: 'Está bien', fix: false },
    { label: 'Hay que cambiarlo', fix: true },
  ],
}

// `session`: the window that shows it. It is drawn again only if something on screen changed: the answers may come from
// another browser, and the result also depends on the pull request, which may arrive later.
export function showGuide(session, run, text) {
  if (text !== session.text) {
    session.text = text
    session.steps = JSON.parse(text)
    session.drawn = null
  }
  // The step after the last one is the result.
  const current = Math.min(Number(address().step) || 0, session.steps.length)
  const version = versionOf(session, run, current)
  if (session.drawn === version) return
  session.drawn = version
  drawGuide(session, { ...run, guide: session.steps }, current)
}

function versionOf({ steps }, run, current) {
  const isResult = current === steps.length
  return JSON.stringify([current, answersVersion(run), isResult && [pullOf(run), questionOf(run)]])
}

function drawGuide(session, run, current) {
  const step = run.guide[current]
  drawIndex(session.toc, run, current)
  const save = given => {
    saveAnswer(run, current, given)
    session.drawn = versionOf(session, run, current)
    drawIndex(session.toc, run, current)
    change()
    sendAnswers()
  }
  const focused = document.activeElement?.dataset?.key
  fill(session.doc, ...(step ? stepNodes(run, step, current, save) : resultNodes(run)))
  session.doc.scrollTop = 0
  if (focused) withKey(session.doc, focused)?.focus()
}

function drawIndex(toc, run, current) {
  const answers = answersOf(run)
  const titles = [...run.guide.map(step => step.title), 'Resultado']
  const buttons = titles.map((title, i) =>
    el(
      'button',
      {
        class: i < run.guide.length ? answerTone(answers[i]) : null,
        'aria-current': i === current ? 'step' : null,
        onclick: () => goToGuideStep(run, i),
      },
      el('span', { class: 'dot' }),
      el('span', title),
    ),
  )
  fill(toc, ...buttons)
}

const navigation = (run, current, next) =>
  el(
    'div',
    { class: 'nav' },
    current > 0 && el('button', { onclick: () => goToGuideStep(run, current - 1) }, 'Anterior'),
    next,
  )

// --- one step

function stepNodes(run, step, current, save) {
  const isDecision = step.kind === 'decide'
  const isLast = current + 1 === run.guide.length
  const places = (step.where || []).map(place => codeExcerpt(run, place))
  const next = el(
    'button',
    { class: 'act', onclick: () => goToGuideStep(run, current + 1) },
    isLast ? 'Ver el resultado' : 'Siguiente',
  )
  return [
    el(
      'p',
      { class: 'chips' },
      chip(TASK_NAMES[step.kind], 'running'),
      `Paso ${current + 1} de ${run.guide.length}`,
    ),
    el('h1', step.title),
    ...markdown(step.why),
    step.steps?.length > 0 && el('ol', ...step.steps.map(text => el('li', ...inline(text)))),
    ...(isDecision ? [] : places),
    answerForm(step, answersOf(run)[current], save),
    navigation(run, current, next),
    // Before a decision comes the question; the code is there for who wants to look.
    isDecision && places.length > 0 && el('h2', 'El código del que se habla'),
    ...(isDecision ? places : []),
  ]
}

function answerForm(step, answer, save) {
  const options = step.options || OPTIONS[step.kind]
  const note = el('textarea', { id: 'note', rows: 3, oninput: event => save({ note: event.target.value }) })
  note.value = answer?.note || ''
  return el(
    'fieldset',
    el('legend', step.kind === 'decide' ? 'Tu decisión' : 'Resultado'),
    ...options.map((option, i) => optionInput(option, `o${i}`, answer, save)),
    el('label', { for: 'note', class: 'note' }, 'Nota (opcional)'),
    note,
  )
}

function optionInput({ label, fix, recommended }, id, answer, save) {
  const radio = el('input', { type: 'radio', name: 'answer', id, onchange: () => save({ label, fix }) })
  radio.checked = answer?.label === label
  return el(
    'label',
    { for: id },
    radio,
    el('span', ...inline(label)),
    recommended && chip('Recomendado', 'done'),
  )
}

// `place`: "path:12" or "path:12-20". The code was kept with the run: the board cannot read the repo.
function codeExcerpt(run, place) {
  const [, path, from, to] = place.match(/^(.+?):(\d+)(?:-(\d+))?$/) || []
  const lines = from && el('span', to ? `Líneas ${from}–${to}` : `Línea ${from}`)
  const box = el('details', { class: 'file piece' }, el('summary', el('span', path || place), lines))
  box.open = true
  if (path) readExcerpt(run, path, Number(from), Number(to || from)).then(nodes => box.append(...nodes))
  return box
}

async function readExcerpt(run, path, from, to) {
  try {
    const response = await fetch(`/api/file?${new URLSearchParams({ run: run.id, name: 'guide-code.json' })}`)
    const files = response.ok ? await response.json() : {}
    const patch = files[path] && excerpt(files[path], from, to)
    return patch ? diff({ patch }) : [el('p', 'No se pudo leer este archivo.')]
  } catch {
    return [el('p', 'Sin conexión con el board.')]
  }
}

// --- the result

function resultNodes(run) {
  const answers = answersOf(run)
  const progress = reviewProgress(run, answers)
  return [
    el('h1', progress.title),
    el('p', progress.about),
    ...resultActions(run, answers, progress),
    ...checklist(run, answers),
    navigation(run, run.guide.length),
  ]
}

function resultActions(run, answers, { left, fixes }) {
  if (isMerged(run) || (!left && !fixes)) return [finishButton(run), mergeQuestion(run)]
  if (!fixes) return []
  const text = requestText(run, answers)
  return [
    left > 0 &&
      el(
        'p',
        'Si no quieres terminar ahora, puedes pedir ya lo que respondiste: pégalo en Claude Code, en el repositorio.',
      ),
    el('pre', text),
    copyButton(text, 'Copiar el pedido', 'act'),
  ]
}

// What the person pastes in Claude Code to have the corrections made.
function requestText(run, answers) {
  const answered = run.guide
    .map((step, i) => ({ ...step, answer: answers[i] }))
    .filter(step => hasAnswer(step.answer))
  const fixes = answered.filter(step => step.answer.fix)
  const notes = answered.filter(step => !step.answer.fix && step.answer.note?.trim())
  const lineOf = ({ title, where, answer }) => {
    const note = answer.note?.trim()
    return `- ${title}: ${answer.label}.${note ? ` ${note}` : ''}${where?.length ? ` (${where.join(', ')})` : ''}`
  }
  return [
    runCommand(run),
    'Mi revisión. Corrige esto:',
    ...fixes.map(lineOf),
    ...(notes.length ? ['Sin cambios, para que lo sepas:', ...notes.map(lineOf)] : []),
  ].join('\n')
}
