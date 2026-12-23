// The address says what is on screen: #run=…&file=… or #client=…&project=…&repo=… (empty value: not placed yet).
export const address = () => Object.fromEntries(new URLSearchParams(location.hash.slice(1)))

export const addressOf = place => `#${new URLSearchParams(place)}`

export const goTo = place => {
  location.hash = addressOf(place)
}

// Whether a run or a repo belongs to a client, a project or a repo.
export const isInside = (item, place) =>
  ['client', 'project', 'repo'].every(key => !(key in place) || (item[key] ?? '') === place[key])
