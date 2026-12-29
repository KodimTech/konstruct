# Cómo se levanta

Probado el 2026-12-29 con `konstruct.py trial`, en un worktree nuevo de `main` (`62acb82`), sin archivos cambiados.

## Un worktree

No hay nada que instalar ni que copiar: sin `setup`, sin `teardown` y sin archivos ignorados.

1. `git worktree add --detach ../worktrees/konstruct/<nombre> origin/main`
2. `python3 tests/test_config.py` (4 s). La suite completa es `tests/run.sh` (116 s).

Antes tienen que estar instalados Python 3.10+ y git. No hay base de datos ni servicios.

## La app

No hay ninguna: konstruct es un plugin con una CLI, sin pantallas ni servicios. Por eso `qa.enabled` es `false`.

- **Nunca ejecutes `konstruct.py` a mano sin un `KONSTRUCT_HOME` temporal.** Con el real cambia los runs del usuario, y `start` borra además los worktrees de los PR unidos de cualquier repo y avisa a un bot de Orca.
- Pon también un `gh` y un `orca` falsos delante en el `PATH`, como hace `Base.make_tools` (`tests/support/base.py`).

## Lo que comparten los worktrees

Nada: cada test crea su repo y su carpeta. Por eso `limits.parallel` es 3.
