# Las etapas por dentro

Konstruct nace de [Shipit](https://github.com/lbarroeta/shipit) y usa [Ponytail](https://github.com/DietrichGebert/ponytail) para construir y revisar.

| Etapa | Qué hace | Qué se comprueba por script |
| --- | --- | --- |
| Intake | Lee el ticket y el código, y escribe el brief en el formato de `/shipit:task-create` | Hay criterios de aceptación y rama |
| Spec Writer | Escribe el spec y sus tests antes que el código | Cada criterio tiene test, y cada test falla con el mensaje previsto |
| Builder | Escribe el cambio mínimo que pasa los tests | Ni los tests ni `spec.json` cambiaron; pasan ellos y los comandos del repo |
| Security Review | Audita el cambio y lo que conecta con él | El código revisado es el construido |
| Code Review | Pasa `ponytail-review` y revisa las convenciones del repo, los casos límite y los tests que faltan | El código revisado es el construido |
| QA | Solo si el repo lo pide: usa la app con Playwright, sin abrir nada en pantalla, y graba un video por criterio | Cada criterio que se ve en pantalla se comprobó o dice por qué no |
| Approver | Commit, PR, y la etiqueta «Seguro para merge» o «Revisión humana», que solo te llega por el chat | El commit es exactamente lo revisado; hay riesgos que obligan a revisión humana |

Los agentes **nunca hacen merge**.

## Qué tests se repiten

- En una corrección, el Spec Writer no repite los tests que ya pasaban y nadie tocó: corren todos después, sobre el código final.
- En la etapa del Builder, un test que ya pasó sobre ese mismo código no se repite; los comandos del repo, siempre.
- Un comando cuyo runner dice que no corrió ningún test no cuenta.

## Las revisiones y sus correcciones

Security Review, Code Review y QA van a la vez, y sus hallazgos se corrigen juntos. Si alguna encuentra algo que corregir, el Spec Writer escribe el test que lo demuestra y le dice al Builder qué hacer en esa ronda. También vuelve al Spec Writer lo que falla en QA.

- **Security Review:** mientras quede una ronda de corrección, todo lo que causa el cambio se arregla antes del PR; en la última, solo lo grave. Lo que ya pasaba sin él [va a otro ticket](tickets.md#qué-entra-en-el-pr-y-qué-va-a-otro-ticket).
- **Code Review:** un permiso, dinero o datos que se puedan perder sin un test que lo note es motivo de cambios. Mientras quede una ronda, también lo es cualquier fallo del cambio con un caso concreto.
- Lo que otro agente dejó sin cubrir se examina, no se da por bueno.

Cuántas rondas hay lo dice [`limits`](configuracion.md#claves). Al atender un PR ya entregado se usa [otra vara](pull-requests.md#qué-se-corrige-ahora-y-qué-espera).

## El modelo y el mapa del código

- Todos los subagentes usan el alias `opus`, así que siguen a la última versión de Opus, con esfuerzo `high`.
- graphify se actualiza antes de cada run. Cada run tiene su propio grafo, con el código exacto de su worktree, y los agentes lo usan para encontrar dónde modificar ([cómo](../skills/run/references/code-map.md)).
