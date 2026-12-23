// The changes of a file, with each thread under its line.
import { el } from '../lib/dom.js'
import { linesOf } from '../lib/patch.js'
import { threadBox } from './threads.js'

export function diff(file, threads = [], session) {
  const placed = new Set()
  const rows = [...linesOf(file.patch || '')].flatMap(line => {
    if (line.kind === 'hunk') return [wideRow('hunk', line.text)]
    const here = threads.filter(thread => isAt(thread, line))
    here.forEach(thread => placed.add(thread))
    if (!here.length) return [lineRow(line)]
    return [lineRow(line), wideRow('talk', ...here.map(thread => threadBox(thread, session, 'line')))]
  })
  // What is no longer in the diff goes first.
  const others = threads.filter(thread => !placed.has(thread))
  const apart = others.map(thread => threadBox(thread, session, 'apart'))
  const parts = [
    apart.length > 0 && el('div', { class: 'old' }, ...apart),
    file.patch ? table(rows) : noPatch(file),
  ]
  return parts.filter(Boolean)
}

// A thread belongs to a line of the old file ('LEFT') or of the new one.
function isAt({ line: number, side }, { kind, left, right }) {
  if (!number) return false
  return side === 'LEFT' ? kind !== 'add' && number === left : kind !== 'del' && number === right
}

const wideRow = (className, ...children) =>
  el('tr', { class: className }, el('td', { colspan: 3 }, ...children))

const lineRow = ({ kind, text, left, right }) =>
  el(
    'tr',
    { class: kind === 'same' ? null : kind },
    el('td', { class: 'n' }, kind === 'add' ? '' : left),
    el('td', { class: 'n' }, kind === 'del' ? '' : right),
    el('td', text),
  )

const table = rows =>
  el(
    'table',
    { class: 'diff' },
    el('colgroup', el('col', { class: 'n' }), el('col', { class: 'n' }), el('col')),
    el('tbody', ...rows),
  )

const noPatch = file =>
  el(
    'p',
    file.status === 'renamed'
      ? 'Solo cambió de nombre.'
      : 'GitHub no entrega el diff de este archivo: es binario o demasiado grande.',
  )
