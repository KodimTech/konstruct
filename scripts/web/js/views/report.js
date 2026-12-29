// "Informe": what happened in a run, told by delivery and inside it by round.
import { chip, el, foldable } from '../lib/dom.js'
import {
  capitalize,
  corrections,
  count,
  dateAndHour,
  hour,
  list,
  readRatio,
  timeBetween,
  timeSpent,
  totalTime,
} from '../lib/format.js'
import { inline } from '../lib/markdown.js'
import { goTo } from '../model/address.js'
import { countsInWords, verdictsText } from '../model/comments.js'
import { CHECKS, STATUS, stageName } from '../model/labels.js'
import { isMerged, isOverWithoutPull } from '../model/review.js'
import { endingTag, endingText, roundTitle, senderInSentence, sentBackText } from '../model/round-words.js'
import { deliveriesOf, repairOf, repairsOf } from '../model/rounds.js'
import { isOfOthers, isOpen } from '../model/run.js'
import { situationOf } from '../model/situation.js'
import { unfolded } from '../model/state.js'
import { longText } from './pieces.js'

const deliveryKey = (run, number) => `${run.id}/delivery ${number}`
const roundKey = (run, round) => `${run.id}/${round.number}`

export function report(run) {
  const deliveries = deliveriesOf(run.events)
  return [
    facts(summary(run, deliveries)),
    ...deliveries.map((delivery, i) => deliverySection(run, delivery, i, i === deliveries.length - 1)),
  ]
}

// Names and what each one says. The names with nothing to say are left out.
const facts = entries =>
  el(
    'dl',
    { class: 'facts' },
    ...entries
      .filter(entry => entry?.length > 1)
      .flatMap(([name, ...says]) => [el('dt', name), el('dd', ...says)]),
  )

// --- the whole run

function summary(run, deliveries) {
  const purpose = run.summary || run.goal
  const verdicts = verdictsText(run)
  return [
    purpose && [run.summary ? 'Qué se logró' : 'Qué se busca', el('p', ...inline(purpose))],
    ['Cómo va', el('p', el('b', progressText(run)), '.')],
    ['Correcciones', el('p', repairsText(repairsOf(run)))],
    verdicts && ['Comentarios', el('p', `${verdicts}.`)],
    ['Tiempo', el('p', timeText(run, deliveries))],
  ]
}

function progressText(run) {
  if (isMerged(run)) return 'El PR ya está unido'
  if (isOverWithoutPull(run)) return 'Entregado: no hay PR que unir'
  const delivered = {
    human: isOfOthers(run)
      ? 'Entregado: la revisión es de quien abrió el PR'
      : 'Entregado: falta que lo revise una persona',
    safe: 'Entregado: listo para unir',
  }
  return situationOf(run)?.title || delivered[run.classification] 
}

function repairsText(repairs) {
  if (!repairs.length) return 'El trabajo no ha vuelto atrás.'
  const bySender = [...Map.groupBy(repairs, senderInSentence)].sort((a, b) => b[1].length - a[1].length)
  const senders = list(bySender.map(([sender, sent]) => `${sent.length} por ${sender}`))
  const times = count(repairs.length, 'vez', 'veces')
  return `El trabajo volvió atrás ${times}: ${senders}. Cada vez se corrige y se comprueba todo de nuevo.`
}

function timeText(run, deliveries) {
  const rounds = deliveries.flatMap(delivery => delivery.rounds)
  const worked = totalTime(rounds.map(round => [round.at, round.end || round.at]))
  const work = isOpen(run) ? `llevan ${worked} de trabajo` : `trabajaron ${worked}`
  return `Empezó el ${dateAndHour(run.created)}. Los agentes ${work}.`
}

// --- a delivery

function deliverySection(run, delivery, index, isNewest) {
  const { rounds } = delivery
  const [first] = rounds
  const last = rounds.at(-1)
  const isLive = isNewest && isOpen(run)
  const { name, about } = deliveryName(run, delivery, index)
  const repairs = rounds.filter(round => round.number).length
  const time = spanText(first.at, last.end, isLive)
  const ending = endingTag(last)
  const key = deliveryKey(run, index + 1)
  const details = el(
    'details',
    { class: 'round' },
    el(
      'summary',
      { 'data-key': key },
      el('b', name),
      el('span', about),
      ending && chip(ending.text, ending.tone),
      el('small', repairs ? `${corrections(repairs)} · ${time}` : time),
    ),
    ...rounds.map((round, i) => roundStory(run, round, rounds[i + 1], isLive && round === last)),
  )
  return foldable(unfolded, key, isNewest, details)
}

// An adopted pull request was delivered by others: konstruct only read it.
function deliveryName(run, delivery, index) {
  if (run.adopted && index === 0) return { name: 'Lectura del PR', about: 'lo abrieron otros' }
  const about = {
    comments: 'por los comentarios del PR',
    conflicts: 'por los conflictos con la rama base',
    review: 'por tu revisión',
  }[delivery.by]
  return { name: `Entrega ${run.adopted ? index : index + 1}`, about: about || 'primera versión' }
}

const spanText = (from, to, isLive) =>
  isLive ? dateAndHour(from) : `${dateAndHour(from)} · ${timeBetween(from, to)}`

// --- a round: why it came, what was done, how it was checked and how it ended

function roundStory(run, round, next, isLive) {
  const key = roundKey(run, round)
  const ending = endingText(round)
  const work = (...stages) =>
    round.rows.flatMap((row, i) =>
      row.started && stages.includes(row.stage) ? [stageWork(run, row, `${key}/did ${i}`)] : [],
    )
  const events = (kind, toText) =>
    round.rows.flatMap((row, i) =>
      !row.started && row.kind === kind ? [longText(toText(row.text), `${key}/told ${i}`)] : [],
    )
  return el(
    'article',
    { class: 'story', 'data-story': key },
    el(
      'div',
      { class: 'top' },
      el('h3', roundTitle(run, round)),
      el('small', spanText(round.at, round.end, isLive)),
    ),
    facts([
      ['Por qué', ...causes(run, round, key)],
      ['Qué se hizo', ...work('intake', 'spec', 'build')],
      ['Comprobación', ...work('verify', 'security', 'review', 'qa')],
      ['Decisión', ...events('decision', decisionText)],
      [
        'Entrega',
        ...work('approve'),
        ...events('resolved', text => `Hilos en GitHub, ${countsInWords(text)}.`),
      ],
      [
        'Comentarios',
        ...events(
          'verdicts',
          text => `Llegaron comentarios al PR y el juez los revisó: ${countsInWords(text)}.`,
        ),
      ],
      ['Qué se aprendió', ...lessonsText(round)],
      ending && ['Cómo acabó', endingNode(ending, next)],
    ]),
    clockLog(run, round, key),
  )
}

// The script writes `unasked` when nobody decided: every comment was Copilot's and the repo lets those out.
const decisionText = text =>
  text === 'unasked'
    ? 'No se te preguntó: todos los comentarios eran de Copilot, y este repo deja subir sus correcciones.'
    : text

const endingNode = (ending, next) =>
  el('p', el('b', capitalize(ending)), next ? `; siguió la corrección ${next.number}.` : '.')

// Why the work was sent back: the reason that was given, and the comments that this round corrected.
function causes(run, round, key) {
  const repair = repairOf(round)
  if (!repair) return []
  const corrected = Object.entries(run.comments || {}).filter(([, comment]) => comment.round === round.number)
  const comments = corrected.map(([id, comment]) => {
    const author = comment.kind === 'copilot' ? 'Copilot' : comment.author || 'Comentario'
    return longText(`**${author}:** ${comment.reason}`, `${key}/${id}`)
  })
  if (repair.by !== 'comments') return [longText(withoutIntroduction(repair.text), `${key}/why`), ...comments]
  return comments.length ? comments : [el('p', capitalize(countsInWords(repair.judged)), '.')]
}

// An introduction that ends in a colon says nothing by itself: what it announces goes first.
const withoutIntroduction = text =>
  text.replace(/^[^\n]*:[ \t]*\n\s*\n(?=\S)/, '').replace(/^\s*(?:#+|\d+[.)])\s+/, '')

function lessonsText(round) {
  const lessons = round.rows.findLast(row => row.kind === 'lessons')?.text.match(/\d+/g)
  if (!lessons) return []
  const [causes, proposals] = lessons.map(Number)
  const found = `${count(causes, 'causa', 'causas')} y propuso ${count(proposals, 'mejora', 'mejoras')}`
  return [el('p', el('b', 'Retro'), ` encontró ${found}. El detalle está en los comentarios del PR.`)]
}

// What a stage did: its agent's own sentence or, in the runs that have none, what the script counted.
function stageWork(run, row, key) {
  const name = stageName(row.stage)
  if (row.kind === 'running') {
    const since = isOpen(run)
      ? [' desde hace ', el('time', { 'data-since': row.started }, timeSpent(row))]
      : []
    return el('p', { class: 'short' }, el('b', name), ' está en ello', ...since, '. ')
  }
  if (row.text) return longText(`**${name}${row.kind === 'blocked' ? ' se detuvo' : ''}:** ${row.text}`, key)
  return el('p', { class: 'short' }, el('b', name), ' ', countedWork(run, row), ' ')
}

function countedWork(run, row) {
  const ratio = readRatio(row.check?.text)
  const counted = ratio?.total ? ratio : null
  const criteria = counted && count(counted.total, 'criterio', 'criterios')
  const isFull = counted && counted.ok === counted.total
  switch (row.stage) {
    case 'intake':
      return run.adopted ? 'leyó el PR y el código que cambia.' : 'leyó el ticket y el código que toca.'
    case 'spec':
      return counted ? `dejó listos los tests (${criteria}).` : 'escribió los tests.'
    case 'build':
      if (!counted) return 'escribió el código.'
      return isFull
        ? `dejó el código pasando todos los tests (${criteria}).`
        : `dejó pasando los tests de ${counted.ok} de ${criteria}.`
    case 'verify': {
      if (!counted) return 'comprobó si los tests notan los errores.'
      const planted = count(counted.total, 'error', 'errores')
      return `puso ${planted} a propósito en el código: los tests notaron ${isFull ? 'todos' : counted.ok}.`
    }
    case 'qa':
      return counted
        ? `pudo comprobar ${counted.ok} de ${criteria} en el navegador.`
        : 'probó la app en el navegador.'
    case 'approve':
      return 'subió el cambio al PR.'
    default:
      return row.kind === 'changes' ? 'pidió cambios.' : 'aprobó el cambio.'
  }
}

// --- the same round by the clock

const EVENTS = {
  decision: 'Decisión',
  comments: 'Comentarios del PR',
  verdicts: 'Veredictos',
  lessons: 'Retro',
  resolved: 'Hilos resueltos',
  conflicts: 'Conflictos con la rama base',
}

function clockLog(run, round, key) {
  const rows = round.rows.map((row, i) => logRow(run, row, `${key}/${i}`))
  const details = el(
    'details',
    { class: 'log' },
    el('summary', { 'data-key': `${key}/log` }, 'Horas y duración de cada etapa'),
    el('ol', ...rows),
  )
  return foldable(unfolded, `${key}/log`, false, details)
}

function logRow(run, row, key) {
  const wantsAction = row.kind === 'changes' || row.kind === 'blocked'
  const hasTime = row.started && (row.ended || isOpen(run))
  const isCount = EVENTS[row.kind] && row.kind !== 'decision'
  return el(
    'li',
    { class: `step ${row.started ? row.kind : ''}` },
    el('time', { datetime: row.at }, hour(row.at)),
    el('span', { class: 'dot' }),
    el(
      'div',
      el('b', rowName(row)),
      row.check && checkResult(row.check),
      wantsAction &&
        el('span', { class: 'result' }, `${row.check ? ' · ' : ''}${STATUS[row.kind].toLowerCase()}`),
      row.text &&
        longText(isCount ? countsInWords(row.text) : decisionText(row.text), key, row.kind === 'blocked'),
    ),
    hasTime && el('small', { 'data-since': row.ended ? null : row.started }, timeSpent(row)),
  )
}

function rowName(row) {
  if (row.started) return stageName(row.stage)
  return row.from ? sentBackText(row) : EVENTS[row.kind] || row.kind
}

function checkResult({ kind, text }) {
  const ratio = readRatio(text)
  if (!ratio) return null
  const tone = ratio.ok === ratio.total ? 'done' : 'changes'
  const meaning = CHECKS[kind.replace('check:', '')]
  return el('span', { class: `result ${tone}` }, `${ratio.ok} de ${ratio.total} ${meaning}`)
}

// --- opening the report at one round

let target = null

export function openReportAt(run, round) {
  unfolded.set(deliveryKey(run, deliveriesOf(run.events).length), true)
  unfolded.set(`${roundKey(run, round)}/why`, true)
  target = roundKey(run, round)
  goTo({ run: run.id, file: 'history' })
}

export function scrollToTarget(root) {
  if (target) root.querySelector(`[data-story="${CSS.escape(target)}"]`)?.scrollIntoView()
  target = null
}
