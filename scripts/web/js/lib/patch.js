const KINDS = { '+': 'add', '-': 'del' }

// Each line of a patch with its number in the old file and in the new one.
export function* linesOf(patch) {
  let left = 0
  let right = 0
  for (const text of patch.split('\n')) {
    const hunk = text.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)/)
    if (hunk) {
      left = Number(hunk[1])
      right = Number(hunk[2])
      yield { kind: 'hunk', text }
      continue
    }
    const sign = text[0]
    if (!sign || sign === '\\') continue
    yield { kind: KINDS[sign] || 'same', text, left, right }
    if (sign !== '+') left++
    if (sign !== '-') right++
  }
}

const AROUND = 3

// The part of a patch that touches some lines of the new file, with a little around them.
export function excerpt(patch, from, to) {
  const isNear = line => line.kind !== 'hunk' && line.right >= from - AROUND && line.right <= to + AROUND
  const lines = [...linesOf(patch)].filter(isNear)
  if (!lines.length) return ''
  return [`@@ -${lines[0].left} +${lines[0].right} @@`, ...lines.map(line => line.text)].join('\n')
}
