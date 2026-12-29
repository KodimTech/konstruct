# Cómo se levanta

Probado el 2026-12-29 con `konstruct.py trial`, en un worktree nuevo de `main` (`62acb82`): el test, el board y el navegador responden, sin archivos cambiados.

## Un worktree

No hay nada que instalar ni que copiar: sin `setup`, sin `teardown` y sin archivos ignorados.

1. `git worktree add --detach ../worktrees/konstruct/<nombre> origin/main`
2. `python3 tests/test_board.py` (16 s en la prueba). La suite completa es `tests/run.sh` (107 s).

Antes tienen que estar instalados Python 3.10+, git y node. No hay base de datos ni servicios.

## El board

El comando completo está en `qa.services` de `config.json`. Hace tres cosas:

1. Crea un `KONSTRUCT_HOME` temporal y pone `GH_TOKEN=none`.
2. Guarda ahí cuatro runs de `tests/support/page.py`: `started`, `delivered`, `attended` y `fixing`.
3. Ejecuta `python3 scripts/board.py serve --port <puerto>`. Responde en `http://localhost:<puerto>`, sin login.

- **Nunca lo levantes sin ese `KONSTRUCT_HOME`.** Con el real mostraría los runs del usuario, y desde ahí se borran runs y worktrees y se unen PR de verdad. `serve` además borra solo, cada 5 minutos, los worktrees de los PR unidos (desde el PR #12).
- El puerto es libre, así que varios tickets pueden pasar por QA a la vez. El board del usuario usa el 4517: no se toca.
- `start` y `always` no sirven para QA: dejan un proceso en segundo plano, y `always` instala un servicio en macOS.

## Lo que los datos de ejemplo no tienen

- Documentos de los agentes (`brief.md`, `spec.md`…), videos de QA, cliente ni proyecto.
- GitHub: sin sesión no hay diff, hilos, estado del PR ni botón de unir. Lo cubren los tests con un `gh` falso; en QA va a `manual.json`.
- Más de un repo y el mismo ticket en varios.
- Worktrees reales: su ruta no existe.

Un ticket que necesite esos datos en pantalla tiene que ampliar los runs de ejemplo del comando, o dejar el criterio a una persona.

## Lo que comparten los worktrees

Nada: cada test crea su repo, su carpeta y su puerto. Por eso `limits.parallel` es 3.
