// The clients, their projects and their repos, each with its number of tickets.
import { el } from '../lib/dom.js'
import { goTo, isInside } from '../model/address.js'
import { groupByTicket } from '../model/related.js'
import { currentStatus } from '../model/situation.js'
import { state } from '../model/state.js'

const CHEVRON =
  '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.2 1.5 6.8 5 3.2 8.5"/></svg>'

const folded = new Set(JSON.parse(localStorage.folded || '[]'))

export function setUpSidebar() {
  const toggle = document.getElementById('toggle')
  const phone = matchMedia('(max-width: 760px)')
  let isMenuOpen = false // on a phone it is a menu over the tasks: closed until asked for, and again once a place is chosen
  const show = () => {
    const isClosed = phone.matches ? !isMenuOpen : localStorage.sidebar === 'closed'
    document.querySelector('.app').classList.toggle('closed', isClosed)
    toggle.setAttribute('aria-expanded', !isClosed)
    const name = phone.matches ? 'el menú' : 'la barra lateral'
    toggle.ariaLabel = toggle.title = `${isClosed ? 'Mostrar' : 'Ocultar'} ${name}`
  }
  toggle.onclick = () => {
    if (phone.matches) isMenuOpen = !isMenuOpen
    else localStorage.sidebar = localStorage.sidebar === 'closed' ? 'open' : 'closed'
    show()
  }
  const closeMenu = () => {
    isMenuOpen = false
    show()
  }
  document.getElementById('nav').onclick = event => {
    if (!event.target.closest('.fold')) closeMenu()
  }
  const aside = document.querySelector('aside')
  aside.onclick = event => {
    if (event.target === aside) closeMenu() // the shade over the page is part of it
  }
  aside.onkeydown = event => {
    if (event.key !== 'Escape' || !isMenuOpen) return
    closeMenu()
    toggle.focus()
  }
  phone.onchange = show
  show()
}

let kept = {} // the filter by status, which stays when going to another place

// `current`: the place on screen.
export function drawSidebar(current, status) {
  kept = status ? { status } : {}
  const all = node(current, { kind: 'all', label: 'Todas las tareas', place: {} })
  const clients = namesOf(state.repos, 'client').flatMap(client => clientNodes(current, client))
  document.getElementById('nav').replaceChildren(all, ...clients)
}

// A level with a single thing inside says nothing: a client with one project goes on its line, and so does a lone repo.
function clientNodes(current, client) {
  const place = { client }
  const projects = namesOf(reposIn(place), 'project')
  if (projects.length === 1 && projects[0]) return projectNodes(current, { client, project: projects[0] }, client)
  return group(current, { kind: 'client', label: client || 'Sin clasificar', place }, () =>
    projects.flatMap(project => projectNodes(current, { client, project })),
  )
}

function projectNodes(current, place, owner) {
  const found = reposIn(place).sort((a, b) => a.name.localeCompare(b.name))
  const kind = place.project && !owner ? 'repo deep' : 'repo'
  const repos = () => found.map(({ name, repo }) => node(current, { kind, label: name, place: { ...place, repo } }))
  if (!place.project) return repos()
  const item = { kind: owner ? 'client' : 'project', label: place.project, owner, place }
  return found.length === 1 ? [node(current, item)] : group(current, item, repos)
}

const reposIn = place => state.repos.filter(repo => isInside(repo, place))

// In alphabetical order, and what nobody placed ('') at the end.
const namesOf = (repos, key) =>
  [...new Set(repos.map(repo => repo[key] ?? ''))].sort((a, b) => !a - !b || a.localeCompare(b))

const keyOf = place => JSON.stringify(place)

// The page of a client or of a lone repo is also the one of the line that stands for it.
const reposText = place => reposIn(place).map(repo => repo.repo).join()
const isSamePlace = (a, b) =>
  'client' in a && 'client' in b ? reposText(a) === reposText(b) : keyOf(a) === keyOf(b)

const group = (current, item, inside) => [
  node(current, item, true),
  ...(folded.has(keyOf(item.place)) ? [] : inside()),
]

function node(current, { kind, label, owner, place }, isGroup = false) {
  const runs = state.runs.filter(run => isInside(run, place))
  const { tone, title } = newsOf(runs)
  const isCurrent = isSamePlace(place, current)
  // A folded group stands in for what it hides: it is highlighted when you are inside it.
  const isHere = isCurrent || (folded.has(keyOf(place)) && isInside(current, place))
  return el(
    'div',
    { class: `node ${kind} ${isHere ? 'here' : ''} ${tone}` },
    isGroup && foldButton(current, label, place),
    el(
      'button',
      { 'aria-current': isCurrent, onclick: () => goTo({ ...place, ...kept }) },
      el('span', label),
      owner && el('span', { class: 'owner' }, owner),
      tone && el('span', { class: 'dot', role: 'img', title, 'aria-label': title }),
      runs.length > 0 && el('small', groupByTicket(runs).length),
    ),
  )
}

// What waits for the person goes before what the agents do.
function newsOf(runs) {
  const phases = runs.map(run => currentStatus(run).phase)
  if (runs.some(run => run.status === 'blocked')) return { tone: 'blocked', title: 'Hay algo detenido' }
  if (phases.includes('turn')) return { tone: 'changes', title: 'Algo espera por ti' }
  return phases.includes('working') ? { tone: 'running', title: 'En curso' } : { tone: '' }
}

function foldButton(current, label, place) {
  const key = keyOf(place)
  const isFolded = folded.has(key)
  const toggle = () => {
    if (isFolded) folded.delete(key)
    else folded.add(key)
    localStorage.folded = JSON.stringify([...folded])
    drawSidebar(current, kept.status)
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
