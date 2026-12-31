# Atender un PR

```
/konstruct:fix KATHY-142                   atiende los comentarios, el CI en rojo y los conflictos de su PR (ticket o URL del PR, también si no lo hizo konstruct)
/konstruct:fix KATHY-142 comentarios.md    atiende además los comentarios que traes en un archivo
/konstruct:fix KATHY-142 <qué corregir>    aplica lo que pide tu propia revisión
```

## Los comentarios

Un juez que no escribió el código examina cada comentario, sin saber quién lo hizo, y dice con evidencia si procede, si procede con otro arreglo, si procede pero puede esperar o si no procede. Lo que procede se corrige y pasa otra vez por toda la línea.

**Te pregunta una sola vez, antes del push**, con los veredictos, el cambio, las respuestas y el retro. Hay cuatro excepciones:

- los comentarios [solo de Copilot](#los-comentarios-de-copilot-sin-preguntarte), si lo activas, no esperan tu sí;
- lo que pides con tus palabras, con `/konstruct:fix KATHY-142 <qué corregir>`, se corrige, se revisa y se sube sin otra pregunta, salvo que haya comentarios o conflictos esperando tu sí;
- un [cambio de diseño](#si-una-causa-vuelve) se pregunta también antes de programarlo;
- en un [conflicto](#los-conflictos-con-la-rama-base), si los dos lados se contradicen en algo del producto, se pregunta al resolverlo.

Lo que cambia el alcance del ticket no se programa sin tu decisión.

**También en un archivo:** `/konstruct:fix KATHY-142 comentarios.md`, con formato libre. Pasan por el mismo juez que los del PR; como no tienen hilo en GitHub, sus respuestas quedan en `pr.md`.

## Qué se corrige ahora y qué espera

No todo lo cierto cambia el PR: cada corrección cuesta otra vuelta de la línea y otra revisión de Copilot sobre código nuevo.

- **Se corrige ahora**, en un PR ya entregado, lo que causa daño, falla en el uso normal, estropea algo que funcionaba, deja el CI en rojo o rompe una regla escrita de cómo es el código. Un check del CI nunca espera.
- **El resto** se responde, no se toca y queda anotado: en un ticket si el repo permite `issue_create`, o en `pr.md`. Para corregir uno de esos comentarios, pídelo cuando te muestre el resultado, o después con el mismo comando.

El juez y los revisores usan [esa misma vara](../skills/run/references/worth-fixing.md), y en esas rondas revisan solo lo que cambió la ronda.

## Las respuestas y los hilos

- **Los hilos quedan resueltos:** con el mismo sí que das para el push, konstruct responde y resuelve en GitHub los hilos corregidos, los que ya estaban bien y los de bots. Depende de los [permisos](configuracion.md#permisos) `thread_replies` y `thread_resolve`.
- **El de una persona cuyo comentario no procede** queda abierto para que pueda contestar, salvo que pidas cerrarlo. Si alguien escribió después de juzgarlo, no se cierra.
- **El idioma de las respuestas** es `language.replies`, o el del PR si no lo defines. Para una sola vez, dilo en el comando: `/konstruct:fix KATHY-142 responde en inglés`.

## Los comentarios de Copilot, sin preguntarte

Solo si lo activas en el repo con `rules.copilot_fixes: "allowed"` (por defecto, `ask`). No lo actives donde gente de fuera del equipo pueda abrir PR.

- Cuando todos los comentarios pendientes son solo de Copilot, se juzgan, se corrigen, pasan por toda la línea y se suben sin esperar tu sí. Los que cambian el alcance se quedan esperándote.
- Basta una palabra de una persona en un hilo para que esa tanda te pregunte como siempre.
- El PR queda para revisión humana, con esas correcciones entre lo que debes mirar antes de unirlo.

## El CI en rojo

`/konstruct:fix` lee los checks que fallaron en el último commit del PR y los juzga junto a los comentarios.

- **De dónde sale el log:** el enlace de cada check dice qué CI lo corrió, así que no hay nada que configurar por repo. Se lee con el MCP de Semaphore o de CircleCI, que debe estar conectado en tu sesión, o con `gh` si es GitHub Actions.
- **Si lo rompió el PR**, se corrige. Si ya fallaba en la rama base, es intermitente o falló la infraestructura, te lo dice con evidencia y no toca el código.
- **Nunca vuelve a correr nada en el CI** ni cambia su configuración sin preguntarte.
- Si el CI falla después del push, repite el comando.

## Los conflictos con la rama base

Si GitHub dice que el PR los tiene, `/konstruct:fix` une la base a la rama con un merge, nunca con un rebase ni un push forzado. Van en la misma ronda que los comentarios y el CI, o solos si no hay nada más.

- **Quién los resuelve:** el Builder lee qué quería cada lado y deja el código que cumple los dos; si se contradicen en algo del producto, te pregunta. El Spec Writer protege con tests lo que hace cada lado, y los revisores ven solo cómo se resolvió, no todo lo que trae la base.
- **Siempre te pregunta antes del push**, también con `rules.copilot_fixes: "allowed"`. El merge lleva su propio sí, igual que cualquier cambio que pidas tú con tus palabras durante la ronda: aceptar los arreglos de los comentarios no los sube.
- **Nada sale a medias:** `konstruct.py` no cierra ninguna etapa con un conflicto a medias. Tampoco la entrega mientras el merge siga sin commit.
- **Si la sesión se corta** después de unir la base, al retomar se repite `worktree.setup`.
- Un PR que solo está atrasado, sin conflictos, no se toca.

## Un PR que no hizo konstruct

También vale para uno que entregó en otra máquina: `/konstruct:fix <URL del PR>`. Lo adopta sobre su propia rama y atiende solo sus comentarios, su CI y sus conflictos: escribe tests para lo que corrige, no revisa el resto ni toca su descripción, y nunca abre otro.

Necesita `push` y que la rama no venga de un fork.

## El retro: la causa antes del arreglo

El retro agrupa por causa los comentarios que proceden, dice qué etapa debió ver cada una y por qué no la vio, y busca en el resto del PR dónde más ocurre lo mismo: todo eso se corrige en la misma ronda, no en la siguiente. Sin él, `konstruct.py` no deja empezar la corrección.

Propone como máximo tres reglas o checks por ronda. Un check se escribe como test en esa misma ronda, y si necesita una herramienta que el repo no tiene, queda como ticket.

### Si una causa vuelve

Si una causa vuelve en el mismo PR, otra regla de texto no vale: ya la leyeron todos y no bastó. `konstruct.py` solo acepta un test que falle ante cualquier caso de esa causa o un cambio de diseño que la haga imposible.

El cambio de diseño te lo pregunta antes de tocar el código, también en una tanda solo de Copilot: hacerlo ahora, o corregir solo esos casos y dejarlo como ticket.

### Dónde quedan las reglas

Las reglas del retro se escriben siempre, sin elegir entre ellas, cuando la corrección sale: en `conventions.md` o `testing.md` de `.konstruct/`, que los agentes leen en cada run. Te las enseña antes, junto con el cambio, salvo en una tanda solo de Copilot.

- **Si git sigue esa carpeta y el repo permite `push`**, van en el mismo commit y push que la corrección, sin otra pregunta: los demás runs las leen cuando el PR se une y actualizas tu checkout principal.
- **Si no**, se escriben en tu checkout principal, fuera del PR, y si git sigue la carpeta el commit es tuyo.
- Una regla del retro no obliga por sí sola a revisión humana; cualquier otra línea de `.konstruct/`, sí.
