# konstruct

Lleva un ticket hasta un pull request revisado y clasificado, con una línea fija de subagentes. Solo código: sin PRD, MVP ni diseño. Nace de [Shipit](https://github.com/lbarroeta/shipit) y usa [Ponytail](https://github.com/DietrichGebert/ponytail) para construir y revisar.

```
Intake → Spec Writer → Builder ─┬→ Security Review ─┬→ Approver → PR
              ↑                 ├→ Code Review ─────┤
              │                 └→ QA (opcional) ───┤
              └──────── si algo falla ──────────────┘
```

| Etapa | Qué hace | Qué se comprueba por script |
| --- | --- | --- |
| Intake | Lee el ticket y el código, y escribe el brief en el formato de `/shipit:task-create` | Hay criterios de aceptación y rama |
| Spec Writer | Escribe el spec y sus tests antes que el código. Si una revisión o QA encuentra algo, escribe el test que lo demuestra y le dice al Builder qué hacer en esa ronda | Cada criterio tiene test, y cada test falla con el mensaje previsto. En una corrección no se repiten aquí los que ya pasaban y nadie tocó: corren todos después, sobre el código final |
| Builder | Escribe el cambio mínimo que pasa los tests | Ni los tests ni `spec.json` cambiaron; pasan ellos y los comandos del repo. Un test que ya pasó sobre ese mismo código no se repite; los comandos del repo, siempre. Un comando cuyo runner dice que no corrió ningún test no cuenta |
| Security Review | Audita el cambio y lo que conecta con él. Va a la vez que Code Review y QA, y sus hallazgos se corrigen juntos. Mientras quede una ronda de corrección, todo lo que causa el cambio se arregla antes del PR; en la última, solo lo grave. Lo que ya pasaba sin él va a otro ticket | El código revisado es el construido |
| Code Review | `ponytail-review`, las convenciones del repo, los casos límite y los tests que faltan. Un permiso, dinero o datos que se puedan perder sin un test que lo note es motivo de cambios. Mientras quede una ronda, también lo es cualquier fallo del cambio con un caso concreto; lo que otro agente dejó sin cubrir se examina, no se da por bueno | Igual |
| QA | Solo si el repo lo pide: usa la app con Playwright, sin abrir nada en pantalla, y graba un video por criterio | Cada criterio que se ve en pantalla se comprobó o dice por qué no; lo que falla vuelve al Spec Writer |
| Approver | Commit, PR, y la etiqueta "Seguro para merge" o "Revisión humana", que solo te llega por el chat | El commit es exactamente lo revisado; hay riesgos que obligan a revisión humana |

Todos los subagentes usan el alias `opus`, así que siguen a la última versión de Opus, con esfuerzo `high`. Los agentes **nunca hacen merge**.

## Instalar

Requiere Claude Code, git, Python 3.10+ y macOS o Linux. `gh` para crear PR. [graphify](https://github.com/Graphify-Labs/graphify) es obligatorio: `init` lo instala con tu permiso y konstruct lo mantiene en su última versión, antes de cada run. Cada run tiene su propio grafo, con el código exacto de su worktree, y los agentes lo usan para encontrar dónde modificar ([cómo](skills/run/references/code-map.md)).

```
claude plugin marketplace add DietrichGebert/ponytail
claude plugin marketplace add <ruta o repo de konstruct>
claude plugin install konstruct@konstruct
```

Ponytail se instala como dependencia. Para probar sin instalar: `claude --plugin-dir <ruta>`.

## Usar

```
/konstruct:init            detecta el repo, te entrevista y escribe .konstruct/
/konstruct:run KATHY-142   ejecuta un ticket (ID, URL o archivo markdown) o retoma el que quedó a medias
/konstruct:run KATHY-143 --base feat/kathy-142   parte de la rama de otro PR abierto, el que lo bloquea
/konstruct:fix KATHY-142   atiende los comentarios, el CI en rojo y los conflictos de su PR (ticket o URL del PR, también si no lo hizo konstruct)
/konstruct:fix KATHY-142 comentarios.md   atiende además los comentarios que traes en un archivo
/konstruct:fix KATHY-142 <qué corregir>   aplica lo que pide tu propia revisión
```

- **Un ticket por run**, cada uno en su worktree. Para varios, abre una sesión por ticket.
- **`run` llega hasta el PR; lo que viene después es de `fix`:** `/konstruct:run` sobre un ticket ya entregado no cambia nada y te da el comando `/konstruct:fix`. Lo que antes era `/konstruct:run <URL del PR>` ahora es `/konstruct:fix <URL del PR>`.
- **Para atender los comentarios de un PR ya entregado**, usa `/konstruct:fix` con el mismo ticket. Un juez que no escribió el código examina cada comentario, sin saber quién lo hizo, y dice con evidencia si procede, si procede con otro arreglo, si procede pero puede esperar o si no procede. Lo que procede se corrige y pasa otra vez por toda la línea. **Te pregunta una sola vez, antes del push**, con los veredictos, el cambio, las respuestas y el retro. Lo que cambia el alcance del ticket no se programa sin tu decisión.
- **El PR se ciñe a lo que pide el ticket.** Ante cada problema que el ticket no pide arreglar, los agentes miran si ya pasa en la rama base sin este PR. Si pasa igual, no se toca, aunque sea una vulnerabilidad: te lo cuentan en el chat y en el PR, con el texto de un ticket nuevo listo para crear, o ya creado si el repo permite `issue_create`. Si lo causa o lo expone el PR, se arregla con el cambio mínimo que lo cierra, y solo la parte que el PR añade. Un detalle que el ticket no define se resuelve como ya lo hace el repo y queda anotado en el PR. Nada de esto detiene el run ni te pregunta. Una vulnerabilidad siempre te llega por el chat, y nunca se escribe donde la pueda leer gente de fuera del equipo: con un PR público y un tracker privado, va al ticket y el PR no la nombra ni la enlaza (`skills/run/references/scope.md`).
- **No todo lo cierto cambia el PR.** Cada corrección cuesta otra vuelta de la línea y otra revisión de Copilot sobre código nuevo. En un PR ya entregado se corrige ahora lo que causa daño, falla en el uso normal, estropea algo que funcionaba, deja el CI en rojo o rompe una regla escrita de cómo es el código. El resto se responde, no se toca y queda anotado: en un ticket si el repo permite `issue_create`, o en `pr.md`. El juez y los revisores usan esa misma vara (`skills/run/references/worth-fixing.md`), y en esas rondas revisan solo lo que cambió la ronda. Un check del CI nunca espera. Para corregir uno de esos comentarios, pídelo cuando te muestre el resultado, o después con el mismo comando.
- **Los comentarios de Copilot, sin preguntarte**, solo si lo activas en el repo con `rules.copilot_fixes: "allowed"` (por defecto, `ask`). Cuando todos los comentarios pendientes son solo de Copilot, se juzgan, se corrigen, pasan por toda la línea y se suben sin esperar tu sí; los que cambian el alcance se quedan esperándote. Basta una palabra de una persona en un hilo para que esa tanda te pregunte como siempre. El PR queda para revisión humana, con esas correcciones entre lo que debes mirar antes de unirlo. No lo actives donde gente de fuera del equipo pueda abrir PR.
- **Los hilos quedan resueltos:** con ese mismo permiso, konstruct responde y resuelve en GitHub los hilos corregidos, los que ya estaban bien y los de bots. El de una persona cuyo comentario no procede queda abierto para que pueda contestar, salvo que pidas cerrarlo. Si alguien escribió después de juzgarlo, no se cierra.
- **El idioma de las respuestas** es `language.replies`, o el del PR si no lo defines. Para una sola vez, dilo en el comando: `/konstruct:fix KATHY-142 responde en inglés`.
- **En un PR que no hizo konstruct**, o que entregó en otra máquina: `/konstruct:fix <URL del PR>`. Lo adopta sobre su propia rama y atiende solo sus comentarios, su CI y sus conflictos: escribe tests para lo que corrige, no revisa el resto ni toca su descripción, y nunca abre otro. Necesita `push` y que la rama no venga de un fork.
- **Sin PR duplicados:** si pides un ticket que ya tiene un PR abierto que konstruct no entregó aquí, se detiene antes de crear nada y te pregunta si quieres atender ese PR (con `/konstruct:fix <URL del PR>`) o hacer otro. Lo reconoce por la rama, el título o un "Closes" en la descripción.
- **PR apilados:** con `--base <rama>`, el run parte del último commit de esa rama en el remoto y abre su PR contra ella, así que el diff y las revisiones cubren solo este ticket. La descripción empieza con `Depends on <URL del PR>` y nunca se sube nada a la rama base. Si la rama no existe en el remoto, no se crea nada. La base de un run no cambia: para otra, `clean` y `--restart --base <rama>`.
- **Cuando se une el PR de la base:** une primero ese y después el apilado. Si se une antes de que el run abra el suyo, lo abre contra la rama donde se unió; con el apilado ya abierto, konstruct no hace nada. Si borras la rama unida, GitHub apunta el apilado a la rama donde se unió; si no la borras, cambia tú la base, o el cambio no llegará a la principal. Si se unió con squash, el apilado mostrará también los cambios del otro hasta que actualices su rama. Hazlo con un merge, igual que para traer commits nuevos de la base: tras un rebase, konstruct solo puede seguir con ese PR como adoptado.
- **El CI en rojo también:** `/konstruct:fix` lee los checks que fallaron en el último commit del PR y los juzga junto a los comentarios. El enlace de cada check dice qué CI lo corrió, así que no hay nada que configurar por repo: el log se lee con el MCP de Semaphore o de CircleCI, que debe estar conectado en tu sesión, o con `gh` si es GitHub Actions. Si lo rompió el PR, se corrige; si ya fallaba en la rama base, es intermitente o falló la infraestructura, te lo dice con evidencia y no toca el código. Nunca vuelve a correr nada en el CI ni cambia su configuración sin preguntarte. Si el CI falla después del push, repite el comando.
- **Y los conflictos con la rama base:** si GitHub dice que el PR los tiene, `/konstruct:fix` une la base a la rama con un merge, nunca con un rebase ni un push forzado. El Builder lee qué quería cada lado y deja el código que cumple los dos; si se contradicen en algo del producto, te pregunta. El Spec Writer protege con tests lo que hace cada lado, y los revisores ven solo cómo se resolvió, no todo lo que trae la base. `konstruct.py` no cierra ninguna etapa con un conflicto a medias. Tampoco la entrega mientras el merge siga sin commit. Si la sesión se corta después de unir la base, al retomar se repite `worktree.setup`. Van en la misma ronda que los comentarios y el CI, o solos si no hay nada más, y siempre te pregunta antes del push, también con `rules.copilot_fixes: "allowed"`. El merge lleva su propio sí, igual que cualquier cambio que pidas tú con tus palabras durante la ronda: aceptar los arreglos de los comentarios no los sube. Un PR que solo está atrasado, sin conflictos, no se toca.
- **También en un archivo:** `/konstruct:fix KATHY-142 comentarios.md`, con formato libre. Pasan por el mismo juez que los del PR; como no tienen hilo en GitHub, sus respuestas quedan en `pr.md`.
- **El retro va antes del arreglo.** Agrupa por causa los comentarios que proceden, dice qué etapa debió ver cada una y por qué no la vio, y busca en el resto del PR dónde más ocurre lo mismo: todo eso se corrige en la misma ronda, no en la siguiente. Sin él, `konstruct.py` no deja empezar la corrección. Propone como máximo tres reglas o checks por ronda; un check se escribe como test en esa misma ronda, y si necesita una herramienta que el repo no tiene, queda como ticket.
- **Si una causa vuelve en el mismo PR, otra regla de texto no vale:** ya la leyeron todos y no bastó. `konstruct.py` solo acepta un test que falle ante cualquier caso de esa causa o un cambio de diseño que la haga imposible. El cambio de diseño te lo pregunta antes de tocar el código, también en una tanda solo de Copilot: hacerlo ahora, o corregir solo esos casos y dejarlo como ticket.
- **Las reglas del retro** se escriben siempre, sin elegir entre ellas, cuando la corrección sale: en `conventions.md` o `testing.md` de `.konstruct/`, que los agentes leen en cada run. Te las enseña antes, junto con el cambio, salvo en una tanda solo de Copilot. Si git sigue esa carpeta y el repo permite `push`, van en el mismo commit y push que la corrección, sin otra pregunta: los demás runs las leen cuando el PR se une y actualizas tu checkout principal. Si no, se escriben en tu checkout principal, fuera del PR, y si git sigue la carpeta el commit es tuyo. Una regla del retro no obliga por sí sola a revisión humana; cualquier otra línea de `.konstruct/`, sí.
- **La evidencia de QA** es un video por criterio, en la carpeta `qa` del run. El chat te da la ruta al terminar.
- **Un ticket en varios repos** (API y front) es un run por repo. Si un cambio de la API obliga a tocar el front, el chat te lo dice al terminar y te da el comando. Al revés, intake compara lo que pide el ticket con lo que la API ya ofrece, y solo te manda allí si falta algo.
- **Se detiene solo** si el ticket se contradice o le falta una regla de negocio que el repo tampoco resuelve, si hay una dependencia sin cumplir o las correcciones no convergen.
- **Al terminar, todo está en el chat:** la clasificación y cada uno de sus motivos, el enlace del PR, cómo va el CI y, si hubo QA, la carpeta de los videos. Si pide revisión humana, también la guía completa: qué decidir, probar o leer en cada paso, por qué, en qué parte del código y qué opción se recomienda. Para pedir correcciones: `/konstruct:fix <ticket> <qué corregir>`.
- **Tras unir el PR, su worktree se borra solo** al empezar el siguiente `/konstruct:run` o `/konstruct:fix`, en cualquier repo. Ejecuta el `teardown` de su repo, sin las variables exportadas en tu sesión, que puede ser de otro proyecto: lo que necesite, como `DATABASE_URL`, tiene que salir de un archivo o del nombre del worktree. Si falta, el `teardown` debe fallar y no usar un valor por defecto: sin `DATABASE_URL`, `bin/rails db:drop` borra la base de desarrollo y termina bien. Tampoco ve en el `PATH` las carpetas de los repos con contrato (`.konstruct/config.json`) o con runs de konstruct, ni las de cualquier worktree, lo haya creado quien lo haya creado: los programas del propio repo se llaman por su ruta desde el worktree (`bin/rails`), no por su nombre (`rails`). Lo mismo vale a mano, con `konstruct.py clean --run <run>`, y en la prueba de `init`: solo cambia el tiempo que tiene. La rama y el historial se quedan. No lo borra si tiene trabajo sin commit, si ninguna rama ni tag guarda su último commit, si tiene una comprobación en marcha, si no puede leer qué `teardown` vale o si otro repo del mismo ticket sigue en marcha. A mano, de los otros repos del ticket solo lo impide una comprobación o una prueba de navegador en marcha, y ninguna empieza hasta que termina. El chat dice cuál quedó y por qué, o que GitHub no respondió, tu trabajo sigue, y se vuelve a intentar la próxima vez.
- **Avisar a un bot de Orca** al borrar cada worktree, para que suelte su worker: pídeselo a `/konstruct:init`, por ejemplo `/konstruct:init avisa al bot Software Engineer`, y también para cambiarlo o apagarlo. Vale para toda la máquina y se guarda en `~/.konstruct/notify.json`. Si Orca está cerrado, el aviso sale en el siguiente `run` o `fix`.
- **El cliente y el proyecto** de cada repo los pregunta `init` y se guardan en `~/.konstruct/projects.json`, nunca en el repo.
- El estado y los artefactos viven en `~/.konstruct/runs/`, fuera del repo. Fuera del modo sin confirmaciones, agrega esa carpeta y la de worktrees a `permissions.additionalDirectories`.

## Quitar el board de las versiones anteriores

Hasta la 0.31, konstruct traía una web local, el board. Si la tuviste abierta o siempre encendida, sigue funcionando, y borrando worktrees, aunque el plugin ya no la traiga. Estos comandos la quitan, también en Linux, tanto antes como después de actualizar. Pégalos en una terminal:

```
launchctl bootout "gui/$(id -u)/tech.kodim.konstruct.board"
rm -f ~/Library/LaunchAgents/tech.kodim.konstruct.board.plist
rm -rf ~/.konstruct/board
pkill -f 'konstruct.*board.py serve'
```

- Si una línea dice que no encuentra algo, ya estaba quitado: sigue con las demás.
- Después, `http://localhost:4517` no debe responder, y el servicio no vuelve al iniciar sesión.
- Tus runs y sus ajustes siguen en `~/.konstruct/`.
- Una sesión de Claude Code con la versión anterior lo enciende otra vez al usar `/konstruct:run` o `/konstruct:fix`: actualiza, abre sesiones nuevas y, si hace falta, repite los comandos.
- Si usas `KONSTRUCT_HOME`, la copia que hay que borrar es la carpeta `board` que está dentro.

## Configuración

`init` pregunta y guarda en `.konstruct/config.json`:

| Clave | Decide |
| --- | --- |
| `allow` | Permisos externos, cada uno con sí o no (ver abajo) |
| `language` | Idioma de chat, artefactos, PR, respuestas a comentarios, commits, comentarios de código y tracker |
| `rules` | Dependencias nuevas y migraciones: `ask`, `allowed` o `never`. `copilot_fixes`: `ask` o `allowed`, si las correcciones de comentarios solo de Copilot se suben sin preguntarte |
| `commands.gate` | Comandos que deben pasar antes de revisar |
| `human_review` | Rutas sensibles y tamaño máximo que obligan a revisión humana |
| `limits` | Rondas de corrección (en la última, solo lo grave pide otra; el resto viaja al PR), tiempo máximo por comando y, con `parallel`, cuántos tests corren a la vez: solo si cada ejecución usa su propia base de datos y sus puertos |
| `worktree` | Carpeta, preparación (`setup`), limpieza (`teardown`, por ejemplo borrar su base de datos) y archivos ignorados que se copian |
| `qa` | Si los tickets se revisan en el navegador, y qué servicios levantan la app: uno, API y front, o el front con la API de otro repo |
| `companions` | Los otros repos del producto: qué cambio de aquí obliga a un PR allí (`when`), o qué archivo dice lo que ofrecen (`provides`) |
| `repo.local_only` | Carpetas que no van al repo, `.konstruct` o `.kickoff`: git las ignora solo en tu máquina |

Permisos de `allow`. `init` los pregunta todos y un run no empieza si falta alguna respuesta:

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

`init` también prueba, con tu permiso, que un worktree nuevo funciona: lo crea, corre la preparación y un test, levanta los servicios, comprueba que respondan y lo deshace todo. Lo que aprendió queda en `.konstruct/running.md`.

Si el repo ya tiene `.shipit/`, `init` importa sus respuestas sin modificarlo. Cada run usa una copia de la configuración: no puede relajar sus propias reglas.

## Límites conocidos

- QA necesita Node 20 o posterior y la CLI de Playwright con su Chromium, que `init` instala con tu permiso en `~/.konstruct`. Los criterios se prueban a la vez, y tras corregir una prueba solo se repite esa. Prueba con los datos que tenga tu base local: lo que no se pueda crear desde la app queda para una persona.
- Una app con puertos fijos en el código solo puede pasar por QA de una en una; las demás esperan su turno.
- De cada run se guardan los videos de su última vuelta. Pueden mostrar datos de tu base local; no salen de tu máquina.
- Los worktrees de los PR unidos solo se borran al empezar un `run` o un `fix`. Un `teardown` lento retrasa ese inicio, como mucho 5 minutos por worktree, o `limits.command_timeout` de su run si es menos. Uno colgado cuesta ese tiempo en cada inicio, hasta que lo arregles o borres el worktree con `konstruct.py clean --run <run>`, que le da `limits.command_timeout` entero. El chat te da la ruta del run.
- El `teardown` que vale es el del último commit de la rama por defecto, tal como está descargada (`origin/main`), o de la rama local si el repo no tiene remoto. No cuentan los cambios sin commit ni la rama que esté en el checkout principal. Un arreglo ya unido vale cuando lo descargas: `git fetch` en ese repo. Si la rama por defecto cambia de nombre, ejecuta `git fetch --prune` en ese repo antes de empezar otro run: sin eso, los runs anteriores siguen usando el `teardown` de la vieja. Después, sus worktrees se quedan, y se borran a mano con `git worktree remove <ruta>` tras limpiar lo que crearon fuera, como su base de datos. El archivo de tu máquina solo vale si la rama por defecto no trae el contrato y el repo tiene `.konstruct` en `repo.local_only`, salvo que la rama del checkout principal traiga otro en git. Cuidado con `git reset` sobre una rama que trae ese archivo: se queda en tu máquina como si fuera el tuyo y `git status` no lo muestra. Compruébalo, o vuelve a poner el tuyo, antes de empezar otro `run` o `fix`, que es cuando se ejecuta. Si no se puede leer, no se ejecuta ninguno, el worktree se queda y el chat dice por qué: descarga la rama por defecto, corrige el contrato en ella, súbelo si no está o decláralo local.
- Un `teardown` que llama a un programa por su nombre todavía puede ejecutar el de otro proyecto, y borrar su base de datos, en dos casos que konstruct no reconoce: el checkout principal de un repo sin contrato ni runs de konstruct, si su carpeta está en el `PATH`, y un programa de la máquina que es un enlace a un proyecto (`npm link`). Se evita llamando a los programas del repo por su ruta desde el worktree (`bin/rails`, `node_modules/.bin/prisma`).
- Si cierras la sesión mientras se borra un worktree, puede quedar a medias, y cada inicio dirá que se queda, por trabajo sin commit («uncommitted work») o porque no tiene `.git`. Comprueba en él con `git status` que solo faltan archivos y ejecuta, desde el repo, `git worktree remove --force <ruta>`. Si ya no tiene `.git`, `--force` también se niega: borra la carpeta y ejecuta `git worktree prune`.
- Si en tu GitHub Enterprise solo te identificas con `GH_ENTERPRISE_TOKEN` o `GITHUB_ENTERPRISE_TOKEN`, los worktrees de sus PR unidos no se borran solos: esa consulta no usa esas variables, para no enviar la clave de un servidor a otro. Se arregla con `gh auth login --hostname <servidor>`.
- Los worktrees de un repo comparten la base de datos de pruebas, salvo que `worktree.setup` cree una por worktree. Si la comparten, no corras dos tickets a la vez.
- Nadie rompe el código para comprobar que los tests lo notan: el Code Review lo juzga leyéndolos, así que un test flojo puede pasar.
- Cada ticket pasa por todas las etapas con Opus, también los triviales. Uno de prueba, con 9 líneas de código y una corrección, tardó 8 minutos y costó 4,31 USD.
- "Seguro para merge" es una recomendación basada en reglas y en el criterio del Approver, no una garantía.

## Desarrollo

`tests/run.sh` corre los tests en paralelo y `claude plugin validate .` revisa el plugin.
