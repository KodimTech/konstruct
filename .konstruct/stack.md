# Stack

Líneas del 2026-12-29, con el código del PR #20.

| Qué | Versión | Evidencia |
| --- | --- | --- |
| Plugin de Claude Code | `version` de `.claude-plugin/plugin.json:3` | `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` |
| Python | 3.10 o posterior, solo biblioteca estándar | `scripts/konstruct.py:6`, `README.md:26` |
| JavaScript de la página | Módulos ES del navegador, sin dependencias ni compilación | `scripts/web/index.html`, `README.md:129` |
| Node | Solo para tests de la página y para QA; QA pide 20 o posterior | `tests/support/page.py:21`, `README.md:117` |
| Playwright | 1.64.1, en `~/.konstruct`, nunca en el repo | `scripts/konstruct.py:61` |
| Sistemas | macOS y Linux; el servicio de inicio de sesión, solo macOS | `scripts/konstruct.py:6`, `scripts/board.py:677` |

- No hay manifiesto de paquetes ni lockfile. La única dependencia es el plugin `ponytail` (`.claude-plugin/plugin.json:7`).
- Herramientas externas que el código llama: `git`, `gh`, `graphify`, `uv` o `pipx`.
- No hay CI, linter, formateador ni comprobador de tipos configurados. Copilot revisa cada PR.
- `claude plugin validate .` ocupa el puesto de `lint`: revisa los manifiestos, no el código.
