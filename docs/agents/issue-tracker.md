# Tracker: Linear

Las specs y los tickets viven en Linear, en el equipo Twochi y en un solo proyecto, la v1. Las skills solo traen de serie GitHub, GitLab y ficheros locales, así que este documento describe el flujo con Linear. Las issues de GitHub están desactivadas.

## Spec y tickets

- La spec es un issue padre.
- Los tickets son sus sub-issues, con la etiqueta `ready-for-agent`.
- Los bloqueos son relaciones nativas de Linear («blocked by»), no texto en la descripción.
- `ready-for-human` marca una tarea que solo puede hacer una persona. Bloquea los tickets que dependen de ella y ningún agente la toma.
- Cada issue declara su tamaño (trivial, normal o complejo; «delicado» cuenta como complejo) con su motivo.
- Cada ticket lleva dos tipos de etiqueta: la de cada capa que toca (`IA`, `Front`, `BFF`, `Juego`, `Datos` o `Infra`) y la de su tamaño (`trivial`, `normal` o `complejo`). Son la base del avance por capas del [ADR 0023](../adr/0023-the-v1-scope-and-deadline-progress-by-layer-and-three-more-sensitive-kinds.md), y sus nombres y pesos están en `[progress]` de `.claude/team.toml`.
- Al final de cada sesión de trabajo, el orquestador publica la actualización del proyecto en Linear, con el avance por capas: el peso de los tickets hoja cerrados entre el de todos los de la capa, sin contar specs, el Buzón ni los cancelados. Un ticket que queda fuera del alcance de la v1 se cancela o sale del proyecto, para que no cuente.

## Frontera

- La frontera son los sub-issues abiertos, sin bloqueos abiertos y sin empezar.
- Un agente reclama un ticket pasándolo a «In Progress». Asignarlo no distingue nada: en Linear el agente actúa con el usuario de una persona.
- Al abrir el PR, el developer comenta en su ticket el enlace del PR.
- Al terminar, lo cierra con un comentario de lo hecho y de lo que no pudo comprobar.
- Tras tres intentos fallidos sobre el mismo error, el agente para: escribe en el issue lo que probó y lo que descarta, lo marca bloqueado y toma otro ticket. No rebaja un check para salir.

## Frontera en paralelo

El detalle y su prueba están en el [ADR 0013](../adr/0013-parallel-tickets-one-slot-per-agent.md).

- El orquestador lanza hasta tres tickets a la vez, cada uno a un subagente con su hueco: un worktree en `.claude/worktrees/slot-N` y su propia instancia de Supabase.
- Dos tickets van juntos si ninguno bloquea al otro, sus rutas previstas no se cruzan y no tocan el mismo tipo de punto caliente: migraciones, lockfiles, `GLOSSARY.md`, contratos compartidos o `supabase/config.toml`. Uno con migración y otro con lockfile pueden ir a la vez.
- Por defecto, cada developer es un subagente (la herramienta `Agent`) en su hueco, con el modelo y el esfuerzo de la escalera. Es una sesión solo si la persona quiere verla. Motivo, medido en el piloto del [ADR 0020](../adr/0020-the-agent-team-decides-and-a-gate-it-cannot-change-merges.md): la app no deja a una sesión lanzar otras sin el clic de la persona y liga al orquestador los PR que abren sus developers.
- Cada hueco tiene un solo developer. Antes de retomar el trabajo de uno parado por el límite de uso, se para o se archiva, sea subagente o sesión.
- Un ticket fusionado que espera despliegue ya no bloquea a los que dependen de su código: se pueden tomar.
- Cada developer empuja su rama y abre su PR, sin pedir el visto bueno de la persona. El orquestador lo revisa y lo fusiona con `agent_merge.py`, de uno en uno. Tras cada fusión, las demás ramas traen `main` y repiten `just check`.

## Quién fusiona

Decidido en el [ADR 0014](../adr/0014-game-first-care-is-v1-and-the-ai-merges.md) y cambiado por el [ADR 0020](../adr/0020-the-agent-team-decides-and-a-gate-it-cannot-change-merges.md), el [ADR 0021](../adr/0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md) y el [ADR 0023](../adr/0023-the-v1-scope-and-deadline-progress-by-layer-and-three-more-sensitive-kinds.md).

- El developer empuja su rama, abre su PR y activa su Auto-fix. Lo anota en «Decisiones» del PR y no pide el visto bueno de la persona.
- Fusiona el orquestador, y solo él, con `agent_merge.py` del plugin del equipo: squash, como la GitHub App del agente. Solo en un repositorio con `.claude/team.toml`, y cuando `ci-ok` y `gate` están en verde, `just check` en local sobre la rama con `main` dentro, la revisión de su tamaño sin hallazgos altos ni medios abiertos y, si el cambio se ve, la comprobación en el navegador.
- Ningún PR espera una aprobación en GitHub. Lo sensible espera el OK de la persona en el chat, antes de fusionar o de ejecutar nada: la regla está en el [ADR 0021](../adr/0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md) («La regla») y los tipos de lo sensible son siete: los cuatro del ADR 0021 (1 dinero, 2 credenciales y secretos, 3 permisos, 4 datos reales irreversibles) y los tres del [ADR 0023](../adr/0023-the-v1-scope-and-deadline-progress-by-layer-and-three-more-sensitive-kinds.md) (5 tocar producción a mano fuera del pipeline, 6 aflojar un control y 7 cambiar el alcance que fijó la persona). Cambiar o borrar un test con su motivo, declarado en «Tests existentes cambiados», no es aflojar un control. Las marcas «control» y «delicado» son la señal para que el orquestador mire si el cambio lo es.
- Siempre squash, de uno en uno, sin auto-merge, sin `--admin` y sin la API.
- La App tiene el permiso Workflows: el developer empuja también los PR que tocan `.github/workflows/`.
- La sesión de `gh` del dueño se cierra en la máquina de los agentes. La persona administra el repositorio y el ruleset desde la web.

### La puerta de fusión

Es la puerta del [ADR 0020](../adr/0020-the-agent-team-decides-and-a-gate-it-cannot-change-merges.md), que no puede cambiar el PR que juzga. Desde el [ADR 0021](../adr/0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md) ya no exige la revisión de la persona; el resto no cambia:

- `gate.yml` corre con `pull_request_target`, así que GitHub ejecuta el workflow de `main`, la rama por defecto, y nunca el del PR. Solo juzga los PR que van a `main`: su veredicto es el estado de commit `gate` sobre el último commit del PR, que va por commit, y un PR del mismo head hacia otra rama no puede pintarlo de verde. Un PR apilado queda sin `gate` hasta que se reapunta a `main`. Toma de `main` `agent_gate.py`, `flujo.py` y `.claude/team.toml`, y trae del PR solo los objetos de git: no ejecuta nada suyo ni lo saca en un árbol de trabajo. Corre sin secretos, sin acciones y con el Python del runner aislado (`-I`).
- Son tres jobs, cada uno en su runner, para que lo que corre uno no toque al siguiente:
  - `judge` pone `gate` en `pending` y ejecuta `agent_gate.py`. Puede escribir estados.
  - `flujo` ejecuta `flujo.py`. El token del job solo puede leer, y solo lo recibe en su entorno el paso que trae los objetos. No puede escribir estados, así que `gate` aguanta aunque `flujo.py` dejara de ser una ruta de control.
  - `verdict` pone `gate` en `success` o `failure` según los otros dos. Puede escribir estados y no ejecuta ningún fichero del repositorio.
- El estado `gate` queda en `pending` mientras juzga, y en `pending` si el run se cancela o muere antes de `verdict`: bloquea. Si falla `judge` o `flujo`, `verdict` lo pone en `failure`. Es un estado y no un check run porque las reglas de rama no reconocían los check runs que creaba la API ([ADR 0020](../adr/0020-the-agent-team-decides-and-a-gate-it-cannot-change-merges.md)). Ningún job se llama `gate`.
- Juzga el cuerpo del PR frente a su diff con la base común:
  - **Tamaño:** lo recalcula sin lockfiles ni generados y falla si supera el declarado en «Tamaño».
  - **Marcas:** «delicado» y «control» salen de las rutas y del contenido; cada marca que salga tiene que estar declarada junto al tamaño. Las migraciones y `infra/` son «control» por ruta: SQL y HCL esquivan cualquier patrón. «Control» por contenido: los `scripts` de un `package.json` y, en un `pyproject.toml`, las tablas `[tool]`, los entry points y el `build-system`, comparados ya analizados; las supresiones de fichero entero; un symlink o un submódulo; y contenido binario donde hay una regla de contenido. Una ruta con caracteres de control falla.
  - **Aprobación:** la puerta exige una tabla `[gate.approval]` con una marca y un owner, así que `team.toml` la apunta a la marca `aprobacion`, sin rutas ni reglas de contenido, que ningún diff levanta. Ningún PR espera una revisión. Para volver a pedirla, `mark` vuelve a «control» (ADR 0021, «Cómo se deshace»).
  - **Tests existentes:** falla si se modifican o borran tests o snapshots existentes, o si se añade un skip, un `only` o un truco de recolección de pytest (`collect_ignore`, `pytestmark`, un hook de recolección), salvo que «Tests existentes cambiados» liste esos ficheros por su ruta exacta. Es más débil que declararlo en el ticket, porque el CI no tiene clave de Linear: el revisor cruza la lista con el ticket.
  - **Dependencias:** falla con paquetes nuevos de `uv.lock` o `pnpm-lock.yaml` que no nombre «Dependencias nuevas». Cuentan como «control» los que ejecutan código al instalarse, los que cambian de fuente o de hash sin cambiar de versión y un cambio en las `[options]` de `uv.lock`. Un lockfile que no se puede leer hace fallar la puerta.
  - **`flujo`:** el título, el identificador, las secciones y el orden del test en rojo, como antes, ahora desde la puerta.
- Dependabot no puede escribir el tamaño ni las dependencias, así que la puerta no se los pide mientras todos los commits del PR sean suyos; con un commit de otro, se juzga como cualquier PR. Las marcas sí se le piden, y las declara quien edite el cuerpo. Los tests existentes le aplican igual.
- La marca «control» de `team.toml` lista los controles. Ya no hay `CODEOWNERS` que los repita ni revisión que pedir: la lista es lo que el orquestador mira antes de decidir si un cambio es sensible. Son estos:
  - Los workflows y scripts de CI.
  - La configuración de cada check y los ficheros de configuración conocidos que la sustituyen (`pytest.ini`, `.pytest.toml`, `.coveragerc.toml`, `.importlinter`, `ruff.toml`, `uv.toml`, los de mise en cualquier carpeta, `vite.config.*`, `eslint-suppressions.json`…).
  - Lo que cambia lo que ve un check sin configurarlo: `sitecustomize`, `*.dist-info`, `pyvenv.cfg`, `*.pyi`, `typings/` y `*.pyc`.
  - Los scripts de los checks locales y los módulos que importan.
  - La configuración del agente, las migraciones, `infra/`, la gestión de secretos y los tests de oráculo.

  `test_control_paths.py` falla si falta uno. Saca de la biblioteca instalada los nombres de pytest, coverage e import-linter; los demás hay que releerlos al subir de versión.
- Las recetas fijan la configuración de cada check de Python (TWO-97):
  - Nombran su fichero: `pytest -c pyproject.toml`, `--cov-config`, `lint-imports --config`, `ruff --config` y `pyright --project`.
  - pytest carga solo los plugins que nombran.
  - ruff recibe por nombre los ficheros que git sigue o no ignora.

  Así, un fichero de configuración que añada un PR no les gana precedencia. La lista no impide que el código que añade el propio PR (un módulo que suplanta a una biblioteca, un test que parchea el ejecutor) altere lo que ejecutan los tests, porque `ci-ok` ejecuta código del PR: ese límite queda para otro ticket.
- El PR que añade o cambia la puerta no la pasa: GitHub corre la copia de `main`. Lo juzgan `just check-pr-body`, los tests de `agent_gate.py` y la revisión del orquestador.

## Cuándo se cierra un ticket

- Un ticket del juego se cierra fusionado y comprobado en local. No espera al despliegue.
- Un ticket del carril de despliegue se cierra cuando la prueba de humo pasa en producción.
- El tope de cinco PR sin desplegar está en suspenso hasta el primer despliegue de migraciones y front. Después cuenta solo los PR desplegables.

## Ramas y PR

- Rama: `<id>-<resumen-corto>`, por ejemplo `two-42-affinity-bonus`.
- Título del PR: `tipo(ámbito): resumen en inglés (ID)`, por ejemplo `feat(domain): add affinity bonus to feeding (TWO-42)`. El prefijo real del identificador lo da Linear.
- Tipos: `feat`, `fix`, `refactor`, `perf`, `test`, `docs`, `build`, `ci` y `chore`. Un `!` tras el ámbito marca un cambio que rompe un contrato.
- La fusión es siempre squash: el título del PR es el commit que queda en `main`.
- Solo los triviales y los PR de Dependabot van sin identificador. Todo trabajo normal o complejo tiene su issue, aunque sea de una línea; el check `flujo` lo exige en las zonas delicadas.
- Cuerpo del PR: las secciones de la plantilla. Con identificador, el check `flujo` exige «Tamaño» y, si no es trivial, «Revisión»; en zonas delicadas, además, «Evidencia» y «Peligro de fusión», y el tamaño no puede ser trivial ni normal. «Decisiones» recoge lo reversible que el agente decidió por su cuenta y por qué ([ADR 0020](../adr/0020-the-agent-team-decides-and-a-gate-it-cannot-change-merges.md)): ningún check la exige, la lee el revisor.
- En un PR `fix` que cambia código de `apps/` o `packages/`, `flujo` exige que el primer commit que toca ese código vaya precedido por un commit que solo toca tests: el test en rojo, en su propio commit. Con ramas laterales, cada commit con código debe descender de ese commit. Traer `main` con un merge no cuenta; sí cuenta el código que el merge cambia frente a sus dos padres, como el que se escribe al resolver un conflicto. Si el test y el arreglo ya comparten commit, hay que rehacer la rama.
  - Límite con los PR apilados: `flujo` juzga todos los commits entre la base y la cabeza del PR. Si el PR de debajo se fusionó con squash y el de arriba trae `main` con un merge, los commits originales del de abajo siguen en ese rango y cuentan como suyos. Eso puede dar un falso fallo, nombrando un commit ajeno, o un falso paso, si el rojo del de abajo «cubre» el código del de arriba. Hoy la salida es revisar a mano el orden de los commits propios del PR.
- Antes de abrir el PR, `just check` completo en local. El hook `pre-push` que instala `just setup` lo repite antes de cada `git push` y para el push si falla. Quien instaló los hooks antes de que existiera debe volver a ejecutar `just setup`.
  - Como `just check` comprueba el checkout, el hook rechaza el push en tres casos: si no se empuja `HEAD`, si el árbol tiene cambios o ficheros sin seguir, y si el worktree no es la carpeta principal ni un hueco pero usa su Supabase. Se empuja desde el worktree de esa rama, con el árbol limpio.
  - Un push tarda unos 3 minutos. Desde una herramienta con un límite de 2 minutos, se lanza en segundo plano o con un límite mayor.
  - Saltarlo con `git push --no-verify` solo vale cuando ese mismo árbol acaba de pasar `just check` completo.
- Antes de `gh pr create`, el cuerpo en borrador pasa por `just check-pr-body FICHERO "título"`. Da el veredicto del check `flujo` del CI sobre ese cuerpo, ese título y los ficheros cambiados frente a la base, que trae antes de `origin`. Sin título, juzga el asunto del último commit que no es un merge. Un PR apilado añade `--base RAMA`. Después, `gh pr create --title "título" --body-file FICHERO`.
