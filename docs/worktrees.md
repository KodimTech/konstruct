# Worktrees

Cada run trabaja en su propio worktree.

## Cuándo se borran

Tras unir el PR, su worktree se borra solo al empezar el siguiente `/konstruct:run` o `/konstruct:fix`, en cualquier repo. Ejecuta el `teardown` de su repo; la rama y el historial se quedan.

No lo borra si tiene trabajo sin commit, un commit sin subir en un PR adoptado, una comprobación en marcha o si otro repo del mismo ticket sigue en marcha. El chat dice cuál quedó y por qué, o que GitHub no respondió, tu trabajo sigue, y se vuelve a intentar la próxima vez.

También se puede borrar a mano, con `konstruct.py clean --run <run>`. El chat te da la ruta del run.

## Cómo escribir el teardown

Cuando un worktree se borra solo, su `teardown` corre desde la sesión que tengas abierta, que puede ser de otro proyecto. A mano y en la prueba de `init` se ejecuta igual: solo cambia el tiempo que tiene.

- **No recibe las variables exportadas en tu sesión**: lo que necesite, como `DATABASE_URL`, tiene que salir de un archivo o del nombre del worktree.
- **Si falta una, debe fallar** y no usar un valor por defecto: sin `DATABASE_URL`, `bin/rails db:drop` borra la base de desarrollo y termina bien.
- **Llama a los programas del propio repo por su ruta** desde el worktree (`bin/rails`, `node_modules/.bin/prisma`), no por su nombre (`rails`). No ve en el `PATH` las carpetas de los repos con contrato (`.konstruct/config.json`) o con runs de konstruct, ni las de cualquier worktree, lo haya creado quien lo haya creado.

Un `teardown` que llama a un programa por su nombre todavía puede ejecutar el de otro proyecto, y borrar su base de datos, en dos casos que konstruct no reconoce:

- el checkout principal de un repo sin contrato ni runs de konstruct, si su carpeta está en el `PATH`;
- un programa de la máquina que es un enlace a un proyecto (`npm link`).

Se evita llamando a los programas del repo por su ruta, como arriba.

## Si la limpieza es lenta o se cuelga

- Los worktrees de los PR unidos solo se borran al empezar un `run` o un `fix`. Un `teardown` lento retrasa ese inicio, como mucho 5 minutos por worktree, o `limits.command_timeout` de su run si es menos.
- Uno colgado cuesta ese tiempo en cada inicio, hasta que lo arregles o borres el worktree con `konstruct.py clean --run <run>`, que solo cambia el tiempo: le da `limits.command_timeout` entero.

## Si un worktree queda a medias

Si cierras la sesión mientras se borra un worktree, puede quedar a medias, y cada inicio dirá que se queda, por trabajo sin commit («uncommitted work») o porque no tiene `.git`.

- **Con `.git`:** comprueba en él con `git status` que solo faltan archivos y ejecuta, desde el repo, `git worktree remove --force <ruta>`.
- **Sin `.git`,** `--force` también se niega: borra la carpeta y ejecuta `git worktree prune`.

## GitHub Enterprise

Si en tu GitHub Enterprise solo te identificas con `GH_ENTERPRISE_TOKEN` o `GITHUB_ENTERPRISE_TOKEN`, los worktrees de sus PR unidos no se borran solos: esa consulta no usa esas variables, para no enviar la clave de un servidor a otro. Se arregla con `gh auth login --hostname <servidor>`.

## La base de datos de pruebas

Los worktrees de un repo comparten la base de datos de pruebas, salvo que `worktree.setup` cree una por worktree. Si la comparten, no corras dos tickets a la vez.
