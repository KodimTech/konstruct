// The runs of a place: what is under way and what ended. The repos of one ticket go together in a card.
import { el, fill } from '../lib/dom.js'
import { corrections, date } from '../lib/format.js'
import { goTo, isInside } from '../model/address.js'
import { unseenCount, waitingText } from '../model/comments.js'
import { groupByTicket, missingRepos } from '../model/related.js'
import { isOpen, statusText, statusTone } from '../model/run.js'
import { state } from '../model/state.js'
import { missingRepoText, statusTag } from './pieces.js'

export function drawRunList(place) {
  const runs = state.runs.filter(run => isInside(run, place))
  const groups = groupByTicket(runs)
  const isBusy = group => group.some(run => isOpen(run) || missingRepos(run).length)
  fill(
    document.getElementById('main'),
    el('h1', { class: 'spaced' }, titleOf(place)),
    place.client === '' && el('p', HOW_TO_PLACE),
    ...section('En curso', groups.filter(isBusy)),
    ...section(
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

function section(title, groups) {
  if (!groups.length) return []
  return [el('h2', `${title} (${groups.length})`), el('div', { class: 'runs' }, ...groups.map(card))]
}

function card(runs) {
  const [first] = runs
  const missing = runs.flatMap(run => missingRepos(run).map(need => ({ run, need })))
  if (runs.length === 1 && !missing.length) {
    return row(first, first.title, [first.ticket, first.client, first.project, first.repo_name])
  }
  const isListed = need => runs.some(run => run.repo === need.repo)
  const needed = !missing.length && runs.find(run => run.needs?.length)
  return el(
    'div',
    { class: 'ticket' },
    el('b', first.title),
    el('small', [first.ticket, first.client, first.project].filter(Boolean).join(' · ')),
    ...runs.map(run => row(run, run.repo_name)),
    ...missing.filter(({ need }) => !isListed(need)).map(({ need }) => missingRow(need)),
    ...missing.map(({ run, need }) => el('p', ...missingRepoText(run, need))),
    needed && el('p', `Une primero ${needed.repo_name}: los demás dependen de su cambio.`),
  )
}

function row(run, name, about = []) {
  const separator = about.length ? ' · ' : ''
  return el(
    'button',
    { class: `run ${statusTone(run)}`, onclick: () => goTo({ run: run.id }) },
    el('span', { class: 'dot' }),
    el(
      'div',
      el('b', name),
      about.length > 0 && el('small', about.filter(Boolean).join(' · ')),
      unseenCount(run) > 0 && el('small', { class: 'waiting' }, `${separator}${waitingText(run)}`),
    ),
    el('span', run.classification ? statusTag(run) : statusText(run)),
    el('span', corrections(run.round)),
    el('span', date(run.updated)),
  )
}

const missingRow = need =>
  el(
    'div',
    { class: 'run missing changes' },
    el('span', { class: 'dot' }),
    el('div', el('b', need.name)),
    el('span', 'Falta su PR'),
  )
