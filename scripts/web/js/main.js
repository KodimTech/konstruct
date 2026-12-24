// The board in the browser. `lib` has no idea of what konstruct is; `model` says what the state of a run means, without
// drawing anything; `views` draws it. This file starts it all and keeps it up to date.
import { timeSince } from './lib/format.js'
import { address } from './model/address.js'
import { forgetStoredAnswers, sendAnswers } from './model/answers.js'
import { readPulls } from './model/pulls.js'
import { change, onChange, state } from './model/state.js'
import { draw } from './page.js'
import { setUpReader } from './views/reader.js'
import { setUpFilters } from './views/run-list.js'
import { setUpSidebar } from './views/sidebar.js'

const READ_RUNS_EVERY = 2000

// Another page starts at the top. A document opens over the page, which stays where it was.
function pageOnScreen() {
  const { file, step, ...page } = address()
  return JSON.stringify(page)
}

function followAddress() {
  let page = pageOnScreen()
  window.onhashchange = () => {
    const before = page
    page = pageOnScreen()
    draw()
    if (page !== before) scrollTo(0, 0)
  }
}

let lastRuns = ''

// Drawn again only on change: it keeps the scroll, the focus and the selection while nothing happens.
async function readRuns() {
  const offline = document.getElementById('offline')
  try {
    const text = await (await fetch('/api/runs')).text()
    offline.hidden = true
    const isNew = text !== lastRuns
    if (isNew) {
      lastRuns = text
      Object.assign(state, JSON.parse(text))
    }
    if (forgetStoredAnswers() || isNew) change()
    if (isNew) readPulls()
    sendAnswers()
    updateClocks()
  } catch {
    offline.hidden = false
  }
  setTimeout(readRuns, READ_RUNS_EVERY)
}

function updateClocks() {
  for (const node of document.querySelectorAll('[data-since]'))
    node.textContent = timeSince(node.dataset.since)
}

setUpSidebar()
setUpReader()
setUpFilters()
onChange(draw)
followAddress()
readRuns()
