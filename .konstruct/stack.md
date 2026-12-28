# Stack

Líneas de `main` en `4243e8c`.

| Qué | Versión | Evidencia |
| --- | --- | --- |
| Plugin de Claude Code | `version` de `.claude-plugin/plugin.json:3` | `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` |
| Python | 3.10 o posterior, solo biblioteca estándar | `scripts/konstruct.py:6`, `README.md:25` |
| Node | Solo para la QA en navegador de los repos que la piden, 20 o posterior, y para un test de `tests/test_qa.py`, que se salta sin él | `scripts/qa.js`, `README.md` |
| Playwright | 1.64.1, en `~/.konstruct`, nunca en el repo | `scripts/konstruct.py:60` |
| Sistemas | macOS y Linux | `scripts/konstruct.py:6` |

- No hay manifiesto de paquetes ni lockfile. La única dependencia es el plugin `ponytail` (`.claude-plugin/plugin.json:7`).
- Herramientas externas que el código llama: `git`, `gh`, `graphify`, `uv` o `pipx`, y `orca` si se eligió un bot.
- No hay CI, linter, formateador ni comprobador de tipos configurados. Copilot revisa cada PR.
- `claude plugin validate .` ocupa el puesto de `lint`: revisa los manifiestos, no el código.
