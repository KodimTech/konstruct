// The comments of a pull request: which ones wait, what was decided on each one and what came of it.
import { count, list } from '../lib/format.js'
import { commentsOf, isPermitted, needsPermission, owesRetro } from './run.js'
import { pullOf } from './state.js'

const isPullOpen = run => pullOf(run)?.state === 'OPEN'

// Threads still open in GitHub that nobody has sent to the judge, or with a new message since it read them.
export function unseenCount(run) {
  if (!isPullOpen(run)) return 0
  const isUnseen = ([id, lastMessage]) => {
    const judged = run.comments?.[id]
    return !judged || (lastMessage && !judged.seen.includes(lastMessage))
  }
  return Object.entries(pullOf(run).last || {}).filter(isUnseen).length
}

export function waitingText(run) {
  const unseen = unseenCount(run)
  if (unseen) return count(unseen, 'comentario sin revisar', 'comentarios sin revisar')
  if (!isPullOpen(run) || !pullOf(run).open) return null
  return `${count(pullOf(run).open, 'hilo abierto', 'hilos abiertos')} en GitHub`
}

// What happens with the comments. Null while there is nothing to comment on.
// `unseen`: the window that shows them all counts more than threads.
export function commentsState(run, unseen = unseenCount(run)) {
  const comments = commentsOf(run)
  if (run.ask && run.status === 'blocked') return { tone: 'blocked', text: 'Detenido' }
  if (run.ask && run.status === 'running') {
    if (needsPermission(run)) return { tone: 'changes', text: 'Espera tu permiso' }
    return { tone: 'running', text: isPermitted(run) ? 'Respondiendo' : 'Corrigiendo' }
  }
  if (comments.some(comment => !comment.verdict)) return { tone: 'running', text: 'Revisando' }
  if (owesRetro(run)) return { tone: 'running', text: 'Buscando la causa' }
  if (comments.some(isUnanswered)) return { tone: 'changes', text: 'Espera tu respuesta' }
  if (unseen) return { tone: 'changes', text: `${unseen} sin revisar` }
  if (comments.length) return { tone: 'done', text: 'Atendidos' }
  if (run.pr) return { tone: 'pending', text: pullOf(run) ? 'Sin hilos pendientes' : 'En vivo' }
  return null
}

export const isUnanswered = comment => comment.approved == null

// "8 leídos: 3 proceden, 1 cambia el alcance y 4 no piden cambios"
export function verdictsText(run) {
  const comments = commentsOf(run)
  if (!comments.length) return null
  const kinds = [
    [['applies', 'other_fix'], 'procede', 'proceden'],
    [['later'], 'puede esperar', 'pueden esperar'],
    [['scope'], 'cambia el alcance', 'cambian el alcance'],
    [['rejected', 'done', 'preference'], 'no procede', 'no proceden'],
    [['nothing'], 'no pide cambios', 'no piden cambios'],
    [[null, undefined], 'está por revisar', 'están por revisar'],
  ]
  const parts = kinds.flatMap(([verdicts, one, many]) => {
    const found = comments.filter(comment => verdicts.includes(comment.verdict)).length
    return found ? [count(found, one, many)] : []
  })
  return `${count(comments.length, 'leído', 'leídos')}: ${list(parts)}`
}

const COUNTED = {
  pending: 'por revisar',
  applies: 'proceden',
  other_fix: 'proceden con otro arreglo',
  scope: 'cambian el alcance',
  rejected: 'no proceden',
  done: 'ya resueltos',
  preference: 'preferencias sin regla',
  nothing: 'no piden cambios',
  later: 'pueden esperar',
  causes: 'causas',
  proposals: 'propuestas',
  closed: 'cerrados',
  'left open': 'siguen abiertos',
}

// "1 applies, 2 nothing", as the script counts them → "proceden: 1, no piden cambios: 2"
export const countsInWords = text =>
  text.replace(/(\d+) ([a-z_ ]+)/g, (same, n, what) => (COUNTED[what] ? `${COUNTED[what]}: ${n}` : same))

// What came of a comment.
export function fateOf({ round, approved, verdict }) {
  if (round != null) {
    if (approved === false) return 'se deshace, como pediste'
    return `corregido en la corrección ${round}${approved ? '' : '; falta tu permiso para subirlo'}`
  }
  if (approved) return 'lo aprobaste, falta corregirlo'
  if (approved === false) return 'no se cambia el código'
  if (verdict === 'scope') return 'falta tu decisión, en la sesión de Claude Code'
  return ['applies', 'other_fix'].includes(verdict) ? 'por corregir' : 'no cambia el código'
}

// --- every comment with what the judge said: the pull request as gh reads it now, and what the run keeps, the failed checks and what the user brought in a file.

const GROUP_OF = {
  applies: 'Proceden',
  other_fix: 'Proceden',
  scope: 'Necesitan tu decisión',
  later: 'Proceden, pero pueden esperar',
  rejected: 'No proceden',
  done: 'No proceden',
  preference: 'No proceden',
  nothing: 'No piden cambios',
}
export const UNREAD = 'Por revisar'
const OUTSIDERS = 'De personas sin acceso de escritura: nadie actúa sobre ellos'
const RESOLVED = 'Resueltos en GitHub'
const GROUPS = [UNREAD, ...new Set(Object.values(GROUP_OF)), OUTSIDERS, RESOLVED]

const isOurReply = comment => /<!-- konstruct -->\s*$/.test(comment.body)
const withoutOurs = thread => thread.comments.filter(comment => !isOurReply(comment))

// The verdict is for what the judge read: something new in it, and it waits again.
export const isJudged = (thread, ruling) =>
  ruling?.verdict && withoutOurs(thread).every(comment => ruling.seen.includes(comment.id))

export function groupComments(pull, judged) {
  const groups = new Map(GROUPS.map(name => [name, []]))
  for (const thread of allThreads(pull, judged)) groups.get(groupOf(thread, judged[thread.id])).push(thread)
  return [...groups].filter(([, threads]) => threads.length)
}

function groupOf(thread, ruling) {
  if (isJudged(thread, ruling)) return GROUP_OF[ruling.verdict]
  if (thread.resolved) return RESOLVED
  return withoutOurs(thread).some(comment => comment.team) ? UNREAD : OUTSIDERS
}

function allThreads(pull, judged) {
  const known = Object.entries(judged).map(([id, ruling]) => ({ ...ruling, id }))
  const isKept = ruling => ['file', 'ci'].includes(ruling.kind)
  const talk = (pull.talk || []).filter(comment => comment.body.trim() && !isOurReply(comment))
  return [
    ...(pull.threads || known.filter(ruling => !isKept(ruling)).map(threadWithoutText)),
    ...talk.map(comment => ({ id: comment.id, comments: [comment] })),
    ...known.filter(isKept).map(ruling => ({
      id: ruling.id,
      path: ruling.path,
      line: ruling.line,
      comments: runsOf(ruling, pull).map(({ run, url }) => ({
        id: run,
        author: ruling.author,
        kind: ruling.kind,
        team: true,
        body: ruling.text ?? `Este check falló. ${url || ''}`,
      })),
    })),
  ]
}

// The runs of a check that fail now, which may not be the ones the judge saw. None, or what the user brought: the copy of the run.
function runsOf({ kind, author, seen, url }, pull) {
  const failing = kind === 'ci' ? (pull.checks?.failed || []).filter(({ name }) => name === author) : []
  return failing.length ? failing : [{ run: seen[0], url }]
}

// GitHub did not answer: what the judge said is in the run, without the words of the comment.
const threadWithoutText = ({ id, path, line, seen, author, kind, url }) => ({
  id,
  path,
  line,
  comments: [{ id: seen?.[0], author, kind, url, team: true, body: 'No se pudo leer el texto en GitHub.' }],
})
