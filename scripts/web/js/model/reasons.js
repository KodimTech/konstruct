// Why a person has to review the change: the reasons that the script writes, in words. The approver's own stay as they are.
const SENSITIVE = /^(?:sensitive path: (.+) \(.*\)|binary file: (.+))$/

const REASONS = [
  [
    /^(\d+) changed lines, over the limit of (\d+)$/,
    (lines, limit) => `${Number(lines).toLocaleString('es')} líneas cambiadas, sobre el límite de ${limit}`,
  ],
  [
    /^criteria without an automated test: (.+)$/,
    criteria => `${criteria.split(', ').length} criterios sin test automático`,
  ],
  [/^finding accepted by the user: (.+)$/s, finding => `hallazgo que aceptaste: ${finding}`],
  [
    /^fixes of Copilot's comments that went out without asking: (\d+)$/,
    fixes => `correcciones de comentarios de Copilot que se subieron sin preguntarte: ${fixes}`,
  ],
  [
    /^criteria that the browser could not prove: (.+)$/,
    criteria => `QA no pudo probar en el navegador: ${criteria}`,
  ],
  [/^QA could not open the app: (.+)$/s, why => `QA no pudo abrir la app: ${why}`],
  [
    /^konstruct did not write or review the rest of this pull request$/,
    () => 'konstruct no escribió ni revisó el resto de este PR, solo lo que corrigió',
  ],
]

export function reasonsInWords(reasons) {
  const files = reasons.map(reason => reason.match(SENSITIVE)).filter(Boolean)
  const others = reasons.filter(reason => !SENSITIVE.test(reason)).map(reasonInWords)
  if (!files.length) return others
  return [...others, `archivos delicados: ${files.map(([, path, binary]) => path || binary).join(', ')}`]
}

function reasonInWords(reason) {
  for (const [pattern, words] of REASONS) {
    const found = reason.match(pattern)
    if (found) return words(...found.slice(1))
  }
  return reason
}
