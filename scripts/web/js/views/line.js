// The path of a run: its steps in order, with who works in each one.
import { chip, el } from '../lib/dom.js'
import { timeSince } from '../lib/format.js'
import { STATUS } from '../model/labels.js'
import { STEP_STATUS, stepsOf } from '../model/steps.js'
import { opener } from './pieces.js'

export const line = run =>
  el(
    'ol',
    { class: 'line', 'aria-label': 'Recorrido' },
    ...stepsOf(run).map((step, i) => stop(run, step, i + 1)),
  )

const stop = (run, step, number) =>
  el(
    'li',
    { class: `stop ${step.status} ${step.here ? 'here' : ''}`, 'aria-current': step.here ? 'step' : null },
    el('i', { 'aria-hidden': 'true' }, step.status === 'done' ? '✓' : number),
    el('b', step.name),
    step.here ? chip(STEP_STATUS[step.status], step.status) : el('span', stateText(step)),
    step.crew ? el('div', crewList(run, step.crew), loopNote(step)) : el('p', step.does),
  )

function stateText({ says, crew, status }) {
  if (says) return says
  const isYours = !crew && status === 'pending'
  return isYours ? 'Te tocará' : STEP_STATUS[status]
}

const loopNote = ({ note, status }) => note && status !== 'skipped' && el('p', { class: 'loop' }, note)

const crewList = (run, crew) =>
  el('ul', { class: 'crew' }, ...crew.map(member => el('li', agentButton(run, member))))

function agentButton(run, { name, does, file, status, since, note, warning }) {
  const warns = status === 'done' && warning
  const news = warns || { changes: 'Pide cambios', blocked: 'Detenido' }[status]
  const canOpen = file === 'comments' || run.files.includes(file)
  const props = {
    class: warns ? 'changes' : status,
    'data-key': `stop-${file}`,
    disabled: canOpen ? null : '',
    title: [STATUS[status] || STEP_STATUS[status], note].filter(Boolean).join(': '),
  }
  const time = since && el('time', { 'data-since': since }, timeSince(since))
  const about = el('small', name, news && ` · ${news}`, time && ' · ', time)
  return opener(run, file, props, el('span', { class: 'dot' }), el('span', does, about))
}
