// Markdown as agents and GitHub write it, nothing more. Raw HTML stays as text.
import { el, link } from './dom.js'

// --- inside a line

const INLINE = new RegExp(
  [
    /(?<ticks>`+)(?<code>.+?)\k<ticks>(?!`)/,
    /\*\*(?<bold>.+?)\*\*/,
    /~~(?<struck>.+?)~~/,
    /\[(?<label>[^\]]+)\]\((?<href>[^)\s]+)\)/,
    /(?<url>https?:\/\/[^\s<>()]*[^\s<>().,;:!?»"'])/,
    /(?<![\w*])\*(?<italic>[^\s*](?:[^*]*[^\s*])?)\*(?![\w*])/,
  ]
    .map(part => part.source)
    .join('|'),
  'gs',
)

export function inline(text) {
  const nodes = []
  let end = 0
  for (const match of text.matchAll(INLINE)) {
    nodes.push(text.slice(end, match.index), inlineNode(match.groups))
    end = match.index + match[0].length
  }
  return [...nodes, text.slice(end)].filter(node => node !== '')
}

function inlineNode({ code, bold, struck, label, href, url, italic }) {
  if (code) return el('code', ...breakable(code.trim()))
  if (bold) return el('strong', ...inline(bold))
  if (struck) return el('s', ...inline(struck))
  if (label) return link(href, label)
  if (url) return link(url, url)
  return el('em', ...inline(italic))
}

// A long path may break after each slash.
const breakable = path => path.split(/(?<=\/)/).flatMap((part, i) => (i ? [el('wbr'), part] : [part]))

// --- blocks: each reader takes the lines and where its block starts, and returns its node and the line after it.

const FENCE = /^\s*```/
const FENCE_END = /^\s*```\s*$/
const HEADING = /^(#{1,6})\s+(.*?)\s*#*$/
const RULER = /^\s*([-*_])(\s*\1){2,}\s*$/
const QUOTE = /^\s*>/
const ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/
const TABLE_RULER = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/
const BLOCK_START = /^(#{1,6}\s|\s*```|\s*>|\s*([-*+]|\d+[.)])\s|\s*([-*_])(\s*\3){2,}\s*$)/

export function markdown(text) {
  const lines = text.replace(/\r/g, '').split('\n')
  const nodes = []
  let at = 0
  while (at < lines.length) {
    if (isBlank(lines[at])) {
      at++
      continue
    }
    const { node, next } = readerFor(lines, at)(lines, at)
    nodes.push(node)
    at = next
  }
  return nodes
}

function readerFor(lines, at) {
  if (FENCE.test(lines[at])) return readCode
  if (HEADING.test(lines[at])) return readHeading
  if (RULER.test(lines[at])) return readRuler
  if (isTable(lines, at)) return readTable
  if (QUOTE.test(lines[at])) return readQuote
  if (ITEM.test(lines[at])) return readList
  return readParagraph
}

const isBlank = line => !line.trim()
const indentOf = line => line.match(/^\s*/)[0].length

function isTable(lines, at) {
  const below = lines[at + 1] || ''
  return lines[at].includes('|') && below.includes('|') && TABLE_RULER.test(below)
}

// The first line from `at` on that does not belong to the block.
function endOf(lines, at, belongs) {
  while (at < lines.length && belongs(lines[at], at)) at++
  return at
}

function readCode(lines, at) {
  const end = endOf(lines, at + 1, line => !FENCE_END.test(line))
  const suggestion = /```suggestion/.test(lines[at])
  const code = el('code', lines.slice(at + 1, end).join('\n'))
  return { node: el('pre', { class: suggestion ? 'suggestion' : null }, code), next: end + 1 }
}

function readHeading(lines, at) {
  const [, marks, text] = lines[at].match(HEADING)
  return { node: el(`h${marks.length}`, ...inline(text)), next: at + 1 }
}

const readRuler = (lines, at) => ({ node: el('hr'), next: at + 1 })

function readTable(lines, at) {
  const row = (tag, line) => el('tr', ...cellsOf(line).map(cell => el(tag, ...inline(cell))))
  const end = endOf(lines, at + 2, line => line.includes('|'))
  const head = el('thead', row('th', lines[at]))
  const body = el('tbody', ...lines.slice(at + 2, end).map(line => row('td', line)))
  return { node: el('div', { class: 'wide' }, el('table', head, body)), next: end }
}

// A bar inside code, or after a backslash, does not separate cells.
function cellsOf(line) {
  const row = line
    .trim()
    .replace(/^\|/, '')
    .replace(/(?<!\\)\|$/, '')
  const cells = ['']
  for (const part of row.match(/`[^`]*`|\\\||[\s\S]/g) || []) {
    if (part === '|') cells.push('')
    else cells[cells.length - 1] += part.replace('\\|', '|')
  }
  return cells.map(cell => cell.trim())
}

function readQuote(lines, at) {
  const end = endOf(lines, at, line => QUOTE.test(line))
  const quoted = lines.slice(at, end).map(line => line.replace(/^\s*> ?/, ''))
  return { node: el('blockquote', ...markdown(quoted.join('\n'))), next: end }
}

function readParagraph(lines, at) {
  const end = endOf(
    lines,
    at + 1,
    (line, n) => !isBlank(line) && !BLOCK_START.test(line) && !isTable(lines, n),
  )
  const words = lines.slice(at, end).map(line => line.trim())
  return { node: el('p', ...inline(words.join('\n'))), next: end }
}

function readList(lines, at) {
  const [, indent, marker] = lines[at].match(ITEM)
  const isNumbered = marker => /\d/.test(marker)
  const ordered = isNumbered(marker)
  const isSibling = line => {
    const item = line?.match(ITEM)
    return item && item[1].length === indent.length && isNumbered(item[2]) === ordered
  }
  const items = []
  while (isSibling(lines[at])) {
    const { node, next } = readItem(lines, at)
    items.push(node)
    at = next
  }
  const props = { start: ordered ? parseInt(marker) : null }
  return { node: el(ordered ? 'ol' : 'ul', props, ...items), next: at }
}

function readItem(lines, at) {
  const [, { length: indent }, marker, text] = lines[at].match(ITEM)
  const end = endOf(lines, at + 1, (_, n) => continuesItem(lines, n, indent))
  const inside = lines
    .slice(at + 1, end)
    .map(line => line.slice(Math.min(indentOf(line), indent + marker.length + 1)))
  // Blank lines before another item do not end the list.
  const next = endOf(lines, end, (line, n) => isBlank(line) && ITEM.test(lines[n + 1] || ''))
  return { node: listItem([text, ...inside].join('\n')), next }
}

// Deeper lines belong to the item, and so does the plain text that goes on right below it.
function continuesItem(lines, at, indent) {
  if (isBlank(lines[at])) return /^\s/.test(lines[at + 1] || '')
  if (indentOf(lines[at]) > indent) return true
  return !BLOCK_START.test(lines[at]) && !isBlank(lines[at - 1])
}

// An item may start with a checkbox, "[x]", and with the name of a criterion, "AC1:".
function listItem(text) {
  const [, box, criterion, rest] = text.match(/^(?:\[([ xX])\][ \t]+)?(?:(AC\d+):[ \t]*)?([^]*)$/)
  const [first, ...others] = markdown(rest)
  // Its first paragraph goes without the margins of a paragraph.
  const lead = first?.tagName === 'P' ? [...first.childNodes] : [first]
  return el(
    'li',
    { class: box && 'check' },
    box && el('input', { type: 'checkbox', disabled: '', checked: box === ' ' ? null : '' }),
    criterion && el('b', { class: 'ac' }, criterion),
    ...lead,
    ...others,
  )
}

// --- GitHub comments carry HTML: its text is kept, the known tags go, and code is left alone.

export function withoutHtml(text) {
  const parts = text.replace(/<!--[\s\S]*?-->/g, '').split(/(```[\s\S]*?```|`[^`\n]*`)/)
  return parts.map((part, i) => (i % 2 ? part : cleanHtml(part))).join('')
}

const cleanHtml = text =>
  text
    .replace(/<picture>[\s\S]*?<\/picture>|<img\b[^>]*>/gi, imageText)
    .replace(/<\/?(strong|b)>/gi, '**')
    .replace(/<\/?code>/gi, '`')
    .replace(/<li>/gi, '\n- ')
    .replace(/<(br|\/summary|\/p|\/li|\/?ul|\/?ol)\s*\/?>/gi, '\n')
    .replace(/<\/?(details|summary|sub|sup|em|i|p|div|span|a|h[1-6])\b[^>]*>/gi, '')
    .replace(/\\([[\]()#>.!-])/g, '$1')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')

function imageText(image) {
  const alt = image.match(/alt="([^"]*)"/i)?.[1]
  return alt ? `**${alt}** ` : ''
}
