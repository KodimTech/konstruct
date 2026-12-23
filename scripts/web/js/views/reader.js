// The window that opens over the page: the documents of a run, its report, your review and its pull request, live.
// What it shows is part of the address, so it survives a reload and Back closes it.
import { fill, withKey } from '../lib/dom.js'
import { address, addressOf, goTo } from '../model/address.js'
import { commentsState } from '../model/comments.js'
import { FILES } from '../model/labels.js'
import { pullOf } from '../model/state.js'
import { documentNodes, sectionButtons } from './document.js'
import { showGuide } from './guide.js'
import { showLive } from './live.js'
import { report, scrollToTarget } from './report.js'
import { results } from './results.js'

// Drawn from the run, not from a file.
const VIEWS = {
  results: { title: 'Resultados por etapa', draw: results },
  history: { title: 'Informe', draw: report },
}

const SHOW = { view: showView, comments: showLive, pull: showLive, guide: showText, document: showText }

const dialog = () => document.getElementById('reader')
const part = name => document.getElementById(`reader-${name}`)

// What is open now. Another one starts with each document, so a late answer knows that nobody waits for it.
let session = null

export function setUpReader() {
  part('close').onclick = leave
  part('back').onclick = () => goTo({ run: address().run, file: 'results' })
  dialog().onclick = event => {
    if (event.target === dialog()) leave()
  }
  dialog().onclose = leave // Esc
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) session?.readNow?.()
  })
}

export function showInReader(run, file) {
  const kind = kindOf(run, file)
  if (!kind) {
    endSession()
    dialog().close()
    return
  }
  if (session?.id !== `${run.id}/${file}`) startSession(run, file, kind)
  if (!dialog().open) {
    dialog().openedFrom = document.activeElement?.dataset.key
    dialog().showModal()
    session.doc.focus()
  }
  SHOW[kind](session, run, file)
}

function kindOf(run, file) {
  if (!run || !file) return null
  if (file === 'pr' && run.pr) return 'pull'
  if (file === 'comments' && commentsState(run)) return 'comments'
  if (VIEWS[file]) return 'view'
  if (!run.files.includes(file)) return null
  return file === 'guide.json' ? 'guide' : 'document'
}

function startSession(run, file, kind) {
  const isFromResults = dialog().open && session?.id === `${run.id}/results`
  endSession()
  session = { id: `${run.id}/${file}`, kind, doc: part('doc'), toc: part('toc'), unfolded: new Map() }
  part('back').hidden = !isFromResults
  part('title').textContent = titleOf(file, kind)
  part('file').textContent = sourceOf(run, file, kind)
  dialog().classList.toggle('live', ['pull', 'comments', 'guide'].includes(kind))
  dialog().classList.toggle('guide', kind === 'guide')
  session.doc.className = kind === 'view' ? 'own' : 'doc'
  fill(session.doc, 'Cargando…')
  fill(session.toc)
}

function endSession() {
  if (session) session.isClosed = true
  session = null
}

function titleOf(file, kind) {
  if (kind === 'comments') return 'Comentarios del PR'
  if (kind === 'pull') return 'Cambios en el código'
  return VIEWS[file]?.title || FILES[file] || file
}

function sourceOf(run, file, kind) {
  const isLive = kind === 'pull' || kind === 'comments'
  if (isLive && run.pr) return run.pr.replace(/^https:\/\/[^/]+\/(.+)\/pull\//, '$1#')
  return kind === 'view' ? run.ticket : `${run.ticket} · ${file}`
}

// --- the views, drawn again only when something in the run changed: they keep the scroll and the focus.

function showView(session, run, file) {
  const version = JSON.stringify([run, pullOf(run)])
  if (version === session.version) return
  const { doc } = session
  const top = doc.scrollTop
  const focused = session.version && document.activeElement?.closest('#reader-doc [data-key]')?.dataset.key
  session.version = version
  fill(doc, ...VIEWS[file].draw(run))
  doc.scrollTop = top
  scrollToTarget(doc)
  if (focused) withKey(doc, focused)?.focus({ preventScroll: true })
}

// --- the files

async function showText(session, run, file) {
  const text = await readFile(run, file)
  if (session.isClosed) return
  if (text === null) {
    if (session.text === undefined) fill(session.doc, 'No se pudo leer el archivo.')
    return
  }
  if (session.kind === 'guide') showGuide(session, run, text)
  else if (text !== session.text) drawDocument(session, run, file, text)
}

async function readFile(run, name) {
  try {
    const response = await fetch(`/api/file?${new URLSearchParams({ run: run.id, name })}`)
    return response.ok ? await response.text() : null
  } catch {
    return null
  }
}

function drawDocument(session, run, file, text) {
  const { doc, toc } = session
  const top = doc.scrollTop
  session.text = text
  fill(doc, ...documentNodes(run, file, text))
  fill(toc, ...sectionButtons(doc))
  doc.scrollTop = top
}

// --- closing: the address forgets the document and the focus goes back to where the person was.

function leave() {
  const { file, step, ...place } = address()
  if (!file) return
  endSession()
  history.replaceState(null, '', addressOf(place))
  dialog().close()
  const from = dialog().openedFrom && withKey(document.getElementById('main'), dialog().openedFrom)
  if (from) return from.focus()
  // After a reload nobody knows where it was opened from.
  const opener = file === 'guide.json' ? '[data-key=review]' : `main [data-file="${CSS.escape(file)}"]`
  document.querySelector(opener)?.focus()
}
