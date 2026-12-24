// The runs of a place: what is under way and what ended, by project. The repos of one ticket go together in a card.
import { chip, el, refill } from '../lib/dom.js'
import { corrections, dateAndHour } from '../lib/format.js'
import { goTo, isInside } from '../model/address.js'
import { unseenCount, waitingText } from '../model/comments.js'
import { groupByTicket, missingRepos } from '../model/related.js'
import { askRemoval, removalOf, removeRun } from '../model/remove.js'
import { isOpen } from '../model/run.js'
import { currentStatus, isUnderWay } from '../model/situation.js'
import { state } from '../model/state.js'
import { stepText, stepsOf } from '../model/steps.js'
import { missingRepoText } from './pieces.js'

export function drawRunList(place) {
  const runs = state.runs.filter(run => isInside(run, place))
  const groups = groupByTicket(runs)
  const isBusy = group => group.some(run => isUnderWay(run) || missingRepos(run).length)
  refill(
    document.getElementById('main'),
    el('h1', { class: 'spaced' }, titleOf(place)),
    place.client === '' && el('p', HOW_TO_PLACE),
    ...section(place, 'En curso', groups.filter(isBusy)),
    ...section(
      place,
      'Historial',
      groups.filter(group => !isBusy(group)),
    ),
    !runs.length && emptyText(),
  )
}

const HOW_TO_PLACE =
  'Estos repositorios no tienen cliente ni proyecto. Pídelo en Claude Code, desde cualquier carpeta: ' +
  '/konstruct:board pon <repo> en <cliente> / <proyecto>.'

function titleOf(place) {
  const repo = state.repos.find(repo => repo.repo === place.repo)
  return (
    repo?.name || place.project || place.client || ('client' in place ? 'Sin clasificar' : 'Todas las tareas')
  )
}

const emptyText = () =>
  el(
    'p',
    { class: 'empty' },
    'Aún no hay tareas aquí. Ejecuta ',
    el('code', '/konstruct:run <ticket>'),
    ' en el repositorio y el recorrido aparecerá en esta lista.',
  )

const projectOf = ([run]) => [run.client, run.project].filter(Boolean).join(' / ') || 'Sin clasificar'

function section(place, title, groups) {
  if (!groups.length) return []
  const heading = el('h2', { class: 'group' }, `${title} (${groups.length})`)
  const cards = groups => el('div', { class: 'runs' }, ...groups.map(card))
  if ('project' in place || place.client === '') return [heading, cards(groups)] // the title already says it
  const projects = [...new Set(groups.map(projectOf))]
  return [
    heading,
    ...projects.flatMap(project => [
      el('h3', { class: 'place' }, project),
      cards(groups.filter(group => projectOf(group) === project)),
    ]),
  ]
}

// A run alone is one button with its title; several share the title and have a button each.
function card(runs) {
  const [first] = runs
  const missing = runs.flatMap(run => missingRepos(run).map(need => ({ run, need })))
  const { title } = runs.find(run => run.title !== run.ticket) || first // until intake reads it, a run has no title
  const isOneName = runs.every(run => run.ticket === first.ticket)
  const ticket = isOneName ? first.ticket : runs.find(run => !run.adopted)?.ticket
  const heading = el('span', { class: 'heading' }, ticket && el('small', ticket), el('b', title))
  if (runs.length === 1 && !missing.length) return el('div', { class: 'card' }, entry(first, heading))
  const isListed = need => runs.some(run => run.repo === need.repo)
  const needed = !missing.length && runs.find(run => run.needs?.length)
  return el(
    'div',
    { class: 'card' },
    heading,
    ...runs.map(run => entry(run, null, isOneName ? null : run.ticket)),
    ...missing.filter(({ need }) => !isListed(need)).map(({ need }) => missingRow(need)),
    ...missing.map(({ run, need }) => el('p', ...missingRepoText(run, need))),
    needed && el('p', `Une primero ${needed.repo_name}: los demás dependen de su cambio.`),
  )
}

const TRASH =
  '<svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 5h12M7 5V3h4v2M4.5 5l.7 10h7.6l.7-10M7.5 8v4.5M10.5 8v4.5"/></svg>'

// A run with the way to delete it.
function entry(run, heading, ticket) {
  const isAsked = removalOf(run)
  const label = `Eliminar ${run.ticket} de ${run.repo_name}`
  const remove = el('button', {
    class: 'remove',
    'data-key': `remove-${run.id}`,
    'aria-label': label,
    title: label,
    onclick: () => {
      askRemoval(run, {})
      document.querySelector('.entry .confirm')?.scrollIntoView({ block: 'nearest' }) // on a phone it opens below the screen
    },
  })
  remove.innerHTML = TRASH
  return el(
    'div',
    { class: 'entry' },
    row(run, heading, ticket),
    !isAsked && remove,
    isAsked && removalQuestion(run),
  )
}

function row(run, heading, ticket) {
  const { text, tone } = currentStatus(run)
  return el(
    'button',
    { class: 'run', 'data-key': `run-${run.id}`, onclick: () => goTo({ run: run.id }) },
    heading,
    el('span', { class: 'repo-name' }, run.repo_name, ticket && el('small', ticket)),
    el('span', { class: 'standing' }, chip(text, tone), (isOpen(run) || tone === 'running') && progress(run)),
    el(
      'span',
      { class: 'facts-line' },
      unseenCount(run) > 0 && el('span', { class: 'waiting' }, waitingText(run)),
      run.round > 0 && el('span', corrections(run.round)),
      el('span', dateAndHour(run.updated)),
    ),
  )
}

function progress(run) {
  const steps = stepsOf(run)
  const bar = el('span', { class: 'bar', 'aria-hidden': 'true' }, ...steps.map(step => el('i', { class: step.status })))
  return el('span', { class: 'progress' }, bar, stepText(steps))
}

// "Cancelar" has the key of the button that opened this, so it gets the focus: pressing Enter twice deletes nothing.
function removalQuestion(run) {
  const { isSending, trouble } = removalOf(run)
  const title = `¿Eliminar ${run.ticket} de ${run.repo_name}?`
  const disabled = isSending ? '' : null
  const cancel = { 'data-key': `remove-${run.id}`, disabled, onclick: () => askRemoval(run, null) }
  return el(
    'div',
    { class: 'confirm', role: 'group', 'aria-label': title },
    el('h3', title),
    el(
      'p',
      'Se borran de esta máquina su historial, sus informes, sus videos y su worktree. La rama y el PR se quedan. No se puede deshacer.',
    ),
    isUnderWay(run) &&
      el('p', 'No ha terminado: si una sesión de Claude Code trabaja en esta tarea, ciérrala antes.'),
    el(
      'div',
      { class: 'nav' },
      el('button', cancel, 'Cancelar'),
      el(
        'button',
        { class: 'act', disabled, onclick: () => removeRun(run) },
        isSending ? 'Eliminando…' : 'Sí, eliminar',
      ),
    ),
    el('p', { role: 'status' }, trouble),
  )
}

const missingRow = need =>
  el(
    'div',
    { class: 'entry' },
    el(
      'div',
      { class: 'run missing' },
      el('span', { class: 'repo-name' }, need.name),
      el('span', { class: 'standing' }, chip('Falta su PR', 'changes')),
    ),
  )
