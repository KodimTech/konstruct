// "Cambios en el código": the pull request with its state, and each file with its threads under their line.
import { chip, el, fill, foldable, link } from '../lib/dom.js'
import { count } from '../lib/format.js'
import { diff } from './diff.js'
import { readAt, runCommand } from './pieces.js'
import { authorOf, message, rulingBox, rulingOf, threadBox, verdictChip } from './threads.js'

const isPerson = comment => comment.kind === 'person'
const isCopilot = comment => comment.kind === 'copilot'

const FILTERS = {
  open: { name: 'Pendientes', thread: thread => !thread.resolved, comment: () => true },
  all: { name: 'Todos', thread: () => true, comment: () => true },
  copilot: { name: 'Copilot', thread: thread => isCopilot(thread.comments[0]), comment: isCopilot },
  person: { name: 'Personas', thread: thread => thread.comments.some(isPerson), comment: isPerson },
}
let filter = 'open'

export function drawPull(session, trouble) {
  const { run, pull, doc, toc } = session
  if (!pull.threads) {
    fill(toc)
    return fill(doc, trouble)
  }
  const threads = pull.threads.filter(FILTERS[filter].thread)
  const talk = pull.talk.filter(FILTERS[filter].comment)
  const conversation =
    talk.length > 0 && el('section', ...talk.map(comment => generalComment(comment, session)))
  const files = pull.files.map(file =>
    fileBox(
      file,
      threads.filter(thread => thread.path === file.path),
      session,
    ),
  )
  const isGone = thread => !pull.files.some(file => file.path === thread.path)
  fill(
    doc,
    el('h1', pull.title),
    trouble,
    header(pull),
    pull.checks?.failed.length > 0 &&
      el('p', { class: 'notice' }, `Fallan: ${pull.checks.failed.map(check => check.name).join(', ')}`),
    unseenNotice(run, pull),
    filterButtons(session),
    conversation,
    ...threads.filter(isGone).map(thread => threadBox(thread, session, 'apart')),
    ...files.map(({ box }) => box),
  )
  fill(
    toc,
    conversation && jumpButton('Conversación', conversation),
    ...files.map(({ file, box, open }) => jumpButton(shortName(file.path, pull.files), box, open, file.path)),
  )
}

// --- the state of the pull request

const header = pull =>
  el(
    'div',
    { class: 'chips' },
    stateChip(pull),
    checksChip(pull.checks),
    pull.decision === 'APPROVED' && chip('Aprobado', 'done'),
    pull.decision === 'CHANGES_REQUESTED' && chip('Piden cambios', 'changes'),
    pull.conflicts && chip('Con conflictos', 'blocked'),
    ...size(pull),
    el('span', link(pull.url, 'Abrir en GitHub')),
    readAt(pull),
  )

function stateChip({ state, draft }) {
  if (state === 'MERGED') return chip('Unido', 'done')
  if (state === 'CLOSED') return chip('Cerrado', 'blocked')
  return draft ? chip('Borrador', 'bot') : chip('Abierto', 'running')
}

function checksChip(checks) {
  if (!checks) return null
  if (checks.state === 'SUCCESS') return chip('CI en verde', 'done')
  return /FAIL|ERROR/.test(checks.state) ? chip('CI en rojo', 'blocked') : chip('CI en curso', 'running')
}

const size = ({ add, del }) => [
  el('span', { class: 'plus' }, `+${add}`),
  el('span', { class: 'minus' }, `−${del}`),
]

function unseenNotice(run, pull) {
  const isUnseen = thread => !thread.resolved && !run.comments?.[thread.id]
  if (run.status !== 'done' || pull.state !== 'OPEN' || !pull.threads.some(isUnseen)) return null
  const text = 'Hay comentarios que nadie ha revisado. Para mandarlos: '
  return el('p', { class: 'notice' }, text, el('code', runCommand(run)))
}

function filterButtons(session) {
  const choose = name => {
    filter = name
    session.unfolded.clear()
    session.redraw()
    session.doc.querySelector('[aria-pressed=true]').focus()
  }
  const buttons = Object.entries(FILTERS).map(([key, { name, thread }]) =>
    el(
      'button',
      { 'aria-pressed': key === filter, onclick: () => choose(key) },
      `${name} (${session.pull.threads.filter(thread).length})`,
    ),
  )
  return el('div', { class: 'chips', role: 'group', 'aria-label': 'Filtrar comentarios' }, ...buttons)
}

// --- the comments outside the code

function generalComment(comment, session) {
  const isNew = session.fresh.has(comment.id)
  const ruling = rulingOf(session.run, comment.id)
  const details = el(
    'details',
    { class: `thread ${comment.kind}` },
    el(
      'summary',
      el('span', `Comentario general de ${authorOf(comment)}`),
      isNew && chip('Nuevo', 'new'),
      verdictChip(ruling),
    ),
    message(comment, session),
    ruling && rulingBox(ruling),
  )
  return foldable(session.unfolded, comment.id, isPerson(comment) || isNew, details)
}

// --- the files

const FEW_FILES = 8
const FEW_LINES = 400

function fileBox(file, threads, session) {
  const open = threads.filter(thread => !thread.resolved).length
  const box = el(
    'details',
    { class: 'file' },
    el(
      'summary',
      el('span', file.from ? `${file.from} → ${file.path}` : file.path),
      open > 0 && chip(count(open, 'pendiente', 'pendientes'), 'changes'),
      ...size(file),
    ),
  )
  const isSmall = session.pull.files.length <= FEW_FILES && file.add + file.del <= FEW_LINES
  foldable(session.unfolded, file.path, threads.length > 0 || isSmall, box)
  // Rows are built when the file opens: a big pull request has thousands.
  const buildRows = () => {
    const isBuilt = box.children.length > 1
    if (box.open && !isBuilt) box.append(...diff(file, threads, session))
  }
  box.ontoggle = buildRows
  buildRows()
  return { file, open, box }
}

function jumpButton(text, box, open = 0, title) {
  const jump = () => {
    if (box.tagName === 'DETAILS') {
      box.open = true
      box.ontoggle()
    }
    box.scrollIntoView()
  }
  return el('button', { title, onclick: jump }, el('span', text), open > 0 && el('b', open))
}

// The name of the file, with its folder when several have the same one.
function shortName(path, files) {
  const nameOf = path => path.split('/').at(-1)
  const folder = path.split('/').at(-2)
  const isRepeated = files.filter(file => nameOf(file.path) === nameOf(path)).length > 1
  return folder && isRepeated ? `${folder}/${nameOf(path)}` : nameOf(path)
}
