// The words the page uses for the names that the script writes.

// The agents of the line, in order: what each does, its document and what else it leaves.
export const STAGES = {
  intake: { name: 'Intake', does: 'Entiende qué pide el ticket', doc: 'brief.md', extra: [] },
  spec: {
    name: 'Spec Writer',
    does: 'Escribe primero los tests',
    doc: 'spec.md',
    extra: ['spec.json', 'check-red.json'],
  },
  build: {
    name: 'Builder',
    does: 'Escribe el código que los pasa',
    doc: 'build.md',
    extra: ['check-green.json'],
  },
  security: { name: 'Security Review', does: 'Busca fallos de seguridad', doc: 'security.md', extra: [] },
  review: { name: 'Code Review', does: 'Revisa la calidad del código', doc: 'review.md', extra: [] },
  // Only in runs of older versions: it broke the code on purpose to see if the tests noticed.
  verify: {
    name: 'Cobertura',
    does: 'Comprueba que los tests detecten errores',
    doc: 'verify.md',
    extra: ['check-mutate.json', 'mutations.json'],
  },
  qa: { name: 'QA', does: 'Prueba la app en un navegador', doc: 'check-qa.json', extra: ['qa.md'] },
  approve: { name: 'Approver', does: 'Hace el commit y abre el PR', doc: 'pr.md', extra: [] },
}

export const stageName = stage => STAGES[stage].name

export const STATUS = {
  pending: 'Pendiente',
  running: 'En curso',
  done: 'Listo',
  changes: 'Pide cambios',
  blocked: 'Bloqueado',
}

export const FILES = {
  'brief.md': 'Brief',
  'spec.md': 'Especificación',
  'spec.json': 'Tests por criterio',
  'check-red.json': 'Tests antes del build',
  'build.md': 'Qué cambió',
  'conflicts.md': 'Cómo se resolvieron los conflictos',
  'check-green.json': 'Tests después del build',
  'verify.md': 'Informe de cobertura',
  'mutations.json': 'Mutaciones planeadas',
  'check-mutate.json': 'Mutaciones',
  'security.md': 'Revisión de seguridad',
  'review.md': 'Revisión de código',
  'check-qa.json': 'Evidencia en video',
  'qa.md': 'Informe de QA',
  'comments.json': 'Comentarios que leyó el juez',
  'verdicts.json': 'Veredictos sobre los comentarios',
  'retro.json': 'Retro',
  'pr.md': 'Pull request',
  'guide.json': 'Tu revisión',
}

// What the count of each check of the script means: "7 de 7 en verde".
export const CHECKS = { red: 'como se esperaba', green: 'en verde', mutate: 'detectadas', qa: 'comprobados' }

export const VERDICTS = {
  applies: { name: 'Procede', tone: 'changes' },
  other_fix: { name: 'Procede con otro arreglo', tone: 'changes' },
  rejected: { name: 'No procede', tone: 'bot' },
  done: { name: 'Ya resuelto', tone: 'done' },
  preference: { name: 'Preferencia sin regla', tone: 'bot' },
  scope: { name: 'Cambia el alcance', tone: 'running' },
  nothing: { name: 'No pide cambios', tone: 'bot' },
  later: { name: 'Procede, pero puede esperar', tone: 'bot' },
}

// Why GitHub could not be read.
const GITHUB_ERRORS = {
  missing: 'Falta la CLI de GitHub. Instala gh y ejecuta gh auth login.',
  auth: 'gh no tiene una sesión válida. Ejecuta gh auth login.',
  network: 'Sin conexión con GitHub.',
  access: 'GitHub no encuentra este PR, o tu cuenta de gh no tiene acceso.',
  other: 'GitHub devolvió un error.',
}
export const githubError = kind => GITHUB_ERRORS[kind] || GITHUB_ERRORS.other
