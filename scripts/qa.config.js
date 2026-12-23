// How konstruct runs the browser checks of a run. The QA agent writes only checks.js, so it cannot change how a check is judged.
const os = require('node:os')
const path = require('node:path')

const { QA_OUT: out, QA_URL: baseURL } = process.env
const size = { width: 1280, height: 720 }

module.exports = {
  testDir: out,
  testMatch: 'checks.js',
  outputDir: path.join(out, 'raw'),
  reporter: [['json', { outputFile: path.join(out, 'report.json') }]],
  fullyParallel: true,
  workers: Math.min(4, Math.ceil(os.cpus().length / 2)), // more would only wait for the one local app
  timeout: 0, // limits.command_timeout stops the whole command
  expect: { timeout: 10_000 },
  use: {
    baseURL,
    viewport: size,
    actionTimeout: 30_000,
    navigationTimeout: 30_000,
    video: {
      mode: 'on',
      size,
      fps: 10, // the videos stay with the run's history
      // No title: it would cover the app's own notices, and it repeats what is typed, passwords too.
      show: { actions: { duration: 500, style: { highlight: 'outline: 4px solid #e11d48', title: 'display: none' } } },
    },
  },
}
