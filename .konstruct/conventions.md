# Convenciones

Líneas del 2026-12-29, con el código de los PR #18 y #20.

## Capas

| Capa | Qué va ahí | Ejemplo a seguir |
| --- | --- | --- |
| `scripts/konstruct.py` | Estado de los runs, checks y permisos: decide si una etapa avanza | `cmd_companion` (`:384`), `cmd_guide` (`:1966`) |
| `scripts/github.py` | Todo lo que se pregunta o escribe en GitHub, con el `gh` del usuario | `about` y `resolve` |
| `agents/` | Un subagente por archivo | `agents/security-reviewer.md`, `agents/code-reviewer.md` |
| `skills/` | Un comando por carpeta, con `references/` para lo largo | `skills/run/SKILL.md`, `skills/fix/SKILL.md` |

## Python

- Solo biblioteca estándar. Un archivo por programa, sin paquetes (`scripts/konstruct.py:8`, `scripts/github.py`).
- Sin anotaciones de tipos. Docstring de una línea solo cuando el nombre no basta (`scripts/konstruct.py:234`).
- Constantes arriba, con su porqué al lado; el archivo se divide con `# --- tema` (`scripts/konstruct.py:34`).
- Cada subcomando es `cmd_<nombre>(a)`, devuelve un diccionario que se imprime como JSON y se registra en `main` con `add(...)` (`scripts/konstruct.py:384`, `:2290`).
- Lo que no se puede hacer lanza `Refused` con un motivo en inglés que dice cómo seguir; sale como `{"refused": …}` y código 1 (`scripts/konstruct.py:81`, `:2362`). GitHub que no contesta es `Unavailable(kind)` (`scripts/github.py:29`).
- El estado se cambia dentro de `with state_of(run)`, que bloquea y guarda; deja rastro con `event` (`scripts/konstruct.py:140`, `:161`).
- Un archivo que otro proceso lee se escribe en un temporal y se cambia con `os.replace` (`scripts/konstruct.py:128`).
- El texto libre llega a la CLI como `@archivo`, nunca dentro del comando (`scripts/konstruct.py:2267`).
- `git` solo por `git(...)` y `gh` solo por `github.gh(...)`, que ponen el tiempo máximo y traducen el error (`scripts/konstruct.py:101`, `scripts/github.py:36`). Excepción: cuando interesa el código de salida, como `git check-ignore` (`scripts/konstruct.py:283`).
- Todo lo que se guarda va en `home()`, que respeta `KONSTRUCT_HOME`; nunca en el repo (`scripts/konstruct.py:93`).
- Un run a medias sobrevive a la actualización del plugin: quien quita o cambia una etapa, un campo o un archivo del run trata lo que dejó la versión anterior al leerlo, no solo al guardar, y conserva la recuperación de lo que pudo quedar a medias. Se prueba con `start`, `stage` y `repair` sobre ese run (`drop_old_stages`, `scripts/konstruct.py:134`; `already_passed`, `:1082`).
- Un permiso sale de un sí que se pasa de forma explícita, nunca de que no quede nada que rechazar. Lo que entra en una ronda sin ser un comentario, como el merge de la base o lo que pide la revisión del usuario, no tiene ID en `--fix`: quien añada algo así a lo que sale en el push le da su propio sí en `cmd_decide`, y prueba también el «no»: `push` falso y `approve` que no arranca.
- Lo que un comando devuelve para que se haga fuera del script, como `setup`, se pierde si la sesión se corta ahí: `start` lo devuelve otra vez al retomar, deducido del estado (`cmd_start`, `scripts/konstruct.py:568`), y un test llama a `start` justo después de ese comando (`tests/test_trial.py:111`).

## Runs y worktrees

- Lo leído antes de preguntar a GitHub o de tomar un candado ya es viejo: antes de borrar o cambiar un run, su `state.json` se lee otra vez con el candado tomado, como hacen `cmd_repair` con `no_check_running` y `state_of` (`scripts/konstruct.py:1903`) y `clean_one`.
- `is_same_ticket` da por iguales dos PR adoptados sin ticket que se llaman `PR-7` en repos sin relación: quien la use para frenar, permitir o borrar algo exige además la misma `url` o que un repo nombre al otro en su contrato (`may_use`, `scripts/konstruct.py`), y lo prueba con dos `PR-7` ajenos.
- El worktree de un run lo usan también las comprobaciones de los otros repos de su ticket (`sibling`, `scripts/konstruct.py:335`), incluso con su run en `done`: quien lo borra toma antes los candados de comprobación y de navegador de esos runs, sin esperar, y los mantiene hasta terminar, `teardown` incluido (`no_other_using`, `scripts/konstruct.py`, PR #12).
- Lo que `start` hace además de empezar el trabajo pedido no lo detiene: si falla, la respuesta lleva el motivo y el skill lo dice (`clean_merged`, `upgrade_graphify`, `scripts/konstruct.py`).

## Agentes y skills

- Un agente declara `name`, `description`, `model: opus`, `effort` y `disallowedTools`; todos bloquean `Agent`, y solo Builder y Spec Writer pueden editar (`agents/builder.md`, `agents/qa.md`).
- Las rutas de un skill usan `${CLAUDE_PLUGIN_ROOT}` y se escriben enteras en cada llamada (`skills/run/SKILL.md`, `skills/fix/SKILL.md`).
- Las instrucciones van en inglés, en imperativo. Una regla que el script puede comprobar se comprueba en el script: si algo sin corregir puede llegar a `approve` o al push, `cmd_stage` o `cmd_decide` se niegan, como `cmd_decide` cuando falta el retro (`scripts/konstruct.py:1788`). Dejarlo a cargo del coordinador no es un límite conocido, es un defecto.

## Configuración

- Una clave nueva de `.konstruct/config.json` se añade en `skills/init/assets/config.json`, `load_config` (`scripts/konstruct.py:167`), `skills/init/references/` y la tabla de `docs/configuracion.md`.
- Tiene que funcionar sin ella: hay contratos escritos antes de que existiera (`qa`, `scripts/konstruct.py:205`; `limits.parallel`, `:1176`).

## Documentación

- El README es la entrada: qué es konstruct, instalarlo, el primer ticket, los límites que deciden si usarlo y los enlaces a las guías. Todo lo demás, como un caso, una clave, un permiso u otro límite, va en la guía de su tema, en `docs/`.
- El README no pasa de 1.200 palabras, ni sus viñetas de dos frases; una guía nueva se enlaza desde él. Lo comprueba `tests/test_docs.py`.

## En cada PR

- Un `feat` sube la versión menor de `.claude-plugin/plugin.json` y un `fix` el parche; los PR que solo tocan tests no la suben (historial: 0.15.1, 0.16.1, #8). Mira antes si un PR abierto ya usa el número siguiente.
- Un cambio de comportamiento actualiza su guía de `docs/` en el mismo PR, y el README solo si cambia algo de lo que va en él (`Documentación`).
- Título en inglés, con el formato de los commits. Descripción en español: qué cambia en una o dos frases, `## Cambios`, `## Qué revisar` y `## Límites conocidos` si hay, y `## Prueba` con lo que quedó sin probar (#9, #11, #12).
- Un atajo con límite conocido lleva `shortcut: <límite>, <cuándo mejorarlo>` (`scripts/konstruct.py:1088`, `:1577`).
