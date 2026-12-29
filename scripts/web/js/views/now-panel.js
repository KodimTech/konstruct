// What happens now and what the person has to do, under the step that is under way.
import { el } from '../lib/dom.js'
import { capitalize, count, list, timeSince } from '../lib/format.js'
import { isUnanswered, unseenCount } from '../model/comments.js'
import { sentBackText } from '../model/round-words.js'
import { repairOf, roundsOf } from '../model/rounds.js'
import { commentsOf, endsWithOthers, isPermitted, wasCorrectedNow } from '../model/run.js'
import { blockedStage, situationOf } from '../model/situation.js'
import { pullOf } from '../model/state.js'
import { stepText, stepsOf } from '../model/steps.js'
import { commandToPaste, longText, opener } from './pieces.js'
import { openReportAt } from './report.js'

export function nowPanel(run) {
  const situation = situationOf(run)
  if (!situation) return null
  const { kind, tone, title } = situation
  return el(
    'div',
    { class: `verdict now ${tone}` },
    stepNumber(run),
    el('div', { class: 'ask' }, el('div', el('h2', title), ...BODIES[kind](run))),
    commentsNotice(run),
  )
}

// The page does not know what the repo allows, so it says both.
const ASKS_FIRST =
  'se te pregunta antes de subir nada, salvo que todos sean de Copilot y el repo deje subir sus correcciones.'

const BODIES = {
  abandoned: () => [el('p', 'Nadie sigue con esta tarea: sus artefactos quedan aquí para leerlos.')],

  blocked: run => {
    const stage = blockedStage(run)
    const note = stage && run.stages[stage].note
    return [el('p', ...sentBackNotice(run)), note && longText(note, `${run.id}/blocker`), askedInChat(run)]
  },

  permission: run => [
    el('p', 'Están hechas y revisadas, pero solo en tu máquina. Con tu sí, Approver las sube al PR.'),
    askedInChat(run),
    el('h3', 'Qué apruebas'),
    permissionList(run),
  ],

  working: run => {
    const news = el('time', { 'data-since': run.updated }, timeSince(run.updated))
    const resume = `. Si cerraste la sesión de Claude Code, retómala en ${run.repo_name}:`
    return [
      el('p', ...sentBackNotice(run), 'Por ahora no tienes que hacer nada: ', nextText(run)),
      commandToPaste(run, el('span', 'Última novedad: hace ', news, resume), 'open'),
    ]
  },

  judging: () => [
    el('p', `El juez comprueba cada uno en el código. Al terminar se corrige lo que procede y ${ASKS_FIRST}`),
  ],

  unsent: run => [
    el(
      'p',
      `Mándalos a revisar: se juzga cada uno, se corrige lo que procede y ${ASKS_FIRST}`,
      run.guide?.length > 0 && ' Hazlo antes de tu revisión: si el código cambia, empieza de nuevo.',
    ),
    commandToPaste(run, `Pega esto en Claude Code, en ${run.repo_name}:`),
  ],

  unanswered: run => [
    el('p', 'Cada uno tiene ya su veredicto, abajo. Di cuáles se corrigen.'),
    askedInChat(run),
  ],

  nothing: run => [
    commandToPaste(
      run,
      'konstruct solo atiende los comentarios de este PR. Si llegan más, mándalos a revisar:',
      'open',
    ),
  ],
}

function nextText(run) {
  if (run.ask && !run.unasked && !isPermitted(run)) {
    return 'lo próximo que te toca es dar tu permiso para subir las correcciones.'
  }
  if (endsWithOthers(run)) return 'el PR lo revisa y lo une quien lo abrió.'
  return 'lo próximo que te toca es revisar el PR y unirlo.'
}

const askedInChat = run =>
  commandToPaste(
    run,
    `Responde en la sesión de Claude Code. Si la cerraste, pega esto en ${run.repo_name} y te lo vuelve a preguntar:`,
  )

export function stepNumber(run) {
  const text = stepText(stepsOf(run))
  return text && el('p', { class: 'at' }, text)
}

// The last time the work was sent back, while it is being redone, with the way to its reason.
function sentBackNotice(run) {
  const round = roundsOf(run.events).at(-1)
  const repair = round && repairOf(round)
  const isRedoing = repair?.from.some(row => run.stages[row.stage]?.status !== 'done')
  if (!isRedoing) return []
  const props = {
    class: 'open',
    'data-key': 'back',
    'aria-haspopup': 'dialog',
    onclick: () => openReportAt(run, round),
  }
  return [`${sentBackText(repair)}. `, el('button', props, 'Ver por qué'), '. ']
}

// Everything a yes lets out, and what nobody could prove: the person must see it before saying it.
function permissionList(run) {
  const comments = commentsOf(run)
  const unanswered = (...verdicts) =>
    comments.filter(comment => isUnanswered(comment) && verdicts.includes(comment.verdict)).length
  const fixed = comments.filter(comment => wasCorrectedNow(run, comment)).length
  const same = unanswered('rejected', 'done', 'preference')
  const scope = unanswered('scope')
  const later = unanswered('later')
  const rules = (run.lessons || []).filter(
    lesson => lesson.round >= run.reopened && lesson.approved == null && (lesson.rule || lesson.check),
  ).length
  const items = [
    fixed && {
      tone: 'done',
      title: count(fixed, 'comentario corregido', 'comentarios corregidos'),
      about: 'Lo que pedían procede y el código ya cambió.',
      file: 'comments',
    },
    same && {
      tone: '',
      title: count(same, 'comentario se queda sin cambio', 'comentarios se quedan sin cambio'),
      about: 'Se responde con el porqué.',
      file: 'comments',
    },
    later && {
      tone: '',
      title: count(later, 'comentario puede esperar', 'comentarios pueden esperar'),
      about: 'Tienen razón, pero no valen otra ronda en este PR. Se responde y queda anotado.',
      file: 'comments',
    },
    scope && {
      tone: 'changes',
      title: count(scope, 'comentario cambia el alcance', 'comentarios cambian el alcance'),
      about: 'Decides tú si se hacen.',
      file: 'comments',
    },
    run.conflicts?.sha && {
      tone: 'done',
      title: `Conflictos con ${run.conflicts.base} resueltos`,
      about: 'La rama del PR ya trae los cambios de la base, con un merge.',
      file: 'conflicts.md',
    },
    unprovedByQa(run),
    rules && {
      tone: '',
      title: count(rules, 'regla propuesta', 'reglas propuestas'),
      about: 'Se añaden con tu sí, para que el mismo error no se repita.',
      file: 'retro.json',
    },
  ]
  return el(
    'ul',
    { class: 'todo' },
    ...items.filter(Boolean).map(item => el('li', permissionItem(run, item))),
  )
}

function unprovedByQa(run) {
  const { down, manual = [] } = (run.stages.qa && run.qa) || {}
  if (!down && !manual?.length) return null
  return {
    tone: 'changes',
    title: down ? 'QA no pudo abrir la app' : 'QA no pudo probarlo todo',
    about: manual?.length ? `Sin probar en el navegador: ${list(manual)}.` : down,
    file: 'check-qa.json',
  }
}

const permissionItem = (run, { tone, title, about, file }) =>
  opener(
    run,
    file,
    { class: tone, 'data-key': `yes-${title}` },
    el('span', { class: 'dot' }),
    el('span', title, el('small', about)),
    el('small', { class: 'go' }, 'Ver'),
  )

// Whether comments have to be sent to the judge. Without GitHub's answer nobody knows if there are more, nor here if a check failed again.
export function commentsNotice(run) {
  const pull = pullOf(run)
  const comments = commentsOf(run)
  if (run.status === 'abandoned' || (pull && pull.state !== 'OPEN')) return null
  if (comments.some(comment => !comment.verdict)) return null
  const isAll = pull && !comments.some(comment => comment.kind === 'ci')
  const text = unseenCount(run) ? lateText(run) : comments.length > 0 && judgedText(comments.length, isAll)
  return text ? el('p', { class: 'sent' }, text) : null
}

function lateText(run) {
  if (run.status === 'done') return null
  const arrived = count(unseenCount(run), 'comentario llegó', 'comentarios llegaron')
  return `${arrived} después de empezar esta ronda. Mándalos a revisar cuando termine.`
}

function judgedText(n, isAll) {
  const all = n === 1 ? 'el único leído ya tiene veredicto.' : `los ${n} leídos ya tienen veredicto.`
  return isAll ? `No hace falta mandar comentarios a revisar: ${all}` : capitalize(all)
}
