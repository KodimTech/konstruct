// Pieces that several screens use.
import { chip, el, foldable } from '../lib/dom.js'
import { hourWithSeconds, list } from '../lib/format.js'
import { inline, markdown } from '../lib/markdown.js'
import { goTo } from '../model/address.js'
import { statusText, statusTone } from '../model/run.js'
import { unfolded } from '../model/state.js'

export const statusTag = run => chip(statusText(run), statusTone(run))

const buildCommand = run => `/konstruct:run ${run.ticket}`

// The rule of `for_fix` in konstruct.py.
export const runCommand = run =>
  run.status === 'done' || run.adopted || run.reopened > 0 ? `/konstruct:fix ${run.ticket}` : buildCommand(run)

// A button that opens a document or a view of the run over the page.
export const opener = (run, file, props, ...children) =>
  el(
    'button',
    {
      'data-file': file,
      'data-key': file,
      'aria-haspopup': 'dialog',
      onclick: () => goTo({ run: run.id, file }),
      ...props,
    },
    ...children,
  )

export function copyButton(text, label, className) {
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      button.textContent = 'Copiado'
    } catch {
      button.textContent = 'Selecciona el texto y cópialo'
    }
  }
  const button = el('button', { class: className, onclick: copy }, label)
  return button
}

// What to paste in Claude Code, and when.
export const commandToPaste = (run, when, buttonClass = 'act') =>
  el(
    'div',
    { class: 'how' },
    el('p', when),
    el(
      'div',
      { class: 'cmd' },
      el('code', runCommand(run)),
      copyButton(runCommand(run), 'Copiar', buttonClass),
    ),
  )

const SHORT = 260

// What an agent wrote: its first paragraph in sight, and the rest one click away.
export function longText(text, key, openAtFirst = false) {
  const [reason, decision] = text.split(' — user: ')
  const [lead, ...rest] = reason.split(/\n\s*\n/)
  const more = markdown(rest.join('\n\n'))
  if (decision) more.push(el('p', el('b', 'Tu decisión: '), ...inline(decision)))
  if (!more.length && lead.length < SHORT) return el('div', { class: 'prose' }, ...inline(lead))
  const details = el(
    'details',
    { class: 'why' },
    el('summary', { 'data-key': key }, el('span', { class: 'prose' }, ...inline(lead))),
    el('div', { class: 'prose' }, ...more),
  )
  return foldable(unfolded, key, openAtFirst, details)
}

// What another repo has to change for this run, with the command that does it there.
export function missingRepoText(run, need) {
  const branch = need.branch ? [' desde la rama ', el('code', need.branch)] : []
  return [
    `${run.repo_name} cambió ${list(need.files)}: hace falta un PR en ${need.name}`,
    ...branch,
    '. ',
    need.note && `${need.note}. `,
    'Ejecuta allí ',
    el('code', buildCommand(run)), // the other repo builds its part: nothing to fix there
  ]
}

// The hour of the last read of GitHub: `live.js` keeps it up to date.
export const readAtText = pull => (pull.at ? `Leído a las ${hourWithSeconds(pull.at)}` : '')
export const readAt = pull => el('span', { id: 'read-at' }, readAtText(pull))
