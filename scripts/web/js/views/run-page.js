// The page of a run: where it is, what happens now and what there is to read.
import { el, fill, link, withKey } from '../lib/dom.js'
import { corrections, count, date } from '../lib/format.js'
import { inline } from '../lib/markdown.js'
import { goTo } from '../model/address.js'
import { commentsState, unseenCount, verdictsText, waitingText } from '../model/comments.js'
import { missingRepos, relatedRuns } from '../model/related.js'
import { senderInSentence } from '../model/round-words.js'
import { repairsOf } from '../model/rounds.js'
import { mainResult } from '../model/stage-result.js'
import { line } from './line.js'
import { nowPanel } from './now-panel.js'
import { missingRepoText, opener } from './pieces.js'
import { reviewPanel } from './review-panel.js'

export function drawRunPage(run) {
  const main = document.getElementById('main')
  const focused = document.activeElement?.closest?.('main [data-key]')?.dataset.key
  fill(
    main,
    breadcrumbs(run),
    el('h1', run.title),
    details(run),
    ...missingRepos(run).map(need => el('p', { class: 'notice spaced' }, ...missingRepoText(run, need))),
    line(run),
    nowPanel(run),
    reviewPanel(run),
    readingList(run),
  )
  if (focused) withKey(main, focused)?.focus({ preventScroll: true })
}

export const placeOf = run => ({ client: run.client ?? '', project: run.project ?? '', repo: run.repo })

function breadcrumbs(run) {
  const { client, project, repo } = placeOf(run)
  const places = [
    [run.client || 'Sin clasificar', { client }],
    run.project && [run.project, { client, project }],
    [run.repo_name, { client, project, repo }],
  ]
  const crumbs = places
    .filter(Boolean)
    .flatMap(([name, place], i) => [i > 0 && '/', el('button', { onclick: () => goTo(place) }, name)])
  return el('div', { class: 'crumbs' }, ...crumbs)
}

const details = run =>
  el(
    'div',
    { class: 'meta' },
    el('span', link(run.url, run.ticket)),
    el('span', date(run.created || run.updated)),
    run.branch && el('code', run.branch),
    run.round > 0 && el('span', corrections(run.round)),
    run.adopted && el('span', 'PR adoptado'),
    run.stacked && el('span', 'Se une después de ', el('code', run.base)),
    run.pr && el('span', link(run.pr, 'Ver PR')),
    ...relatedRuns(run).map(relatedLink),
  )

function relatedLink(run) {
  const props = { 'data-key': run.id, onclick: () => goTo({ run: run.id }) }
  return el('span', { class: 'crumbs' }, 'También en ', el('button', props, run.repo_name))
}

// --- what there is to read, each in one line that opens over the page

function readingList(run) {
  const purpose = run.summary || run.goal
  return el(
    'section',
    { class: 'detail' },
    purpose && el('h2', run.summary ? 'Qué se logró' : 'Qué se busca'),
    purpose && el('p', { class: 'lede' }, ...inline(purpose)),
    el('ul', { class: 'more' }, ...readings(run).map(reading => el('li', readingButton(run, reading)))),
  )
}

const readingButton = (run, { file, title, about, tone }) =>
  opener(
    run,
    file,
    { class: tone, 'data-key': `more-${file}` },
    el('b', title),
    el('span', about),
    el('small', 'Abrir'),
  )

function readings(run) {
  const comments = commentsState(run)
  const result = mainResult(run)
  return [
    run.events.length > 0 && {
      file: 'history',
      title: 'Informe',
      about: reportText(repairsOf(run)),
      tone: 'done',
    },
    comments && {
      file: 'comments',
      title: 'Comentarios del PR',
      about: verdictsText(run) || comments.text,
      tone: comments.tone === 'changes' ? 'changes' : 'done',
    },
    run.pr && {
      file: 'pr',
      title: 'Cambios en el código',
      about: waitingText(run) || 'Cada archivo del PR, en vivo',
      tone: unseenCount(run) ? 'changes' : 'done',
    },
    {
      file: 'results',
      title: 'Resultados por etapa',
      about: result?.text || 'Los agentes todavía no han escrito nada',
      tone: result?.tone || 'done',
    },
  ].filter(Boolean)
}

function reportText(repairs) {
  if (!repairs.length) return 'Qué hizo cada agente y cómo acabó'
  const times = count(repairs.length, 'vez', 'veces')
  return `Qué pasó en cada corrección. Volvió atrás ${times}; la última, por ${senderInSentence(repairs.at(-1))}`
}
