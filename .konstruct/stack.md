# Stack

Líneas de `main` en `4243e8c`.

| Qué | Versión | Evidencia |
| --- | --- | --- |
| Plugin de Claude Code | `version` de `.claude-plugin/plugin.json:3` | `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` |
| Python | 3.10 o posterior, solo biblioteca estándar | `scripts/konstruct.py:6`, `README.md:25` |
| JavaScript de la página | Módulos ES del navegador, sin dependencias ni compilación | `scripts/web/index.html`, `README.md:120` |
| Node | Solo para tests de la página y para QA; QA pide 20 o posterior | `tests/support/page.py:21`, `README.md:108` |
| Playwright | 1.64.1, en `~/.konstruct`, nunca en el repo | `scripts/konstruct.py:60` |
| Sistemas | macOS y Linux; el servicio de inicio de sesión, solo macOS | `scripts/konstruct.py:6`, `scripts/board.py:539` |

- No hay manifiesto de paquetes ni lockfile. La única dependencia es el plugin `ponytail` (`.claude-plugin/plugin.json:7`).
- Herramientas externas que el código llama: `git`, `gh`, `graphify`, `uv` o `pipx`.
- No hay CI, linter, formateador ni comprobador de tipos configurados. Copilot revisa cada PR.
- `claude plugin validate .` ocupa el puesto de `lint`: revisa los manifiestos, no el código.
