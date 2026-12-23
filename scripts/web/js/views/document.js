// A document of a run, as the agents wrote it or as the script counted it.
import { el } from '../lib/dom.js'
import { markdown } from '../lib/markdown.js'
import { evidence } from './evidence.js'

export function documentNodes(run, file, text) {
  if (!file.endsWith('.json')) return markdown(text.replace(/<!--[\s\S]*?-->/g, ''))
  const asText = [el('pre', text)]
  try {
    return evidence(run, file, JSON.parse(text)) || asText
  } catch {
    return asText // an agent may write something else
  }
}

// The sections of a long document, to jump to them.
export function sectionButtons(doc) {
  const titles = [...doc.querySelectorAll('h2')]
  if (titles.length < 3) return []
  return titles.map(title => el('button', { onclick: () => title.scrollIntoView() }, title.textContent))
}
