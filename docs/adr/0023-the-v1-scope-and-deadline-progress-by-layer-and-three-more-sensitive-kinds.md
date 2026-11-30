# 0023. El alcance y la fecha de la v1, el avance por capas y tres tipos más de lo sensible

- Estado: aceptada
- Fecha: 2026-11-30
- Cambia el [ADR 0014](0014-game-first-care-is-v1-and-the-ai-merges.md) («Qué es la v1»: la lista «Después, por este orden y sin bloquear la v1») y el [ADR 0021](0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md) («La regla»: los cuatro tipos de lo sensible pasan a siete; y dos frases de «Lo que cambia»: la de quitar o relajar un check y la de tocar producción y usar datos reales). Ticket TWO-100

## Contexto

El 30 de noviembre de 2026 la persona (el CEO) dejó por escrito qué es la v1, para cuándo la quiere y cómo quiere ver el avance. Hasta ahora el [ADR 0014](0014-game-first-care-is-v1-and-the-ai-merges.md) fijaba solo el mínimo (el cuidado de la mascota) y dejaba lo demás «sin bloquear la v1», sin fecha ni medida. El [ADR 0021](0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md) definió lo sensible con cuatro tipos y dejó fuera lo que la persona sigue queriendo ver antes de que pase: tocar producción a mano, aflojar un control y cambiar el alcance.

## Decisión

Decidido por la persona el 30 de noviembre de 2026.

### Alcance de la v1

Entra:

- Que todo lo de IA funcione: la épica TWO-60 entera, es decir, el chat, la memoria con el worker y la cola, los guardrails en modo sombra, las trazas en Langfuse y los evals.
- El cuidado básico de cada mascota, como ya fijaba el [ADR 0014](0014-game-first-care-is-v1-and-the-ai-merges.md).
- Detalles pequeños, como las rachas de pareja en casa (TWO-89).

Queda fuera:

- El vínculo de pareja: recados, regalos, visitas, quiz, diario y álbum.
- La tienda y la economía.
- La progresión: niveles, experiencia y logros.
- Los minijuegos.
- La ropa y los accesorios.
- Las animaciones reales con los `.glb`: sigue la figura procedural.
- El MCP de administración.

Esta lista sustituye a la que el [ADR 0014](0014-game-first-care-is-v1-and-the-ai-merges.md) dejaba «sin bloquear la v1».

### Fecha

La v1 sale el viernes 4 de diciembre de 2026.

### Avance por capas

- Cada ticket lleva en Linear la etiqueta de cada capa que toca (`IA`, `Front`, `BFF`, `Juego`, `Datos`, `Infra`) y la de su tamaño (`trivial`, `normal`, `complejo`). Las etiquetas ya existen.
- El porcentaje de una capa es el peso de sus tickets cerrados entre el peso de todos los suyos. Un ticket que toca varias capas cuenta entero en cada una. El peso lo da el tamaño: 1, 2 y 4. Los nombres y los pesos están en la tabla `[progress]` de `.claude/team.toml`.
- Cuentan solo los tickets hoja. No cuentan las specs, ni el Buzón de feedback, ni los cancelados.
- Un ticket que queda fuera del alcance se cancela o sale del proyecto v1, para que no cuente.
- El orquestador da el avance por capas en cada actualización del proyecto en Linear y en el informe final.

### Tres tipos más de lo sensible

Además de los cuatro del [ADR 0021](0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md) (1 dinero, 2 credenciales y secretos, 3 permisos, 4 datos reales irreversibles), es sensible:

5. **Tocar producción a mano, fuera del pipeline.**
6. **Aflojar un control:** quitar o rebajar un check, una regla de la puerta o de las ramas para que pase algo que falla, quitar un test sin sustituto o reescribir el historial de `main`. Cambiar o borrar un test con su motivo (código que se elimina, comportamiento que cambia según el ticket), declarado en «Tests existentes cambiados», no es aflojar un control.
7. **Cambiar el alcance que fijó la persona:** lo que entra o queda fuera de la v1 y su fecha, tal como están en este ADR.

Los siete esperan el OK de la persona en el chat, antes de fusionar o de ejecutar nada, y el aviso dice lo mismo que fija el [ADR 0021](0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md): qué cambia, por qué, qué riesgo tiene y cómo se deshace.

Sobre los datos reales: leer producción, datos reales incluidos, no necesita OK. Copiarlos al repositorio, a Linear o a un log no se hace nunca, con OK o sin él. Los tests, los fixtures, los ejemplos y los casos de evals usan la pareja inventada. Borrar algo fuera del repositorio sigue pidiendo el OK de la persona, como antes.

### El flujo del equipo

La tarea del CEO, los tickets, los developers, la revisión, la fusión y el informe viven en la skill `orchestrate` del plugin del equipo. Este ADR no los repite.

## Qué cambia del ADR 0014

- «Qué es la v1»: la lista «Después, por este orden y sin bloquear la v1» (conversación con IA, vínculo de pareja y extras) deja de valer. Manda el alcance de arriba: la IA entra y es parte de la v1, y el vínculo de pareja y los extras que nombra quedan fuera. El resto de ese apartado no cambia: el mínimo del cuidado, bonita y jugable, y los GLB y fondos de relleno.

## Qué cambia del ADR 0021

- «La regla»: lo sensible deja de ser «exactamente» cuatro tipos y pasa a siete. Los tres nuevos están arriba.
- En «Lo que cambia», «Del ADR 0014», primer punto, el [ADR 0021](0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md) decía: «Quitar o relajar un check de CI ya no espera a nadie: lo vigilan la puerta y la revisión del orquestador.» Ahora aflojar un control es sensible (tipo 6) y espera el OK de la persona en el chat. Aflojar es quitar o rebajar un check, una regla de la puerta o de las ramas para que pase algo que falla, quitar un test sin sustituto o reescribir el historial de `main`. Cambiar o borrar un test con su motivo, como código que se elimina o un comportamiento que cambia según el ticket, declarado en «Tests existentes cambiados», no es aflojar un control.
- En el mismo apartado, tercer punto, el [ADR 0021](0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md) decía: «Se queda aparte lo que ya no es un PR: borrar algo fuera del repositorio, tocar producción fuera del pipeline y usar datos reales de la persona.» Ahora tocar producción a mano, fuera del pipeline, es el tipo 5 de lo sensible. Usar datos reales ya no pide permiso para leer producción, datos reales incluidos. Copiar datos reales al repositorio, a Linear, a un log o a un caso de evals no se hace nunca. Borrar algo fuera del repositorio sigue pidiendo el OK de la persona.
- El resto del ADR 0021 no cambia: la puerta, las marcas, la fusión del orquestador y que ningún PR espera una aprobación en GitHub.

## Riesgos que la persona asume

- **El aviso sigue siendo una instrucción, no un bloqueo**, como en el [ADR 0021](0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md). Ningún check calcula los tipos 5, 6 y 7: los reconoce quien lee el diff o la orden. Para el tipo 6, las marcas «control» y «delicado» siguen siendo la señal de que un cambio toca un control.
- **El avance por capas depende de las etiquetas.** Un ticket sin etiqueta de capa o de tamaño no cuenta en ninguna medida. Si el orquestador no las pone, el porcentaje miente.

## Cómo se deshace

- El alcance y la fecha: la persona los cambia en un ADR nuevo. Es un cambio del tipo 7.
- El avance por capas: se quita la tabla `[progress]` de `.claude/team.toml` y las etiquetas de capa de los tickets.
- Volver a cuatro tipos de lo sensible: un ADR nuevo que cambie «La regla» del [ADR 0021](0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md), y `docs/agents/issue-tracker.md` que la enlaza.

## Consecuencias

- Los ADR, `docs/agents/issue-tracker.md` y `.claude/team.toml` dicen lo mismo: las capas, los tamaños, los pesos y los siete tipos.
- `CODING_STANDARDS.md` gana la norma de los datos reales: el repositorio es público y su historial no se limpia, así que un dato real que entra en él no sale.
- La skill `orchestrate` del plugin del equipo y las instrucciones personales de la persona viven fuera de este repositorio y se actualizan aparte.
