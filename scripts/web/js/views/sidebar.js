// The clients, their projects and their repos, each with its number of runs.
import { el } from '../lib/dom.js'
import { goTo, isInside } from '../model/address.js'
import { isOpen } from '../model/run.js'
import { state } from '../model/state.js'

const CHEVRON =
  '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.2 1.5 6.8 5 3.2 8.5"/></svg>'

const folded = new Set(JSON.parse(localStorage.folded || '[]'))

export function setUpSidebar() {
  const toggle = document.getElementById('toggle')
  const show = () => {
    const isClosed = localStorage.sidebar === 'closed'
    document.querySelector('.app').classList.toggle('closed', isClosed)
    toggle.setAttribute('aria-expanded', !isClosed)
    toggle.ariaLabel = toggle.title = isClosed ? 'Mostrar la barra lateral' : 'Ocultar la barra lateral'
  }
  toggle.onclick = () => {
    localStorage.sidebar = localStorage.sidebar === 'closed' ? 'open' : 'closed'
    show()
  }
  show()
}

// `current`: the place on screen.
export function drawSidebar(current) {
  const all = node(current, { kind: 'all', label: 'Todas las tareas', place: {} })
  const clients = namesOf(state.repos, 'client').flatMap(client => clientNodes(current, client))
  document.getElementById('nav').replaceChildren(all, ...clients)
}

function clientNodes(current, client) {
  const place = { client }
  const projects = namesOf(reposIn(place), 'project')
  return group(current, { kind: 'client', label: client || 'Sin clasificar', place }, () =>
    projects.flatMap(project => projectNodes(current, { client, project })),
  )
}

function projectNodes(current, place) {
  const repos = () =>
    reposIn(place)
      .sort((a, b) => a.name.localeCompare(b.name))
      .map(({ name, repo }) => node(current, { kind: 'repo', label: name, place: { ...place, repo } }))
  return place.project ? group(current, { kind: 'project', label: place.project, place }, repos) : repos()
}

const reposIn = place => state.repos.filter(repo => isInside(repo, place))

// In alphabetical order, and what nobody placed ('') at the end.
const namesOf = (repos, key) =>
  [...new Set(repos.map(repo => repo[key] ?? ''))].sort((a, b) => !a - !b || a.localeCompare(b))

const keyOf = place => JSON.stringify(place)

const group = (current, item, inside) => [
  node(current, item, true),
  ...(folded.has(keyOf(item.place)) ? [] : inside()),
]

function node(current, { kind, label, place }, isGroup = false) {
  const runs = state.runs.filter(run => isInside(run, place))
  const open = runs.filter(isOpen)
  const isCurrent = keyOf(place) === keyOf(current)
  // A folded group stands in for what it hides: it is highlighted when you are inside it.
  const isHere = isCurrent || (folded.has(keyOf(place)) && isInside(current, place))
  return el(
    'div',
    { class: `node ${kind} ${isHere ? 'here' : ''} ${toneOf(open)}` },
    isGroup && foldButton(current, label, place),
    el(
      'button',
      { 'aria-current': isCurrent, onclick: () => goTo(place) },
      label,
      open.length > 0 && el('span', { class: 'dot', title: `${open.length} en curso` }),
      el('small', runs.length),
    ),
  )
}

function toneOf(openRuns) {
  if (openRuns.some(run => run.status === 'blocked')) return 'blocked'
  return openRuns.length ? 'running' : ''
}

function foldButton(current, label, place) {
  const key = keyOf(place)
  const isFolded = folded.has(key)
  const toggle = () => {
    if (isFolded) folded.delete(key)
    else folded.add(key)
    localStorage.folded = JSON.stringify([...folded])
    drawSidebar(current)
    document.querySelector(`.fold[data-key="${CSS.escape(key)}"]`).focus()
  }
  const button = el('button', {
    class: 'fold',
    'data-key': key,
    'aria-expanded': !isFolded,
    'aria-label': `${isFolded ? 'Desplegar' : 'Plegar'} ${label}`,
    onclick: toggle,
  })
  button.innerHTML = CHEVRON
  return button
}
