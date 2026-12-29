# konstruct

Un plugin de Claude Code que lleva un ticket hasta un pull request de GitHub, con sus tests y ya revisado, mediante una línea fija de subagentes.

- **Para quién:** equipos que ya trabajan con tickets y pull requests, y quieren delegar los que están bien definidos.
- **Qué recibes:** un PR y, en el chat, su clasificación: «Seguro para merge» o «Revisión humana». Si debe mirarlo una persona, también una guía con qué decidir, probar y leer.
- **Qué no hace:** los agentes **nunca hacen merge**, eso lo decides tú. Tampoco crea el ticket del que parte, ni PRD, MVP o diseño: solo código.

```
Intake → Spec Writer → Builder ─┬→ Security Review ─┬→ Approver → PR
              ↑                 ├→ Code Review ─────┤
              │                 └→ QA (opcional) ───┤
              └──────── si algo falla ──────────────┘
```

| Etapa | Qué hace |
| --- | --- |
| Intake | Lee el ticket y el código, y escribe el encargo con sus criterios de aceptación |
| Spec Writer | Escribe el spec y sus tests, antes que el código |
| Builder | Escribe el cambio mínimo que pasa los tests y los comandos del repo |
| Security Review | Audita el cambio y lo que conecta con él |
| Code Review | Busca fallos, casos límite, convenciones rotas y tests que faltan |
| QA | Solo si el repo lo pide: usa la app en un navegador y graba un video por criterio |
| Approver | Hace el commit, abre el PR y lo clasifica |

Un script comprueba cada paso antes de dejar avanzar al siguiente: [qué se comprueba en cada etapa](docs/etapas.md).

## Instalar

Necesitas:

- Claude Code, git, Python 3.10 o posterior, y macOS o Linux.
- `gh` con tu sesión de GitHub iniciada, para crear el PR.
- [graphify](https://github.com/Graphify-Labs/graphify), el mapa del código que usan los agentes. `init` lo instala con tu permiso, mediante `uv` o `pipx`, y konstruct lo mantiene en su última versión; el paquete oficial es `graphifyy`, con doble `y`.
- El MCP de tu tracker conectado en Claude Code, si tus tickets están en uno. No hace falta para issues de GitHub ni para tickets en un archivo markdown.

En una terminal:

```
claude plugin marketplace add DietrichGebert/ponytail
claude plugin marketplace add KodimTech/konstruct
claude plugin install konstruct@konstruct
```

[Ponytail](https://github.com/DietrichGebert/ponytail), con el que konstruct construye y revisa, se instala como dependencia. Los comandos `/konstruct:` aparecen en una sesión nueva de Claude Code.

Para actualizarlo, y después abrir una sesión nueva:

```
claude plugin marketplace update konstruct
claude plugin update konstruct@konstruct
```

Si usaste la versión 0.31 o una anterior, [apaga también su servicio local](docs/servicio-antiguo.md).

## Tu primer ticket

Abre Claude Code en la carpeta de tu repo y sigue estos tres pasos.

### 1. Prepara el repo: `/konstruct:init`

Se hace una vez por repo. Detecta el stack, los comandos, los tests y las convenciones, y lo escribe en `.konstruct/`.

- **Cuándo pregunta:** te entrevista después de mirar el repo, con una recomendación en cada pregunta. Decides qué pueden hacer los agentes fuera de tu máquina, en qué idioma escriben y cuándo debe revisar una persona.
- **Para llegar a un PR**, autoriza que lo cree: listo para revisar o en borrador. Sin ese permiso, el trabajo se queda en una rama o en un commit local.
- **Qué entrega:** la configuración y, si lo permites, la prueba de que un worktree nuevo funciona. Si eliges compartir `.konstruct/` con el equipo, el commit lo haces tú.

### 2. Ejecuta el ticket: `/konstruct:run`

Si no usas el modo sin confirmaciones, [crea antes las carpetas donde escriben los agentes](docs/tickets.md#dónde-queda-todo), `~/.konstruct/runs/` y `../worktrees/<repo>`. Agrégalas a `permissions.additionalDirectories`, en los ajustes de Claude Code, y abre una sesión nueva.

```
/konstruct:run KATHY-142
```

Cambia `KATHY-142` por el ID o la URL de tu ticket, o por la ruta de un archivo markdown. Trabaja en su propio worktree, sin tocar tu checkout, y recorre toda la línea.

- **Cuándo pregunta:** solo si no puede seguir bien sin ti. Por ejemplo, si falta una regla de negocio o un acceso, hay una dependencia sin cumplir o las correcciones no convergen.
- **Qué entrega:** el PR y, en el chat, su clasificación con los motivos, cómo va el CI y la guía si pide revisión humana.
- **Si la sesión se corta**, repite el mismo comando: retoma el run donde quedó.

### 3. Atiende el PR: `/konstruct:fix`

```
/konstruct:fix KATHY-142
```

Lee los comentarios del PR, los checks del CI que fallaron y los conflictos con la rama base. Un juez que no escribió el código examina cada comentario; lo que procede y no puede esperar se corrige y pasa otra vez por la línea.

- **Cuándo pregunta:** antes del push, con los veredictos, el cambio y las respuestas a la vista. Las correcciones de los comentarios de Copilot pueden subirse sin preguntarte, si el repo lo activa.
- **Qué entrega:** el mismo PR corregido y cada comentario respondido, hasta donde lleguen tus permisos.
- **Si quien pide el cambio eres tú**, escríbelo detrás del ticket: `/konstruct:fix KATHY-142 <qué corregir>`. Se corrige, se revisa y se sube sin otra pregunta, salvo que haya comentarios o conflictos esperando tu sí.

Cuando estés conforme, une el PR tú.

## Antes de decidirte

- **Tiempo y costo:** cada ticket pasa por todas las etapas con Opus, también los triviales. Uno de prueba, con 9 líneas de código y una corrección, tardó 8 minutos y costó 4,31 USD.
- **«Seguro para merge» es una recomendación**, basada en reglas y en el criterio del Approver, no una garantía.
- **Un test flojo puede pasar:** nadie rompe el código para comprobar que los tests lo notan. El Code Review lo juzga leyéndolos.
- **Dos tickets a la vez** necesitan dos sesiones y una base de datos de pruebas por worktree. Si la comparten, ejecútalos de uno en uno.
- **Los worktrees de los PR unidos se borran solos**, con el comando de limpieza (`teardown`) que tenga el repo. Uno mal escrito puede borrar tu base de desarrollo: lee [cómo escribirlo](docs/worktrees.md#cómo-escribir-el-teardown).
- **La QA en navegador** necesita además [Node, Playwright y datos en tu base local](docs/qa.md).

## Guías

| Guía | Qué encuentras |
| --- | --- |
| [Ejecutar un ticket](docs/tickets.md) | [Partir de la rama de otro PR](docs/tickets.md#pr-apilados), tickets en varios repos, PR duplicados y qué recibes al terminar |
| [Atender un PR](docs/pull-requests.md) | Comentarios, Copilot, CI, conflictos, PR que no hizo konstruct y las reglas que aprende |
| [Configuración y permisos](docs/configuracion.md) | Cada clave y cada permiso, la prueba de `init` y los avisos a Orca |
| [Worktrees](docs/worktrees.md) | Cuándo se borran, cómo escribir la limpieza y qué hacer si uno se queda |
| [QA en navegador](docs/qa.md) | Qué necesita, dónde quedan los videos y sus límites |
| [Las etapas por dentro](docs/etapas.md) | Qué comprueba el script, las rondas de corrección y el modelo |
| [Quitar el servicio antiguo](docs/servicio-antiguo.md) | Solo si usaste la 0.31 o una anterior |

## Desarrollo

`tests/run.sh` corre los tests en paralelo y `claude plugin validate .` revisa el plugin. Para probarlo sin instalar: `claude --plugin-dir <ruta>`.
