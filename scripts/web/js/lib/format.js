// --- time

function duration(ms) {
  const seconds = Math.max(0, Math.round(ms / 1000))
  if (seconds < 60) return `${seconds} s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ${seconds % 60} s`
  return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`
}

const between = (from, to) => Date.parse(to) - Date.parse(from)

export const timeBetween = (from, to) => duration(between(from, to))
export const timeSince = from => duration(Date.now() - Date.parse(from))
export const totalTime = spans => duration(spans.reduce((sum, [from, to]) => sum + between(from, to), 0))

export function timeSpent({ started, ended }) {
  if (!started) return ''
  return ended ? timeBetween(started, ended) : timeSince(started)
}

const inSpanish = options => iso => new Date(iso).toLocaleString('es', options)

export const date = inSpanish({ day: 'numeric', month: 'short', year: 'numeric' })
export const dateAndHour = inSpanish({ day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
export const hour = inSpanish({ hour: '2-digit', minute: '2-digit' })
export const hourWithSeconds = iso => new Date(iso).toLocaleTimeString('es')

// --- words

// count(2, 'punto', 'puntos') → "2 puntos"
export const count = (n, one, many) => `${n} ${n === 1 ? one : many}`
export const corrections = n => count(n, 'corrección', 'correcciones')
// "a, b y c"
export const list = words => new Intl.ListFormat('es').format(words)
export const capitalize = text => text[0].toUpperCase() + text.slice(1)
export const uncapitalize = text => text[0].toLowerCase() + text.slice(1)

// "108/125 FAILED" → { ok: 108, total: 125 }. Null when the text has no count.
export function readRatio(text) {
  const found = text?.match(/(\d+)\/(\d+)/)
  return found ? { ok: Number(found[1]), total: Number(found[2]) } : null
}
