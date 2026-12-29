# Quitar el board de las versiones anteriores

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
