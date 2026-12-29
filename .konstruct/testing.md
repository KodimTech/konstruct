# Tests

Líneas del 2026-12-29, con el código del PR #20. Todo es `unittest` de la biblioteca estándar, en `tests/test_<tema>.py`; la ayuda común, en `tests/support/`.

| Comando | Qué corre | Tiempo |
| --- | --- | --- |
| `tests/run.sh` | Todos, 8 a la vez, un proceso por test. Imprime `ok` o `FAIL` por test | 107 s (275 tests) |
| `python3 tests/test_config.py` | Un archivo | 4 s |
| `python3 tests/test_config.py Config.test_every_permission_needs_an_answer` | Un test | menos de 1 s |

- No sirve `python3 -m unittest tests/test_x.py` desde la raíz: no encuentra `support`.
- Para `run` de un criterio usa `python3 tests/test_x.py Clase.test_nombre`: imprime el resumen `Ran N tests`, que los checks exigen; `tests/run.sh` no lo imprime.

## Tipos

| Tipo | Base | Ejemplo a seguir |
| --- | --- | --- |
| CLI, sobre un repo real temporal | `Base` (`tests/support/base.py:28`) | `tests/test_config.py:8` |
| Servidor del board, por HTTP | `BoardBase` (`tests/support/board.py:14`) | `tests/test_board.py:18` |
| Página, con node y sin navegador | `PageBase` (`tests/support/page.py:22`) | `tests/test_page_model.py:33` |

## Ayudas

- `self.k("config", refused="…")` llama a la CLI y comprueba el motivo del rechazo (`tests/support/base.py:102`).
- `to_build`, `to_review`, `to_approve` y `to_delivered` dejan el run en ese punto (`tests/support/base.py:196`).
- `self.artifact(nombre, texto)` escribe lo que escribiría un agente; `self.add_origin()` da un remoto (`tests/support/base.py:124`, `:81`).
- `self.tool("gh", script)` pone un programa falso antes que el real; las respuestas de GitHub salen de `tests/support/github.py`.
- `self.ask(ruta, …)` y `self.ask_json(…)` hablan con el board; para escribir, con `**self.ours` (`tests/support/board.py:42`).
- `self.draw(script, …)` dibuja la página; `assertShows` y `assertHides` miran su texto. Los runs parten de `a_run`, `STARTED`, `DELIVERED`, `ATTENDED` y `FIXING` (`tests/support/page.py:30`, `:56`).

## Reglas

- El nombre dice la conducta en una frase: `test_push_needs_a_remote_and_paths_are_required`. La clase agrupa por tema.
- Se prueba por fuera: la CLI como proceso, el board por HTTP y la página por lo que muestra. `konstruct` o `github` solo se importan para probar una función suelta (`tests/test_checks.py`, `tests/test_stacked.py`).
- Git, archivos y procesos son reales. Falsos, solo los programas externos: `gh`, `graphify`, `uv`, Playwright y, desde el PR #12, `orca`.
- Cada test crea su repo, su `KONSTRUCT_HOME` y su puerto, porque corren a la vez. Nunca `~/.konstruct` ni un puerto fijo.
- Un archivo nuevo empieza con un docstring de una línea y termina con `unittest.main()`: `run.sh` lo encuentra por `class` y `def test_`.
- Un run de mentira lleva los datos que la CLI guarda en ese caso, no solo la marca que se prueba: un PR adoptado y corregido se entrega con `classification` `human` y `guide` vacía (`scripts/konstruct.py:1350`), pero `ATTENDED` trae una guía de dos pasos. Se cambia como en `SAFE` (`tests/test_page_merge.py:7`).
