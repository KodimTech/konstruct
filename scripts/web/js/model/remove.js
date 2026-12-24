// Deleting a run from this machine. The server refuses while its worktree has work that would be lost.
import { count, list } from '../lib/format.js'
import { githubError } from './labels.js'
import { change, state } from './state.js'

const SHOWN_FILES = 3

const TROUBLES = {
  unsaved: ({ files, worktree }) => {
    const more = files.length - SHOWN_FILES
    const names = [...files.slice(0, SHOWN_FILES), ...(more > 0 ? [`${more} más`] : [])]
    return `Su worktree tiene ${count(files.length, 'archivo', 'archivos')} sin commit y se perderían: ${list(names)}. Guárdalos o descártalos en ${worktree} y vuelve a intentarlo.`
  },
  order: ({ repo }) =>
    `El PR de ${repo} se une después del de esta tarea, y ese orden está escrito aquí. Une o cierra primero el PR de esta tarea, o elimina antes la tarea de ${repo}.`,
  github: ({ kind }) =>
    `Hay que saber si su PR sigue abierto, porque otro se une después. ${githubError(kind)}`,
  stuck: () =>
    'El worktree no responde. Si está en el Escritorio o en Documentos, macOS puede estar esperando tu permiso: acéptalo en la pantalla del Mac, o en Ajustes del Sistema, Privacidad y seguridad, Archivos y carpetas. Después vuelve a intentarlo.',
  missing: () => 'El board no encontró esta tarea.',
  network: () => 'Sin conexión con el board.',
  other: ({ detail }) => detail,
}

let asked = null // { id, isSending, trouble } while the question is on the page

export const removalOf = run => (asked?.id === run.id ? asked : null)

export function askRemoval(run, question) {
  asked = question && { ...question, id: run.id }
  change()
}

export async function removeRun(run) {
  askRemoval(run, { isSending: true })
  const answer = await sendRemoval(run)
  if (answer.error) return askRemoval(run, { trouble: `No se eliminó. ${TROUBLES[answer.error](answer)}` })
  asked = null
  change({ runs: state.runs.filter(other => other.id !== run.id) })
}

async function sendRemoval(run) {
  try {
    const response = await fetch(`/api/delete?${new URLSearchParams({ run: run.id })}`, { method: 'POST' })
    return response.ok ? await response.json() : { error: 'missing' }
  } catch {
    return { error: 'network' }
  }
}
