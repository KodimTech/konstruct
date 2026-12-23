// What GitHub says of each pull request: asked now and then, and as soon as something here may have changed it.
import { change, state } from './state.js'

const EVERY = 120000
const WHILE_STOPPED = 15000 // someone waits for the button that merges: a check ends, or somebody approves in GitHub
let next

// Only while someone is looking.
export async function readPulls() {
  if (!document.hidden && state.runs.some(run => run.pr)) {
    try {
      const pulls = await (await fetch('/api/pending')).json()
      if (JSON.stringify(pulls) !== JSON.stringify(state.pulls)) change({ pulls })
    } catch {} // the lists stay as they were
  }
  const isStopped = Object.values(state.pulls).some(pull => pull.merge?.stop)
  clearTimeout(next)
  next = setTimeout(readPulls, isStopped ? WHILE_STOPPED : EVERY)
}
