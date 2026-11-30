# 0020. El equipo de agentes decide lo reversible y fusiona tras una puerta que no puede cambiar

- Estado: aceptada
- Fecha: 2026-11-29
- Cambia el [ADR 0014](0014-game-first-care-is-v1-and-the-ai-merges.md) («Quién fusiona» y «Con qué se trabaja») y la sección «Quién fusiona» de `docs/agents/issue-tracker.md`. Lo que afloja una aprobación entra en vigor solo cuando la puerta de este ADR funciona y se ha probado; hasta entonces sigue valiendo el ADR 0014 tal cual
- Nota del 30 de noviembre de 2026 (TWO-99): el [ADR 0021](0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md) retira la aprobación de la persona en GitHub, `CODEOWNERS` y la falta del permiso Workflows de la App, y lo sensible pasa a esperar su OK en el chat. La decisión de abajo se conserva como se tomó; donde habla de lo que espera a la persona, de `CODEOWNERS` o de que ella empuja los workflows, se lee según el 0021

## Contexto

La revisión del 28 de noviembre (estudio «equipo CEO, orquestador y developers», pestaña «Validación 13») midió cuatro días de trabajo en este repositorio:

- La persona entró 3,4 veces por cada commit fusionado con mensajes y comandos (5,9 contando preguntas, planes y permisos). Solo 2 de 39 sesiones terminaron sin ella.
- Un tercio de esas entradas era evitable: 22 comandos para lanzar skills de Pocock reservadas a la persona, 16 relevos entre sesiones, 28 confirmaciones rutinarias (14 para activar Auto-fix) y 28 vistos buenos a push, PR o fusión que pedían las instrucciones del agente.
- La puerta de fusión tiene dos huecos. El check `ci-ok` sale de `ci.yml`, que corre con el evento `pull_request`, y en ese evento GitHub ejecuta el workflow tal como queda en el PR: el script de `flujo` se lee de la rama base, pero el propio PR puede cambiar el workflow que lo llama o el job que suma los resultados. Y el agente actúa con la cuenta del dueño (`gh` autenticado con `repo` y `workflow`), que puede cambiar el ruleset.

## Decisión

Decidido por la persona el 29 de noviembre, respondiendo a las preguntas del apartado 8 de ese informe y a tres más sobre la identidad del agente.

### Las skills de Pocock las sigue el agente

El orquestador y los developers ejecutan las skills de Pocock reservadas a la persona leyendo su `SKILL.md` instalado y siguiéndolo, sin invocarlas, como hace el propio autor en su skill `chief-of-staff`. Los archivos instalados no se editan. La persona entra en una sola sesión por épica: responde a la entrevista, confirma las costuras de test y aprueba el desglose. No teclea comandos.

### Decide y deja constancia

Lo reversible lo decide el agente y lo anota en el apartado «Decisiones» del PR: enfoque, nombres, estructura, empujar su rama, abrir el PR, activar Auto-fix y archivar la sesión. Cuando dos lecturas del ticket dan trabajo materialmente distinto, el developer pregunta al orquestador, no a la persona. A la persona llega siempre lo irreversible, lo que cuesta dinero, producción y los controles, y el qué o el porqué de producto que la spec no cubre, agrupado en la frontera de fase.

### Tamaños con pasos proporcionales

Tres tamaños (trivial, normal y complejo) y dos marcas que se suman a cualquiera: «delicado» y «control». El orquestador clasifica antes de empezar con señales comprobables; el developer solo puede subir la clase; un check desde la rama base la recalcula sobre el diff y falla si lo calculado supera lo declarado. Trivial y normal no pasan por entrevista, spec ni tickets, ni por plan aprobado: el plan va en el PR. Los umbrales y la matriz de pasos viven en la configuración del agente del proyecto.

### La aprobación de la persona, solo en la lista de controles

La persona aprueba todo PR que toque la lista de controles: workflows de CI, scripts de checks, configuración del agente, gestión de secretos, IAM y tests de oráculo. Se exige con `CODEOWNERS` sobre esa lista y la revisión de code owners en el ruleset. Los tests nuevos son libres. Un check desde la rama base falla si el PR borra o modifica tests o snapshots existentes, o si añade un skip, salvo que el PR declare ese cambio de comportamiento. Otro falla con dependencias nuevas que el PR no declare, y las que ejecutan código al instalarse cuentan como control.

La declaración va en el cuerpo del PR, en «Tests existentes cambiados» y «Dependencias nuevas», no en el ticket: el CI no tiene clave de Linear. Es más débil que «lo declara el ticket aprobado», porque quien escribe el PR escribe también la declaración. El revisor cruza esa lista con el ticket. Bajar un umbral no lo detecta el check por contenido: la configuración de los umbrales (`pyproject.toml`, `vitest.config.*` y demás) está en la lista de controles.

Riesgo aceptado: un test debilitado dentro de un PR que sí declara el cambio solo lo ve el revisor.

### Identidad propia del agente

El agente actúa en GitHub como una GitHub App propia, con permisos de contenidos y pull requests, sin Workflows, Checks ni Administration. Sin Workflows no puede crear ni cambiar un workflow: si pudiera, un workflow de una rama sin PR podría pintar en verde el check obligatorio sobre el commit de otro PR, porque GitHub lo firma igual como GitHub Actions y una cuenta personal no tiene reglas por ruta. Los PR que tocan `.github/workflows/` los prepara el agente en una rama local y la persona los empuja con un token de un solo uso, en la misma entrada en que los aprueba. La App se instala solo en los repositorios que ya tienen su puerta.

Cuando la App funcione, la sesión de `gh` del dueño se cierra en la máquina donde trabajan los agentes. La persona administra el repositorio, el ruleset y sus aprobaciones desde la web.

### La puerta, tal como se construyó (TWO-86)

`gate.yml` corre con `pull_request_target`. Lee de la base `agent_gate.py`, `flujo.py` y `.claude/team.toml`; del PR, solo objetos de git. El detalle de lo que juzga está en `docs/agents/issue-tracker.md` («La puerta de fusión»), y la configuración, documentada en el propio `team.toml`.

La prueba de anclaje del 29 de noviembre descubrió dos cosas que cambian la forma de la puerta:

- **El workflow sale siempre de la rama por defecto.** Desde el 8 de diciembre de 2025, `pull_request_target` toma el workflow y el commit de la rama por defecto, sea cual sea la base del PR ([changelog de GitHub](https://github.blog/changelog/2025-11-07-actions-pull_request_target-and-environment-branch-protections-changes/)). Un PR en borrador contra una rama de prueba con su propio `gate.yml` no lanzó ninguna ejecución (`actions/runs?event=pull_request_target` dio `total_count: 0`), y el head del PR solo tenía los checks de `ci.yml`. Por eso las reglas salen de `github.sha`, la punta de `main`, y el diff sale de la base común entre la base del PR y su head.
- **GitHub bloquea `pull_request_target` en repos públicos desde el 2 de diciembre de 2026**, salvo que una política de eventos de Actions lo permita ([changelog de GitHub](https://github.blog/changelog/2026-11-02-pull_request_target-blocked-by-default-december-2/)). La política del repositorio lo permite solo para `.github/workflows/gate.yml`.

Como el check del propio job no cuenta para el PR, el job publica el veredicto como **estado de commit** `gate` sobre el head del PR: `pending` antes de nada y `success` o `failure` al final. Si el job muere a medias, el estado se queda en `pending` y bloquea; si falta un archivo de reglas, falla. El ruleset exige `gate` de la integración GitHub Actions (`integration_id` 15368). Lo firma GitHub Actions igual que el job de cualquier workflow, así que la defensa es que ningún otro workflow tenga `checks: write` ni `statuses: write`, y que nadie más que la persona pueda empujar un workflow: la App no tiene Workflows.

Un estado y no un check run, por lo que mostró la sentada A. La primera versión publicaba un check run `gate` con la Checks API. Los check runs creados así caían en la suite de la primera ejecución, junto a un `judge` en rojo, y las reglas de rama nunca los reconocieron: la caja de fusión decía «Expected — Waiting for status to be reported» aunque GraphQL daba `gate` en verde y obligatorio, y `main` quedó bloqueado para todos los PR. Un estado de commit no tiene suites: cuenta el último estado de cada contexto sobre el commit. El job sigue llamándose `judge`, porque un job llamado `gate` crearía también un check run con ese nombre.

El estado va por commit, no por PR: dos PR desde el mismo head comparten su `gate`. Por eso la puerta solo juzga los PR que van a la rama por defecto: el trigger lleva `branches: [main]`, y el job no da nunca verde si la base del evento no es la rama por defecto. Si no, un PR del mismo head hacia otra rama, con un cuerpo a medida, pintaría de verde el PR contra `main`. Un PR apilado queda sin `gate`, y en rojo si llega a juzgarse, hasta que se reapunta a `main` cuando se fusiona el de debajo.

Las revisiones de seguridad del cambio llevaron a la lista de controles los ficheros que sustituyen a otro de la lista (un `pytest.ini` manda sobre el `pyproject.toml`, `uv.toml` sobre `[tool.uv]`, y así).

Las migraciones y `infra/` entran enteras en la lista de controles, por ruta. Se intentó marcarlas por contenido (un `GRANT`, IAM) y dos verificaciones seguidas lo esquivaron. SQL y HCL tienen cadenas `E''`, comentarios anidados y heredocs que ningún patrón lee como Postgres o Terraform, y un dato protegido se puede copiar a una tabla nueva sin RLS con un `insert … select`. Cada tabla nueva trae además sus políticas, que son la frontera del aislamiento entre parejas. El contenido queda solo para lo que se compara analizado (los `scripts` de un `package.json`, las tablas `[tool]` de un `pyproject.toml`), para los lockfiles, leídos en la forma que escribe su herramienta y fallando ante cualquier otra, y como red para construcciones de una línea, como las supresiones de fichero entero. Medido sobre los 20 últimos commits de `main`: 11 se habrían fusionado sin la persona; los 9 «control» eran CI, herramientas, migraciones o tocaban el test de oráculo de RLS.

Riesgos aceptados de la puerta:

- Las reglas de contenido son una red, no una frontera. Cualquier módulo que importen los tests puede desactivarlos (un hook de pytest, salir antes de tiempo), y una supresión por línea apaga un aviso. La frontera robusta es la lista de controles por ruta. Un check en CI que exija un mínimo de tests recogidos cerraría lo primero: queda como trabajo aparte.

- Las revisiones no relanzan `pull_request_target`. Si el owner retira su aprobación en un PR que solo es «control» por contenido, el `gate` verde sigue en pie hasta otro evento: quien retira la aprobación pone también una etiqueta. Los controles por ruta los cubre además la revisión de code owners del ruleset.
- Un paquete del registry con wheels solo para otras plataformas se construye desde su sdist en esta, y el lector de `uv.lock` no lo ve.
- Si el agente conserva la sesión de `gh` del dueño, puede aprobar como owner y la puerta cae: cerrar esa sesión es parte de la puesta en marcha de la App.
- Hasta que se aplique la decisión sobre el plan (abajo), el job `plan` de `ci.yml` corre con `pull_request` y asume por OIDC el rol de plan, que lee el estado de Terraform. Quien pueda empujar una rama puede cambiar lo que ese job ejecuta (código de `infra/` con data sources externos, los scripts que llama) y obtener credenciales de ese rol sin fusionar nada ni pasar por la puerta. Hoy puede hacerlo la cuenta del dueño, y con la App también el agente, que solo tiene Contents. No lo introduce la puerta, pero la puerta no lo cubre.
- Dos PR hacia `main` desde el mismo head comparten su `gate`: si la persona aprueba uno, el otro puede salir en verde con el mismo commit. Se acepta porque lo que se fusiona es exactamente el commit aprobado, y cualquier push nuevo invalida la aprobación; solo difieren las declaraciones del cuerpo.
- Un `gate` verde no se vuelve a juzgar cuando `main` endurece `team.toml` o los scripts de la puerta: vale hasta el siguiente evento del PR. Exigir la rama al día con `main` lo cerraría, pero costaría una re-aprobación de la persona en cada PR de control tras cada fusión.
- El lector de `pnpm-lock.yaml` solo acepta, línea a línea, el subconjunto de YAML que escribe pnpm, y falla con cualquier otra forma. Si una versión de pnpm cambiara su forma de escribir, la puerta fallaría en los PR que tocan el lockfile hasta adaptarlo: un fallo cerrado, no un hueco.

Decidido por la persona el 29 de noviembre, a la vista de la puerta construida:

- **El `plan` del stack corre solo en `main`.** El rol `twochi-plan` confía solo en `ref:refs/heads/main` del `sub` inmutable del repositorio, y los PR dejan de ejecutar el job `plan` y su comentario. El revisor de un PR ya no ve el plan; los cambios de `infra/` son de todos modos «control» y la persona revisa su código. El riesgo del apartado anterior queda cerrado cuando ese cambio se fusiona y se aplica `bootstrap`.
- **El ruleset no exige aprobar el último push** (`require_last_push_approval` apagado). Los PR que tocan workflows los empuja la persona, porque la App no tiene Workflows, y no puede aprobar su propio push: se quedarían atascados con el bypass vacío. Un push tras la aprobación ya lo cubren `dismiss_stale_reviews_on_push` y la comprobación `commit_id == head` de la puerta.
- **Las migraciones e `infra/` siguen siendo «control» por ruta**, con el coste medido arriba: toda migración espera a la persona.

### Escalado a Fable

Dos escalados a Fable 5.2 por épica sin preguntar, sin créditos de pago: se cortan al llegar al tope semanal de Fable del plan. Cada escalado queda anotado. Si el arnés no deja al orquestador lanzar Fable sin el clic de la persona, el escalado sigue pasando por ella y se cuenta.

### Con qué se trabaja

La escalera de modelos del estudio sustituye a «Opus por defecto» del ADR 0014: orquestador Opus 5.5 high, developers Sonnet 5.5 high, Haiku 5.5 para buscar y resumir, Fable 5.2 high como escalado.

### Nota del 29 de noviembre de 2026: los developers son subagentes

Decidido por la persona tras el piloto de este ADR. Por defecto, los developers del equipo de agentes son subagentes del orquestador (la herramienta `Agent`, con el modelo y el esfuerzo de la escalera, cada uno en su hueco `.claude/worktrees/slot-N`). Son sesiones solo si la persona quiere verlas.

El piloto midió dos cosas:

- La app no deja a una sesión arrancada por otra lanzar sesiones sin el clic de la persona.
- La app liga al orquestador los PR que abren sus developers.

Donde esta decisión habla de sesiones de developers («archivar la sesión», los relevos entre sesiones), se lee «developers». El resto no cambia: lo que decide el developer, las preguntas al orquestador y la escalera de modelos. La entrada única de la persona por épica sigue siendo una sesión.

### Nota del 30 de noviembre de 2026: la puerta en tres jobs (TWO-96)

La puerta se llevó a una plantilla genérica del plugin del equipo, y su revisión de seguridad la partió en tres jobs. Aquí `flujo.py` corría en el mismo job que publica `gate`, con un token que podía escribir estados. Hoy no se puede aprovechar, porque `.github/**` es ruta de control y cambiar `flujo.py` pide la aprobación de la persona, pero el hueco se abriría si la lista de controles se estrechara.

Ahora `gate.yml` tiene tres jobs, como la plantilla: `judge` pone `gate` en `pending` y ejecuta `agent_gate.py`; `flujo` ejecuta `flujo.py` con un token de solo lectura; y `verdict` publica el veredicto sin ejecutar ningún fichero del repositorio. Solo `judge` y `verdict` pueden escribir estados. El resto de esta decisión no cambia: el contexto sigue siendo `gate`, lo firma GitHub Actions y ningún job se llama `gate`. Donde arriba dice «el job», se lee «el run».

### Nota del 30 de noviembre de 2026: cada check fija su configuración (TWO-97)

Una auditoría encontró que la lista de controles era un subconjunto de los ficheros que leen los checks. pytest 9.2.0, coverage 7.17.3 e import-linter 2.16 leen `.pytest.toml`, `.coveragerc.toml` y `.importlinter` antes que `pyproject.toml`, y ninguno estaba en la lista. Un PR trivial podía añadir un `.pytest.toml` que saltara el test de RLS y quitara la cobertura, y la puerta no levantaba ninguna marca.

Se cierra por dos lados:

- **Las recetas fijan la configuración de cada check de Python.**
  - Nombran su fichero: `pytest -c`, `--cov-config`, `lint-imports --config`, `ruff --config` y `pyright --project`. Un fichero de configuración nuevo no gana precedencia, aunque falte en la lista.
  - pytest carga solo los plugins que la receta nombra (`--disable-plugin-autoload` y un `-p` por cada uno), no uno que registre un `*.dist-info` en `sys.path`.
  - ruff recibe por nombre la lista de ficheros que da git: los seguidos y los no seguidos que git no ignora. Así ningún `exclude`, `.gitignore` anidado ni carpeta de sus exclusiones por defecto (`venv/`, `dist/`…) le quita un fichero seguido. Tampoco entra desde la carpeta principal en los worktrees de otras ramas.
- **La lista cubre los ficheros de configuración conocidos de cada herramienta de los checks**, leídos en el código de su versión instalada. Cubre también lo que cambia lo que ve un check sin configurarlo:
  - `sitecustomize` y `usercustomize`, que Python importa desde cualquier carpeta de `sys.path`.
  - Los metadatos de distribución (`*.dist-info`, `*.egg-info`).
  - El marcador de un entorno virtual (`pyvenv.cfg`), con el que pytest y pyright se saltan la carpeta.
  - Los stubs (`*.pyi`, `typings/`).
  - El bytecode (`*.pyc`).
  - La configuración de mise en cualquier carpeta.

  `.github/scripts/test_control_paths.py` falla si falta uno. Saca de la biblioteca instalada los nombres de pytest, coverage e import-linter; los demás hay que releerlos al subir de versión.

Límite conocido: nada de esto impide que el código que añade el propio PR altere lo que ejecutan los tests, porque `ci-ok` ejecuta código del PR. Puede ser un módulo que suplante a una biblioteca por `pythonpath`, o un test nuevo que parchee el ejecutor de pytest al importarse. Cerrarlo pide ejecutar los tests de oráculo desde la rama base, y queda para otro ticket. La decisión no cambia: la frontera sigue siendo la lista de controles por ruta, y esta nota dice hasta dónde llega.

## Consecuencias

- Orden de seguridad: primero la identidad del agente, la puerta desde la rama base, `CODEOWNERS` y el ruleset, probados con un PR que toca un control y no se puede fusionar sin la persona. Solo después se retiran sus aprobaciones fuera de la lista de controles.
- Las entradas de la persona se cuentan solas desde las transcripciones locales, y una causa evitable que se repite abre un punto de retro. Cada cambio de skill o de instrucciones cita el recuento que lo motiva.
- La regla «decide y deja constancia» solo vale si alguien lee la constancia: por eso va en el cuerpo del PR, que el revisor lee siempre.
- Una cuenta personal de GitHub no tiene reglas por ruta ni workflows obligatorios: la puerta se apoya en un check que el PR no puede cambiar y en `CODEOWNERS`.
- Lo que no cambia del ADR 0014: el juego primero, el carril de despliegue, el squash de uno en uno sin auto-merge, producción solo por el pipeline con el clic de una persona y los ajustes de permisos de Claude Code en manos de la persona.
