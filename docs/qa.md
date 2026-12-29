# QA en navegador

Solo si el repo lo pide, en la clave [`qa`](configuracion.md#claves). Un agente usa la app con Playwright, sin abrir nada en pantalla, y graba un video por criterio. Lo que falla vuelve al Spec Writer.

## Qué necesita

- Node 20 o posterior y la CLI de Playwright con su Chromium, que `init` instala con tu permiso en `~/.konstruct`.
- Datos en tu base local: prueba con los que tenga, y lo que no se pueda crear desde la app queda para una persona.

## Los videos

La evidencia es un video por criterio, en la carpeta `qa` del run. El chat te da la ruta al terminar.

De cada run se guardan los videos de su última vuelta. Pueden mostrar datos de tu base local; no salen de tu máquina.

## Qué corre a la vez

- Los criterios se prueban a la vez, y tras corregir una prueba solo se repite esa.
- Una app con puertos fijos en el código solo puede pasar por QA de una en una; las demás esperan su turno.
