// What is on screen, from the address and from what the board knows.
import { address } from './model/address.js'
import { state } from './model/state.js'
import { showInReader } from './views/reader.js'
import { drawRunList } from './views/run-list.js'
import { drawRunPage, placeOf } from './views/run-page.js'
import { drawSidebar } from './views/sidebar.js'

export function draw() {
  const { run: id, file, status, ...place } = address()
  const run = state.runs.find(run => run.id === id)
  const current = run ? placeOf(run) : place
  drawSidebar(current, status)
  showInReader(run, file)
  if (run) drawRunPage(run)
  else drawRunList(current, status)
}
