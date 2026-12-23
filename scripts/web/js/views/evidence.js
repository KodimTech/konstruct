// The evidence that the script keeps as JSON, for people: what failed first, and the detail one click away.
import { chip, el } from '../lib/dom.js'
import { dateAndHour } from '../lib/format.js'
import { CHECKS } from '../model/labels.js'
import { lessonBox } from './threads.js'

// The nodes that show a JSON document. Null when there is no better way than its own text.
export function evidence(run, file, data) {
  if (file === 'check-qa.json') return qaCheck(run, data)
  if (file === 'spec.json') return data.criteria.map(criterion)
  if (file === 'mutations.json') return data.map(plannedMutation)
  if (file === 'retro.json') return data.map(lessonBox)
  const [, check] = file.match(/^check-(\w+)\.json$/) || []
  return check ? checkResults(check, data) : null
}

const code = text => el('p', el('code', text))

const item = (tone, id, about, ...body) =>
  el(
    'details',
    { class: `thread proof ${tone}` },
    el('summary', el('b', id), el('span', about)),
    el('div', { class: 'said' }, ...body),
  )

function section(title, items) {
  return items.length ? [el('h2', `${title} (${items.length})`), ...items] : []
}

// --- the tests before and after the build, and the mutations

function checkResults(check, { results, at }) {
  const isMutation = check === 'mutate'
  const bad = results.filter(result => !result.ok).map(checkResult)
  const good = results.filter(result => result.ok).map(checkResult)
  return [
    el('h1', `${good.length} de ${results.length} ${CHECKS[check]}`),
    el('p', dateAndHour(at)),
    ...section(isMutation ? 'Sobreviven' : 'No cumplen', bad),
    ...section(isMutation ? 'Detectadas' : 'Cumplen', good),
  ]
}

function checkResult(result) {
  const { ok, id, why, file, run, output } = result
  const isMutation = result.old != null
  return item(
    ok ? 'done' : 'changes',
    id,
    isMutation ? el('code', brokenLine(result)) : run,
    why && el('p', whyInWords(why)),
    file && code(file),
    ...change(result),
    run && code(run),
    output && el('pre', output),
  )
}

const WHY = {
  survived: 'Ningún test nota este cambio.',
  inconclusive: 'No concluye: se agotó el tiempo o falta el comando.',
  'guard must': 'Debía pasar desde antes.',
  'must fail': 'Debía fallar con el mensaje previsto.',
}

function whyInWords(why) {
  const known = Object.keys(WHY).find(start => why.startsWith(start))
  return known ? WHY[known] : why
}

// The line that a mutation broke tells one from another; the file is usually the same.
function brokenLine(mutation) {
  const before = mutation.old.split('\n')
  const after = mutation.new.split('\n')
  const broken = after.find((line, i) => line !== before[i]) ?? before[after.length] ?? ''
  return broken.trim() || 'línea borrada'
}

function change(mutation) {
  if (mutation.old == null) return []
  return [el('pre', { class: 'del' }, mutation.old), el('pre', { class: 'add' }, mutation.new)]
}

const plannedMutation = mutation =>
  item('', mutation.ac, mutation.why || mutation.file, code(mutation.file), ...change(mutation))

// --- the tests of each criterion

const criterion = ({ id, manual, tests, guard, red_match: failure, run }) =>
  item(
    manual ? 'changes' : 'done',
    id,
    manual ? 'Se comprueba a mano' : tests.join(', '),
    manual && el('p', manual),
    guard && el('p', el('b', 'Ya pasaba: '), guard),
    !guard && failure && el('p', el('b', 'Debe fallar con: '), el('code', failure)),
    run && code(run),
  )

// --- what QA saw in the browser

function qaCheck(run, data) {
  const { results, manual, services, down, at, tree_changed: codeChanged } = data
  const passed = results.filter(result => result.ok)
  const failed = results.filter(result => !result.ok)
  // The date is part of the address: another round must not show the old video.
  const mediaUrl = name => `/api/media?${new URLSearchParams({ run: run.id, name, at })}`
  return [
    el('h1', qaTitle(data, passed.length)),
    el('p', dateAndHour(at), ...services.flatMap(serviceText)),
    down && el('pre', down),
    codeChanged && el('p', { class: 'notice' }, 'El código cambió durante las pruebas: la app escribió archivos que git no ignora, o alguien lo editó.'),
    ...[...failed, ...passed].map(result => recording(result, mediaUrl)),
    ...manualList(manual),
  ].filter(Boolean)
}

function qaTitle({ down, results }, passed) {
  if (down) return 'QA no pudo abrir la app'
  if (!results.length) return 'Nada se pudo probar en el navegador'
  return `${passed} de ${results.length} ${CHECKS.qa} en el navegador`
}

const serviceText = ({ name, repo, at, already_running: wasRunning }) => [
  ' · ',
  name,
  ' de ',
  el('code', `${repo} @ ${at}`),
  wasRunning && ' (ya estaba en marcha)',
]

const recording = ({ id, criterion, ok, seconds, why, video, screenshot }, mediaUrl) =>
  el(
    'section',
    { class: 'seen' },
    el('h2', `${id}: ${criterion || 'sin descripción'}`),
    el(
      'p',
      { class: 'chips' },
      ok ? chip('Se cumple', 'done') : chip('No se cumple', 'changes'),
      `${seconds} s`,
    ),
    why && el('pre', why),
    el('video', {
      src: video && mediaUrl(video),
      poster: screenshot && mediaUrl(screenshot),
      controls: '',
      preload: 'metadata',
      'aria-label': `Grabación de ${id}`,
    }),
  )

function manualList(manual) {
  if (!manual.length) return []
  const items = manual.map(({ id, why }) => el('li', el('b', id), `: ${why}`))
  return [el('h2', `Falta que lo pruebe una persona (${manual.length})`), el('ul', ...items)]
}
