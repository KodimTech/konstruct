const isShown = child => child != null && child !== false && child !== ''

// el('p', 'Hola') or el('p', { class: 'note' }, 'Hola'): the attributes are optional, and null children are left out.
// Everything shown comes from tickets and agents: text nodes only, never innerHTML.
export function el(tag, ...content) {
  const hasProps = content[0]?.constructor === Object
  const [props, ...children] = hasProps ? content : [{}, ...content]
  const node = document.createElement(tag)
  for (const [name, value] of Object.entries(props)) {
    if (name.startsWith('on')) node[name] = value
    else if (value != null) node.setAttribute(name, value)
  }
  node.append(...children.filter(isShown))
  return node
}

export const fill = (node, ...children) => node.replaceChildren(...children.filter(isShown))

// The same, for what is drawn again while someone uses it: the focus stays on what has the same data-key.
export function refill(node, ...children) {
  const active = document.activeElement
  const focused = active && node.contains(active) && active.closest('[data-key]')?.dataset.key
  fill(node, ...children)
  if (focused) withKey(node, focused)?.focus({ preventScroll: true })
}

// Only web addresses become links: any other scheme stays as text.
export function link(href, text, className) {
  if (!/^https?:\/\//.test(href || '')) return text
  return el('a', { href, target: '_blank', rel: 'noreferrer', class: className }, text)
}

export const chip = (text, tone) => el('span', { class: `tag ${tone}` }, text)

// A <details> that stays as the user left it when it is drawn again. `memory` is the Map that remembers it.
export function foldable(memory, key, openAtFirst, details) {
  details.open = memory.get(key) ?? openAtFirst
  details.querySelector('summary').addEventListener('click', () => memory.set(key, !details.open))
  return details
}

export const withKey = (root, key) => root.querySelector(`[data-key="${CSS.escape(key)}"]`)
