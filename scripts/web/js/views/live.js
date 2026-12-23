// The pull request as GitHub has it now, read again every few seconds while someone looks at it.
import { el } from '../lib/dom.js'
import { hourWithSeconds } from '../lib/format.js'
import { githubError } from '../model/labels.js'
import { drawComments } from './comments.js'
import { readAtText } from './pieces.js'
import { drawPull } from './pull.js'

const READ_EVERY = 15000

// `session`: the window that shows it. Here it also keeps the run, what GitHub said and which comments are new.
export function showLive(session, run) {
  session.run = run
  if (!session.isReading) {
    session.isReading = true
    session.fresh = new Set()
    session.redraw = () => drawLive(session)
    keepReading(session)
  } else if (session.pull && session.decisions !== decisionsOf(run)) drawLive(session)
}

// What the run says of the comments: with another verdict or permission, the window is drawn again.
const decisionsOf = ({ comments, lessons, status, round, tree, permit }) =>
  JSON.stringify([comments, lessons, status, round, tree, permit])

async function keepReading(session) {
  while (!session.isClosed) {
    if (!document.hidden) {
      const pull = await readPull(session)
      if (session.isClosed) return
      markNewComments(session, pull)
      updatePull(session, pull)
    }
    await new Promise(next => {
      session.readNow = next // the reader calls it when the user comes back to the page
      setTimeout(next, READ_EVERY)
    })
  }
}

async function readPull({ run, pull }) {
  try {
    const response = await fetch(`/api/pr?${new URLSearchParams({ run: run.id })}`)
    return await response.json()
  } catch {
    return { ...pull, error: 'network' }
  }
}

function markNewComments(session, { talk, threads = [] }) {
  if (!talk) return
  const ids = [...talk, ...threads.flatMap(thread => thread.comments)].map(comment => comment.id)
  if (session.seen) ids.filter(id => !session.seen.has(id)).forEach(id => session.fresh.add(id))
  session.seen = new Set(ids)
}

// Drawn again only if something besides the hour changed: it keeps the scroll and the selection.
function updatePull(session, pull) {
  const { at, ...content } = pull
  const version = JSON.stringify(content)
  session.pull = pull
  if (version !== session.version) {
    session.version = version
    drawLive(session)
  }
  const hour = document.getElementById('read-at')
  if (hour && at) hour.textContent = readAtText(pull)
}

function drawLive(session) {
  session.decisions = decisionsOf(session.run)
  const top = session.doc.scrollTop
  if (session.kind === 'comments') drawComments(session, troubleNotice(session.pull))
  else drawPull(session, troubleNotice(session.pull))
  session.doc.scrollTop = top
}

function troubleNotice({ error, at, detail }) {
  if (!error) return null
  const old = at ? ` Ves los datos de las ${hourWithSeconds(at)}.` : ''
  const why = error === 'other' && detail ? ` ${detail}` : ''
  return el('p', { class: 'notice blocked', role: 'status' }, `${githubError(error)}${old}${why}`)
}
