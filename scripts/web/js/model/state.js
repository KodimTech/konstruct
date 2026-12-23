// What the board knows. The server gives the runs and the repos; GitHub, the pull requests.
export const state = {
  runs: [],
  repos: [],
  pulls: {}, // what GitHub says of the pull request of each run, by the id of the run
}

export const pullOf = run => state.pulls[run.id]

// What the user unfolded, for as long as the page lives.
export const unfolded = new Map()

let draw = () => {}
export const onChange = callback => {
  draw = callback
}

// Every change to what the board knows goes through here, so that the page always shows it.
export function change(values = {}) {
  Object.assign(state, values)
  draw()
}
