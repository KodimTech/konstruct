# Configuración y permisos

`/konstruct:init` pregunta y guarda las respuestas en `.konstruct/config.json`. Para cambiar algo, ejecútalo otra vez. Cada run usa una copia de la configuración: no puede relajar sus propias reglas.

## Claves

| Clave | Decide |
| --- | --- |
| `allow` | Permisos externos, cada uno con sí o no ([cuáles](#permisos)) |
| `language` | Idioma de chat, artefactos, PR, respuestas a comentarios (`replies`), commits, comentarios de código y tracker |
| `rules` | Dependencias nuevas y migraciones: `ask`, `allowed` o `never`. `copilot_fixes`: `ask` o `allowed`, si las correcciones de comentarios solo de Copilot [se suben sin preguntarte](pull-requests.md#los-comentarios-de-copilot-sin-preguntarte) |
| `commands.gate` | Comandos que deben pasar antes de revisar |
| `human_review` | Rutas sensibles y tamaño máximo que obligan a revisión humana |
| `limits` | Rondas de corrección (en la última, solo lo grave pide otra; el resto viaja al PR), tiempo máximo por comando y, con `parallel`, cuántos tests corren a la vez: solo si cada ejecución usa su propia base de datos y sus puertos |
| `worktree` | Carpeta, preparación (`setup`), limpieza (`teardown`, por ejemplo borrar su base de datos; [cómo escribirla](worktrees.md#cómo-escribir-el-teardown)) y archivos ignorados que se copian |
| `qa` | Si los tickets se revisan [en el navegador](qa.md), y qué servicios levantan la app: uno, API y front, o el front con la API de otro repo |
| `companions` | Los otros repos del producto: qué cambio de aquí obliga a un PR allí (`when`), o qué archivo dice lo que ofrecen (`provides`) |
| `repo.local_only` | Carpetas que no van al repo, `.konstruct` o `.kickoff`: git las ignora solo en tu máquina |

## Permisos

Son las respuestas de `allow`. `init` los pregunta todos y un run no empieza si falta alguna respuesta:

| Permiso | Autoriza |
| --- | --- |
| `push` | Subir la rama. Sin él, la entrega es un commit local |
| `pr` | Crear y actualizar el PR |
| `pr_ready` | Crearlo listo para revisar; sin él, queda en borrador |
| `thread_replies` | Responder los comentarios del PR, con el mismo permiso que das para el push |
| `thread_resolve` | Marcar como resueltos en GitHub los hilos que apruebes, después de la entrega |
| `tracker_status` | Mover el ticket a en curso y a revisión |
| `tracker_comment` | Comentar en el ticket el enlace del PR |
| `issue_create` | Crear tickets para problemas encontrados fuera del cambio |

Ninguno permite hacer merge: los agentes nunca lo hacen.

## La prueba del worktree

`init` también prueba, con tu permiso, que un worktree nuevo funciona: lo crea, corre la preparación y un test, levanta los servicios, comprueba que respondan y lo deshace todo. Lo que aprendió queda en `.konstruct/running.md`.

## Si vienes de Shipit

Si el repo ya tiene `.shipit/`, `init` importa sus respuestas sin modificarlo.

## Lo que se guarda en tu máquina

- **El cliente y el proyecto** de cada repo los pregunta `init` y se guardan en `~/.konstruct/projects.json`, nunca en el repo.
- **Avisar a un bot de Orca** al borrar cada worktree, para que suelte su worker: pídeselo a `/konstruct:init`, por ejemplo `/konstruct:init avisa al bot Software Engineer`, y también para cambiarlo o apagarlo. Vale para toda la máquina y se guarda en `~/.konstruct/notify.json`. Si Orca está cerrado, el aviso sale en el siguiente `run` o `fix`.
