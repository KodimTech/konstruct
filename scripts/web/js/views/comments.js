// "Comentarios del PR": all of them by what the judge said, and what they taught.
import { chip, el, fill, link } from '../lib/dom.js'
import { commentsState, groupComments, UNREAD } from '../model/comments.js'
import { needsPermission } from '../model/run.js'
import { readAt, runCommand } from './pieces.js'
import { lessonBox, threadBox } from './threads.js'

export function drawComments(session, trouble) {
  const { run, pull } = session
  const groups = groupComments(pull, run.comments || {})
  // In a closed pull request nobody can attend them.
  const unread = pull.state === 'OPEN' ? groups.find(([title]) => title === UNREAD)?.[1].length : undefined
  const lessons = (run.lessons || []).toReversed()
  const sections = groups.map(([title, threads]) =>
    section(
      title,
      threads.map(thread => threadBox(thread, session, 'list')),
    ),
  )
  if (lessons.length) sections.push(section('Lo que se aprendió', lessons.map(lessonBox)))
  fill(
    session.doc,
    trouble,
    header(run, pull, unread),
    nextStep(run),
    !groups.length && !trouble && el('p', 'Nadie ha comentado todavía.'),
    ...sections.map(({ box }) => box),
  )
  fill(session.toc, ...sections.map(indexButton))
}

function section(title, items) {
  const size = items.length
  return { title, size, box: el('section', el('h2', `${title} (${size})`), ...items) }
}

const indexButton = ({ title, size, box }) =>
  el('button', { onclick: () => box.scrollIntoView() }, el('span', title), el('b', size))

function header(run, pull, unread) {
  const state = commentsState(run, unread)
  return el(
    'div',
    { class: 'chips' },
    state && chip(state.text, state.tone),
    run.pr && el('span', link(run.pr, 'Abrir en GitHub')),
    readAt(pull),
  )
}

function nextStep(run) {
  const command = el('code', runCommand(run))
  if (needsPermission(run)) {
    const text =
      'Las correcciones están hechas y revisadas. Responde en la sesión de Claude Code para subirlas; si la cerraste: '
    return el('p', { class: 'notice' }, text, command)
  }
  if (run.status !== 'done') return null
  const about = '. Si tienes más en un archivo, añade su ruta al final.'
  return el('p', { class: 'notice' }, 'Para mandar a revisar los que falten: ', command, about)
}
