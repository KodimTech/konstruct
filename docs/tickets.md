# Ejecutar un ticket

```
/konstruct:run KATHY-142                          ejecuta un ticket (ID, URL o archivo markdown) o retoma el que quedó a medias
/konstruct:run KATHY-143 --base feat/kathy-142    parte de la rama de otro PR abierto, el que lo bloquea
```

- **Un ticket por run**, cada uno en su worktree. Para varios, abre una sesión por ticket. Si sus worktrees comparten la base de datos de pruebas, [de uno en uno](worktrees.md#la-base-de-datos-de-pruebas).
- **Se detiene solo** si el ticket se contradice o le falta una regla de negocio que el repo tampoco resuelve, si falta una herramienta o un acceso, si hay una dependencia sin cumplir o las correcciones no convergen.
- **`run` llega hasta el PR; lo que viene después es de `fix`:** `/konstruct:run` sobre un ticket ya entregado no cambia nada y te da el comando `/konstruct:fix`. Lo que antes era `/konstruct:run <URL del PR>` ahora es `/konstruct:fix <URL del PR>`: mira [Atender un PR](pull-requests.md).

## Qué recibes al terminar

Todo está en el chat:

- la clasificación y cada uno de sus motivos, el enlace del PR y cómo va el CI;
- si hubo [QA](qa.md), la carpeta de los videos;
- los problemas que [van a otro ticket](#qué-entra-en-el-pr-y-qué-va-a-otro-ticket);
- si pide revisión humana, la guía completa: qué decidir, probar o leer en cada paso, por qué, en qué parte del código y qué opción se recomienda.

Para pedir correcciones: `/konstruct:fix <ticket> <qué corregir>`.

## Qué entra en el PR y qué va a otro ticket

El PR se ciñe a lo que pide el ticket. Ante cada problema que el ticket no pide arreglar, los agentes miran si ya pasa en la rama base sin este PR ([la regla completa](../skills/run/references/scope.md)):

- **Si pasa igual**, no se toca, aunque sea una vulnerabilidad: te lo cuentan en el chat y en el PR, con el texto de un ticket nuevo listo para crear, o ya creado si el repo permite `issue_create`.
- **Si lo causa o lo expone el PR**, se arregla con el cambio mínimo que lo cierra, y solo la parte que el PR añade.
- **Un detalle que el ticket no define** se resuelve como ya lo hace el repo y queda anotado en el PR.

Nada de esto detiene el run ni te pregunta.

**Una vulnerabilidad siempre te llega por el chat**, y nunca se escribe donde la pueda leer gente de fuera del equipo: con un PR público y un tracker privado, va al ticket y el PR no la nombra ni la enlaza.

Con el PR ya entregado, decide [otra vara](pull-requests.md#qué-se-corrige-ahora-y-qué-espera).

## Sin PR duplicados

Si pides un ticket que ya tiene un PR abierto que konstruct no entregó aquí, se detiene antes de crear nada y te pregunta si quieres atender ese PR (con `/konstruct:fix <URL del PR>`) o hacer otro. Lo reconoce por la rama, el título o un "Closes" en la descripción.

## PR apilados

Con `--base <rama>`, el run parte del último commit de esa rama en el remoto y abre su PR contra ella, así que el diff y las revisiones cubren solo este ticket.

- La descripción empieza con `Depends on <URL del PR>` y nunca se sube nada a la rama base.
- Si la rama no existe en el remoto, no se crea nada.
- La base de un run no cambia: para otra, `clean` y `--restart --base <rama>`.

### Cuando se une el PR de la base

Une primero ese y después el apilado.

- **Si se une antes de que el run abra el suyo**, lo abre contra la rama donde se unió. Con el apilado ya abierto, konstruct no hace nada.
- **Si borras la rama unida**, GitHub apunta el apilado a la rama donde se unió. Si no la borras, cambia tú la base, o el cambio no llegará a la principal.
- **Si se unió con squash**, el apilado mostrará también los cambios del otro hasta que actualices su rama. Hazlo con un merge, igual que para traer commits nuevos de la base: tras un rebase, konstruct solo puede seguir con ese PR [como adoptado](pull-requests.md#un-pr-que-no-hizo-konstruct).

## Un ticket en varios repos

Un ticket que toca varios repos (API y front) es un run por repo.

- Si un cambio de la API obliga a tocar el front, el chat te lo dice al terminar y te da el comando.
- Al revés, intake compara lo que pide el ticket con lo que la API ya ofrece, y solo te manda allí si falta algo.

La relación entre los repos se declara en [`companions`](configuracion.md#claves).

## Dónde queda todo

El estado y los artefactos viven en `~/.konstruct/runs/`, fuera del repo. Los worktrees, en `../worktrees/<repo>`, junto a tu checkout, salvo que `worktree.root` diga otra carpeta.

Fuera del modo sin confirmaciones, prepara las dos antes del primer ticket, porque Claude Code ignora las que no existen al abrir la sesión, aunque se creen después:

1. Créalas, desde la carpeta de tu repo. Si cambiaste `worktree.root`, crea esa otra carpeta en lugar de la segunda.

   ```
   mkdir -p ~/.konstruct/runs "../worktrees/$(basename "$PWD")"
   ```

2. Agrégalas a `permissions.additionalDirectories`, en los ajustes de Claude Code.
3. Abre una sesión nueva.

En el modo normal, cada edición en esas carpetas sigue pidiendo permiso; con `acceptEdits`, no. Ejecutar comandos puede pedirlo en los dos.
