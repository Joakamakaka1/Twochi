# 0021. El orquestador fusiona todo, y lo sensible espera el OK de la persona en el chat

- Estado: aceptada
- Fecha: 2026-11-30
- Cambia el [ADR 0020](0020-the-agent-team-decides-and-a-gate-it-cannot-change-merges.md) («La aprobación de la persona, solo en la lista de controles», «Identidad propia del agente» y los riesgos de la puerta que dependen de ella) y el [ADR 0014](0014-game-first-care-is-v1-and-the-ai-merges.md) («Quién fusiona», «El juego primero, el despliegue por su carril» y «Lo que sigue pidiendo permiso»). Ticket TWO-99

## Contexto

El proyecto es personal y de una persona, el CEO. Las aprobaciones en GitHub y los pasos manuales le frenan más de lo que le protegen. Lo medido entre el 28 y el 30 de noviembre:

- El despliegue a producción lleva parado desde el 28 de noviembre esperando su clic en el entorno `prod`: 13 fusiones sin desplegar.
- Aprobó a mano tres PR de control con su etiqueta, el 29 y el 30 de noviembre. En los 20 últimos commits de `main`, 9 de 20 eran «control» ([ADR 0020](0020-the-agent-team-decides-and-a-gate-it-cannot-change-merges.md), «La puerta, tal como se construyó»): casi la mitad del trabajo esperaba.
- Cambiar workflows le costó dos sentadas con un wizard, porque la App del agente no tiene el permiso Workflows y los PR que tocan `.github/workflows/` los empujaba la persona.

La lista de controles se escribió para que la persona viera lo que podía debilitar la puerta. Pero mira rutas, y la persona no quiere mirar rutas: quiere enterarse de los pocos cambios que le cuestan dinero, que abren una puerta o que no tienen vuelta atrás, y de los demás no.

## Decisión

Decidido por la persona el 30 de noviembre de 2026.

### La regla

- Ningún PR espera una aprobación de la persona en GitHub. El orquestador revisa cada PR, manda corregir y, cuando está limpio y `ci-ok` y `gate` están en verde, lo fusiona con `agent_merge.py`. Los developers no fusionan.
- Antes de fusionar o ejecutar algo **sensible**, el orquestador se lo dice a la persona en el chat y espera su OK. Sensible es exactamente esto:
  1. **Dinero:** recursos de pago nuevos o más caros, cambios de `infra/` que creen o amplíen recursos, planes de pago y topes de gasto de las API de modelos.
  2. **Credenciales y secretos:** cómo se guardan o se rotan, claves y tokens nuevos, clientes OAuth y secretos de CI.
  3. **Permisos:** IAM de AWS, roles y políticas de la base de datos (`grant`, RLS: quién ve los datos de quién), permisos de la GitHub App y de los propios agentes (`.claude/`, los ajustes de Claude Code). Cuentan también los permisos de la CI: el bloque `permissions` de un workflow (en particular `statuses`, `checks`, `id-token` o cualquier `write`), los secretos y entornos que un workflow usa, y un workflow nuevo.
  4. **Datos reales irreversibles:** borrar o transformar datos de producción sin vuelta atrás, como una migración que elimina columnas o tablas con datos o un borrado en producción.
- El aviso dice qué cambia, por qué, qué riesgo tiene y cómo se deshace.

Esta es la definición. Los demás documentos la enlazan y no la repiten.

### La puerta se queda como está

La puerta automática (`gate`) sigue juzgando el tamaño, las marcas, los tests existentes, las dependencias y `flujo`. Solo deja de exigir la revisión de la persona. Las marcas «control» y «delicado» siguen saliendo por ruta y por contenido, y el PR sigue declarándolas junto al tamaño: ahora son la señal para que el orquestador mire si el cambio es de uno de los cuatro tipos de arriba. No lo son todos los que las levantan (un workflow que arregla un paso de CI es «control» y no es sensible mientras no toque permisos, secretos ni entornos), ni solo ellos (una migración puede ser «delicada» sin ser «control»), por eso la decisión la toma el orquestador leyendo el cambio y no una lista de rutas.

### Cómo se configura, sin tocar la puerta

`agent_gate.py` exige una tabla `[gate.approval]` con una marca que exista y al menos un login. Hacerla opcional sería más limpio, pero es otro cambio en la puerta y en su plantilla del plugin, y queda para después. Hoy se resuelve con configuración:

- `.claude/team.toml` declara una marca `aprobacion` sin rutas y sin reglas de contenido, que ningún diff levanta, y `[gate.approval].mark` apunta a ella. El login de la persona sigue en `owners`.
- `.github/CODEOWNERS` se retira. Sin la regla del ruleset solo serviría para que GitHub pidiera revisiones a la persona por correo. Dejarlo «inerte» no era una opción.
- `team.toml` gana las tablas `[project]` y `[team]` que el plugin del equipo lee y que faltaban: el comando de verificación, el tracker, la rama por defecto, la UI y la escalera de modelos del estudio.
- Los tests prueban las dos cosas: con la configuración del proyecto, un PR que levanta «control» pasa la puerta sin leer ninguna revisión, y la marca de aprobación no la levanta ningún diff.

### Producción sale al fusionar

El despliegue a producción sale solo al fusionar en `main`. La persona quita la revisión obligatoria del entorno `prod`. `deploy.yml` no cambia: ya despliega solo desde `main` y solo si algo que lee el stack cambió desde el último despliegue con éxito. El rol de AWS de `twochi-apply` sigue confiando solo en el entorno `prod`, que sigue limitado a `main`.

### La App recibe Workflows

La persona da a la App del agente el permiso Workflows. Los PR que tocan `.github/workflows/` los empuja el developer, como los demás.

## Lo que cambia

Del [ADR 0020](0020-the-agent-team-decides-and-a-gate-it-cannot-change-merges.md):

- «La aprobación de la persona, solo en la lista de controles»: ya no hay aprobación de la persona en GitHub. Se queda lo demás de ese apartado: los tests existentes y las dependencias nuevas se declaran en el cuerpo, y la puerta los comprueba.
- «Identidad propia del agente»: la App recibe Workflows, y los PR de workflows ya no los empuja la persona con un token de un solo uso.
- `.github/CODEOWNERS` desaparece, y con él la revisión de code owners del ruleset. El test que lo ataba a la lista de `team.toml` pasa a comprobar que la lista sigue incluyendo la puerta y la configuración del agente, y que nadie devuelve un CODEOWNERS.
- La lista de controles de `team.toml` no cambia de contenido. Cambia lo que provoca: el aviso del orquestador, no una revisión.
- El resto del ADR 0020 no cambia: la puerta desde la rama base en tres jobs, el estado `gate`, los tamaños, las marcas, los tests existentes, las dependencias y que cada check fije su configuración.

Del [ADR 0014](0014-game-first-care-is-v1-and-the-ai-merges.md):

- «Quién fusiona»: «Espera a una persona solo el PR que debilita un control» pasa a «lo sensible espera su OK en el chat antes de fusionarse». Ampliar permisos de IAM o de un rol de la base y cambiar cómo se guardan los secretos son los tipos 3 y 2 de arriba. Quitar o relajar un check de CI ya no espera a nadie: lo vigilan la puerta y la revisión del orquestador. El ruleset sigue siendo de la persona, y el agente no lo toca.
- «A producción se sigue llegando solo por el pipeline y con el clic de una persona»: el pipeline sigue siendo el único camino, pero sin el clic.
- «Lo que sigue pidiendo permiso»: la lista de la persona es ahora la de los cuatro tipos sensibles, y se pide en el chat y antes de fusionar. Se queda aparte lo que ya no es un PR: borrar algo fuera del repositorio, tocar producción fuera del pipeline y usar datos reales de la persona.

## Riesgos que la persona asume

- **Un cambio sensible puede entrar sin que lo vea.** Un cambio de esquema, de permisos o de la configuración de los agentes se fusiona si el orquestador no lo reconoce como sensible. Antes lo paraba GitHub; ahora lo para el criterio del orquestador.
- **El aviso es una instrucción, no un bloqueo.** Nada técnico impide al orquestador fusionar sin avisar. La red que queda: la puerta automática (tamaño, marcas, tests existentes, dependencias, `flujo`), los tests de oráculo (`test_rls.py` y `test_backup_role.py`: cambiarlos es modificar tests existentes, y el PR tiene que declararlo) y la revisión de cada PR por el orquestador, con su tamaño de revisión.
- **El tipo sensible no lo calcula ningún check.** Las marcas por ruta y por contenido están afinadas para el riesgo de debilitar un check, no para estos cuatro tipos. Un `grant` en una migración, una clave nueva o un recurso de pago de Terraform los reconoce quien lee el diff.
- **La defensa estructural de los workflows se pierde.** El [ADR 0020](0020-the-agent-team-decides-and-a-gate-it-cannot-change-merges.md) quitó Workflows a la App porque un workflow en una rama sin PR, con `statuses: write`, podría pintar `gate` en verde sobre el commit de otro PR: GitHub lo firma igual. Con Workflows, esa puerta se abre para quien empuje una rama con la App, y la defensa pasa a ser solo que el orquestador lea cada PR que toca `.github/`. Un test sigue comprobando que ningún workflow del árbol tiene `checks: write` ni `statuses: write` salvo `gate.yml`, pero lo ve en el PR, no en una rama que nunca llega a serlo. El riesgo queda cubierto por el aviso del tipo 3, que cuenta los permisos de un workflow y un workflow nuevo; y ese aviso es una instrucción y no un bloqueo.
- **El despliegue no espera a nadie.** Una fusión de `main` que cambia el stack se aplica sola. La barrera son las guardas de `plan_check.py` y que `infra/` y las migraciones sean sensibles por el aviso. Una migración que borra datos de producción es del tipo 4: el aviso debe llegar antes de fusionar, no después.
- **`prod` deja de ser la barrera de las credenciales de producción.** Cualquier job de `main` que declare ese entorno recibe el token `ci-prod`, que lee todo `twochi-prod`, y puede asumir `twochi-apply`. Es la situación que el [ADR 0012](0012-dump-with-read-only-role.md) evitó para `backup` con un rol de solo lectura, y aquí no hay rol de solo lectura que la acote. Lo que queda es que solo `main` entra y que un workflow nuevo se lee como cualquier PR que toca `.github/` (tipo 2: credenciales y secretos).
- **Nadie más lee cada PR.** El único lector crítico es el orquestador, que es también quien fusiona. Es el riesgo que ya aceptó el ADR 0014 («Sin la fusión de una persona…»), ahora extendido a lo que el ADR 0020 había reservado a la persona.

## Cómo se deshace

- Volver a pedir la aprobación: en `team.toml`, `[gate.approval].mark = "control"`; restaurar `.github/CODEOWNERS` con la lista de controles y su test; y la persona vuelve a activar en el ruleset la revisión de code owners.
- Volver a pedir el clic de producción: la persona reactiva la revisión obligatoria del entorno `prod`.
- Quitar Workflows a la App: la persona lo hace en los ajustes de la App.

## Lo que hace la persona fuera del repositorio

Este PR cambia el repositorio. Estos tres pasos son de la persona y no se hacen desde aquí:

- Quitar la revisión de code owners del ruleset de `main`. Sin `CODEOWNERS` no pediría nada, pero si se quedara una regla de revisión obligatoria, ningún PR podría fusionarse sin ella.
- Quitar la revisión obligatoria del entorno `prod`.
- Dar a la App del agente el permiso Workflows.

## Consecuencias

- Los 13 PR sin desplegar salen en cuanto la persona quita la revisión de `prod` y un `main` nuevo cambia el stack.
- El PR de este ADR es el último que aprueba la persona. `gate` queda en rojo hasta que lo aprueba, porque se juzga con el `team.toml` de `main`, que todavía la exige.
- El orquestador pasa a necesitar una instrucción propia que diga lo mismo que este ADR: es suya la lectura de cada PR y el aviso. Las skills del plugin del equipo y las instrucciones personales de la persona viven fuera de este repositorio y se actualizan aparte.
- Lo que no cambia del ADR 0020: la puerta, las marcas, los tamaños, la regla de «decide y deja constancia», la ceremonia de tickets, secciones del PR y test en rojo, y el squash de uno en uno sin auto-merge ni `--admin`.
