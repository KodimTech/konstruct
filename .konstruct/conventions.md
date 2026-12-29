# Convenciones

Líneas del 2026-12-29, con el código del PR #20. Qué hace cada parte del board: `README.md`, sección «Desarrollo».

## Capas

| Capa | Qué va ahí | Ejemplo a seguir |
| --- | --- | --- |
| `scripts/konstruct.py` | Estado de los runs, checks y permisos: decide si una etapa avanza | `cmd_companion` (`:382`), `cmd_guide` (`:1935`) |
| `scripts/github.py` | Todo lo que se pregunta o escribe en GitHub, con el `gh` del usuario | `look` y `merge` (`:208`) |
| `scripts/board.py` | Servidor HTTP local del board | `Handler` (`:449`), `save_answer` (`:148`) |
| `scripts/web/js/lib/` | Utilidades que no saben qué es konstruct | `lib/dom.js`, `lib/format.js` |
| `scripts/web/js/model/` | Qué significa el estado de un run; no dibuja nada | `model/remove.js`, `model/merge.js` |
| `scripts/web/js/views/` | Dibuja lo que dice `model` | `views/merge.js`, `views/results.js` |
| `scripts/web/css/` | Una hoja por pantalla; lo común, en `base.css` | `css/run-page.css`, `css/guide.css` |
| `agents/` | Un subagente por archivo | `agents/security-reviewer.md`, `agents/code-reviewer.md` |
| `skills/` | Un comando por carpeta, con `references/` para lo largo | `skills/run/SKILL.md`, `skills/fix/SKILL.md` |

## Python

- Solo biblioteca estándar. Un archivo por programa, sin paquetes (`scripts/konstruct.py:8`, `scripts/board.py`).
- Sin anotaciones de tipos. Docstring de una línea solo cuando el nombre no basta (`scripts/konstruct.py:232`, `scripts/github.py:218`).
- Constantes arriba, con su porqué al lado; el archivo se divide con `# --- tema` (`scripts/konstruct.py:34`, `scripts/board.py`).
- Cada subcomando es `cmd_<nombre>(a)`, devuelve un diccionario que se imprime como JSON y se registra en `main` con `add(...)` (`scripts/konstruct.py:382`, `:2041`).
- Lo que no se puede hacer lanza `Refused` con un motivo en inglés que dice cómo seguir; sale como `{"refused": …}` y código 1 (`scripts/konstruct.py:79`, `:2118`). GitHub que no contesta es `Unavailable(kind)` (`scripts/github.py:36`).
- El estado se cambia dentro de `with state_of(run)`, que bloquea y guarda; deja rastro con `event` (`scripts/konstruct.py:138`, `:159`).
- Un archivo que otro proceso lee se escribe en un temporal y se cambia con `os.replace` (`scripts/konstruct.py:126`, `scripts/board.py:148`).
- El texto libre llega a la CLI como `@archivo`, nunca dentro del comando (`scripts/konstruct.py:2025`).
- `git` solo por `git(...)` y `gh` solo por `github.gh(...)`, que ponen el tiempo máximo y traducen el error (`scripts/konstruct.py:99`, `scripts/github.py:43`). Excepción: cuando interesa el código de salida, como `git check-ignore` (`scripts/konstruct.py:281`).
- Todo lo que se guarda va en `home()`, que respeta `KONSTRUCT_HOME`; nunca en el repo (`scripts/konstruct.py:91`, `scripts/board.py:45`).
- Un run a medias sobrevive a la actualización del plugin: quien quita o cambia una etapa, un campo o un archivo del run trata lo que dejó la versión anterior al leerlo, no solo al guardar, y conserva la recuperación de lo que pudo quedar a medias. Se prueba con `start`, `stage` y `repair` sobre ese run (`drop_old_stages`, `scripts/konstruct.py:132`; `already_passed`, `:1064`).
- Un permiso sale de un sí que se pasa de forma explícita, nunca de que no quede nada que rechazar. Lo que entra en una ronda sin ser un comentario, como el merge de la base o lo que pide la revisión del usuario, no tiene ID en `--fix`: quien añada algo así a lo que sale en el push le da su propio sí en `cmd_decide`, y prueba también el «no»: `push` falso y `approve` que no arranca.
- Lo que un comando devuelve para que se haga fuera del script, como `setup`, se pierde si la sesión se corta ahí: `start` lo devuelve otra vez al retomar, deducido del estado (`cmd_start`, `scripts/konstruct.py:554`), y un test llama a `start` justo después de ese comando (`tests/test_trial.py:94`).

## Servidor del board

- Una ruta nueva es un método `get_…` o `post_…` en la tabla de `do_GET` o `do_POST` (`scripts/board.py:450`, `:460`).
- Escribir solo por POST, que ya exige venir de la propia página; `is_local` rechaza otros `Host` (`scripts/board.py:479`, `:483`).
- Un archivo se sirve solo si está en una lista conocida; cualquier otro nombre da 404 (`find_document`, `scripts/board.py:120`).
- El servidor decide si algo se puede hacer y vuelve a mirarlo al hacerlo; la página solo lo muestra (`merge_stop`, `scripts/board.py:185`; `scripts/web/js/model/merge.js:1`). Lo leído antes de preguntar a GitHub o de tomar un candado ya es viejo: antes de borrar o cambiar un run, su `state.json` se lee otra vez con el candado tomado, como hace `cmd_repair` con `no_check_running` y `state_of` (`scripts/konstruct.py:1874`).
- `is_same_ticket` existe también en la página: se cambian las dos (`scripts/board.py:221`, `scripts/web/js/model/related.js`). Da por iguales dos PR adoptados sin ticket que se llaman `PR-7` en repos sin relación: quien la use para frenar, permitir o borrar algo exige además la misma `url` o que un repo nombre al otro en su contrato, y lo prueba con dos `PR-7` ajenos.
- Un módulo Python nuevo que use el board se añade a `copy_code`, o el servicio de macOS no lo tendrá (`scripts/board.py:651`).
- El worktree de un run lo usan también las comprobaciones de los otros repos de su ticket (`sibling`, `scripts/konstruct.py:333`), incluso con su run en `done`: quien lo borra toma antes los candados de comprobación y de navegador de esos runs, sin esperar, y los mantiene hasta terminar, `teardown` incluido (`no_other_using`, `scripts/board.py:329`, PR #12).

## Página

- `lib` no importa de `model` ni `views`; `model` no importa de `views` (`scripts/web/js/main.js:1`).
- Los nodos se crean con `el`, `fill` y `refill`. Nunca `innerHTML` con datos: solo lo usan dos iconos constantes, en `views/sidebar.js` y `views/run-list.js` (`scripts/web/js/lib/dom.js:4`).
- Un enlace que viene de fuera pasa por `link`, que solo acepta http y https (`scripts/web/js/lib/dom.js:28`).
- Lo que se redibuja mientras alguien lo usa lleva `data-key`, para conservar el foco (`scripts/web/js/lib/dom.js:19`, `scripts/web/js/views/merge.js`).
- Todo cambio de `state` pasa por `change` (`scripts/web/js/model/state.js:19`).
- Los errores del servidor son códigos (`unsaved`, `order`…) que `model` traduce a frases en un objeto (`TROUBLES`, `scripts/web/js/model/remove.js:8`; `STOPS`, `scripts/web/js/model/merge.js`).
- Los textos que ve la persona van en español; código, comentarios y mensajes de la CLI, en inglés.
- Sin punto y coma, comillas simples, 2 espacios, `function` para lo principal y flechas para lo corto.
- Los colores salen de las variables de `css/base.css:3`, que tienen modo oscuro. Una hoja nueva se enlaza en `index.html`.
- Un dato vacío no es un «sí», y el texto no afirma lo que no se sabe: con `run.pr` nulo la entrega es un commit, sin PR que unir; sin `pullOf(run)`, GitHub no ha contestado; con `merge` nulo, el board no sabe si algo frena el PR (`scripts/web/js/model/stage-result.js:56`, `scripts/web/js/model/comments.js:39`).
- El estado de un run se cuenta en cinco sitios, que no se deben contradecir: listado (`model/situation.js`), pasos (`model/steps.js`), panel de ahora (`views/now-panel.js`), panel de revisión (`views/review-panel.js`) e informe (`views/report.js`). Un caso nuevo es una condición de `model` que usan todos los que lo cuentan, como `isOfOthers` (`scripts/web/js/model/run.js:47`), y su test los compara con `assertScreens` (`tests/test_page_run.py:327`), también con otro repo pendiente, un comentario por responder y el PR unido o cerrado.
- Qué comentario espera al juez se decide en cuatro sitios, comparando con `seen` lo que GitHub da ahora: `cmd_comments` (`scripts/konstruct.py:1475`), `has_open_comments` (`scripts/board.py:214`), `unseenCount` e `isJudged` (`scripts/web/js/model/comments.js:9`, `:117`). Una clase nueva de comentario se mira en los cuatro; la copia guardada en el run solo vale cuando GitHub no da nada. `has_open_comments` y `unseenCount` solo reciben hilos: un texto que salga de ellos no afirma que no quede nada por revisar.

## Agentes y skills

- Un agente declara `name`, `description`, `model: opus`, `effort` y `disallowedTools`; todos bloquean `Agent`, y solo Builder y Spec Writer pueden editar (`agents/builder.md`, `agents/qa.md`).
- Las rutas de un skill usan `${CLAUDE_PLUGIN_ROOT}` y se escriben enteras en cada llamada (`skills/run/SKILL.md`, `skills/board/SKILL.md`).
- Las instrucciones van en inglés, en imperativo. Una regla que el script puede comprobar se comprueba en el script: si algo sin corregir puede llegar a `approve` o al push, `cmd_stage` o `cmd_decide` se niegan, como `cmd_decide` cuando falta el retro (`scripts/konstruct.py:1758`). Dejarlo a cargo del coordinador no es un límite conocido, es un defecto.

## Configuración

- Una clave nueva de `.konstruct/config.json` se añade en `skills/init/assets/config.json`, `load_config` (`scripts/konstruct.py:165`), `skills/init/references/` y la tabla del README.
- Tiene que funcionar sin ella: hay contratos escritos antes de que existiera (`qa`, `scripts/konstruct.py:203`; `limits.parallel`, `:1158`).

## En cada PR

- Un `feat` sube la versión menor de `.claude-plugin/plugin.json` y un `fix` el parche; los PR que solo tocan tests no la suben (historial: 0.15.1, 0.16.1, #8). Mira antes si un PR abierto ya usa el número siguiente.
- Un cambio de comportamiento actualiza el README en el mismo PR.
- Título en inglés, con el formato de los commits. Descripción en español: qué cambia en una o dos frases, `## Cambios`, `## Qué revisar` y `## Límites conocidos` si hay, y `## Prueba` con lo que quedó sin probar (#9, #11, #12).
- Un atajo con límite conocido lleva `shortcut: <límite>, <cuándo mejorarlo>` (`scripts/konstruct.py:1070`, `:1556`).
