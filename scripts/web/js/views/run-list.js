// The runs of a place, by who has to do something with them, and the filters. The repos of one ticket go together in a card.
import { chip, el, foldable, refill } from '../lib/dom.js'
import { corrections, count, dateAndHour, list, timeSince } from '../lib/format.js'
import { goTo, isInside } from '../model/address.js'
import { unseenCount, waitingText } from '../model/comments.js'
import { groupByTicket, missingRepos } from '../model/related.js'
import { askRemoval, removalOf, removeRun } from '../model/remove.js'
import { isOpen } from '../model/run.js'
import { currentStatus, isUnderWay, PHASES, phaseOf } from '../model/situation.js'
import { pullOf, state, unfolded } from '../model/state.js'
import { stepText, stepsOf } from '../model/steps.js'
import { missingRepoText } from './pieces.js'

// `status`: the phases to show, separated by commas, or nothing for all.
export function drawRunList(place, status) {
  const chosen = Object.keys(PHASES).filter(phase => status?.split(',').includes(phase))
  const phases = chosen.length ? chosen : Object.keys(PHASES)
  const groups = groupsIn(place)
  const shown = groups.filter(group => phaseOf(group, phases))
  refill(
    document.getElementById('main'),
    el('h1', titleOf(place)),
    place.client === '' && el('p', HOW_TO_PLACE),
    el('div', { class: 'filters' }, phaseFilter(place, chosen, groups), projectFilter(place, chosen, phases)),
    ...phases.flatMap(phase =>
      section(
        place,
        PHASES[phase],
        shown.filter(group => phaseOf(group, phases) === phase),
      ),
    ),
    !groups.length && emptyText(),
    groups.length > 0 && !shown.length && nothingFound(place),
  )
}

const groupsIn = place => groupByTicket(state.runs.filter(run => isInside(run, place)))

const nothingFound = place =>
  el(
    'p',
    { class: 'empty' },
    'Ninguna tarea está en los estados elegidos. ',
    el('button', { class: 'open', onclick: () => goTo(place) }, 'Ver todos los estados'),
  )

// --- the filters. They are in the address, so the browser goes back to them.

// A menu stays open when the list is drawn again. It closes with Escape, with a click outside or by choosing a project.
export function setUpFilters() {
  const close = menu => {
    unfolded.delete(menu.dataset.menu)
    menu.open = false
  }
  const openMenus = () => document.querySelectorAll('.menu-filter[open]')
  document.addEventListener('click', ({ target }) => {
    for (const menu of openMenus()) {
      const isInMenu = menu.contains(target)
      if (isInMenu && !target.closest('.closes button')) continue
      close(menu)
      if (isInMenu) menu.querySelector('summary').focus()
    }
  })
  document.addEventListener('keydown', ({ key }) => {
    if (key !== 'Escape') return
    for (const menu of openMenus()) {
      close(menu)
      menu.querySelector('summary').focus()
    }
  })
}

const PHASE_TONES = { turn: 'changes', working: 'running', ready: 'done', over: '' }

// Several at once: each one is added or taken away.
function phaseFilter(place, chosen, groups) {
  const options = Object.entries(PHASES).map(([phase, label]) => {
    const isOn = chosen.includes(phase)
    const next = isOn ? chosen.filter(other => other !== phase) : [...chosen, phase]
    const n = groups.filter(group => phaseOf(group, [phase])).length
    const dot = el('span', { class: `dot ${PHASE_TONES[phase]}` })
    return filterButton({ key: phase, isOn, to: { ...place, ...statusOf(next) } }, dot, label, el('small', n))
  })
  const all = filterButton({ key: 'phase-all', isOn: !chosen.length, to: place }, 'Todos', el('small', groups.length))
  const names = chosen.map(phase => PHASES[phase])
  const value = names.length > 2 ? count(names.length, 'elegido', 'elegidos') : list(names) || 'Todos'
  return filterMenu('Estado', value, '', all, ...options)
}

const statusOf = phases => phases.length > 0 && { status: phases.join() }

// Only the projects with tasks, each with how many it has in the chosen phases. A client on screen marks all of its projects.
function projectFilter(place, chosen, phases) {
  const placeOf = ({ client, project }) => (client ? { client, project: project ?? '' } : { client: '' })
  // By the client and the project apart: "A / B" with "C" and "A" with "B / C" have the same title.
  const projects = [...new Map(state.runs.map(run => [JSON.stringify(placeOf(run)), run]))]
    .map(([key, run]) => ({
      key,
      title: projectOf(run),
      name: run.project || projectOf(run),
      client: run.client,
      place: placeOf(run),
    }))
    .sort((a, b) => !a.client - !b.client || a.name.localeCompare(b.name))
  if (projects.length < 2) return null
  const countIn = place => el('small', groupsIn(place).filter(group => phaseOf(group, phases)).length)
  const isRepeated = ({ name }) => projects.filter(other => other.name === name).length > 1
  const options = projects.map(project => {
    const isOn = 'client' in place && isInside({ ...project.place, repo: place.repo }, place)
    const to = { ...project.place, ...statusOf(chosen) }
    const label = isRepeated(project) ? project.title : project.name
    return filterButton({ key: project.key, isOn, to, title: project.title }, label, countIn(project.place))
  })
  const all = { key: 'project-all', isOn: !('client' in place), to: { ...statusOf(chosen) } }
  const value = 'client' in place ? place.project || place.client || 'Sin clasificar' : 'Todos'
  return filterMenu('Proyecto', value, 'closes', filterButton(all, 'Todos', countIn({})), ...options)
}

function filterMenu(name, value, className, ...buttons) {
  const key = `menu-${name}`
  const props = { class: `menu-filter ${value === 'Todos' ? '' : 'on'}`, 'data-menu': key }
  const summary = el('summary', { 'data-key': key }, el('span', name), el('b', value))
  const options = el(
    'div',
    { class: `options ${className}`, role: 'group', 'aria-label': `Filtrar por ${name.toLowerCase()}` },
    ...buttons,
  )
  return foldable(unfolded, key, false, el('details', props, summary, options))
}

const filterButton = ({ key, isOn, to, title }, ...content) =>
  el(
    'button',
    { 'data-key': `filter-${key}`, 'aria-pressed': isOn, title, onclick: () => goTo(to) },
    ...content,
  )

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

const projectOf = run => [run.client, run.project].filter(Boolean).join(' / ') || 'Sin clasificar'

function section(place, title, groups) {
  if (!groups.length) return []
  const isKnown = 'project' in place || place.client === '' // the title already says the project
  return [
    el('h2', { class: 'group' }, title),
    el('div', { class: 'runs' }, ...groups.map(runs => card(runs, !isKnown && projectOf(runs[0])))),
  ]
}

// A run alone is one button with its title; several share the title and have a button each.
function card(runs, project) {
  const [first] = runs
  const missing = runs.flatMap(run => missingRepos(run).map(need => ({ run, need })))
  const { title } = runs.find(run => run.title !== run.ticket) || first // until intake reads it, a run has no title
  const isOneName = runs.every(run => run.ticket === first.ticket)
  const ticket = isOneName ? first.ticket : runs.find(run => !run.adopted)?.ticket
  const about = [ticket, project].filter(Boolean).join(' · ')
  const heading = el('span', { class: 'heading' }, about && el('small', about), el('b', title))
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
  const { phase, text, tone } = currentStatus(run)
  return el(
    'button',
    { class: 'run', 'data-key': `run-${run.id}`, onclick: () => goTo({ run: run.id }) },
    heading,
    el('span', { class: 'repo-name' }, run.repo_name, ticket && el('small', ticket)),
    el('span', { class: 'standing' }, chip(text, tone), (isOpen(run) || tone === 'running') && progress(run)),
    el(
      'span',
      { class: 'facts-line' },
      unseenCount(run) > 0 && !text.includes(waitingText(run)) && el('span', { class: 'waiting' }, waitingText(run)),
      run.leftover && el('span', { class: 'waiting', title: run.leftover }, 'Worktree sin borrar'),
      run.status === 'done' && run.pr && !pullOf(run) && el('span', 'Sin datos de GitHub'),
      run.round > 0 && el('span', corrections(run.round)),
      phase === 'working'
        ? el('span', 'Última novedad: hace ', el('time', { 'data-since': run.updated }, timeSince(run.updated)))
        : el('span', dateAndHour(run.updated)),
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
