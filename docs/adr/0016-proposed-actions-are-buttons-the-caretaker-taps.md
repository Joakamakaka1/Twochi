# 0016. Las acciones propuestas son botones que toca el cuidador; el motor nunca las aplica en el turno

- Estado: aceptada
- Fecha: 2026-11-28
- Se aparta de la pestaña principal («Conversación con IA» y «Motor de juego», punto 3) y del boceto de `take_turn` en [Arquitectura y convenciones](../arquitectura/arquitectura-y-convenciones.md#un-caso-de-uso-de-principio-a-fin). Decidido en el grilling de la spec TWO-60

## Contexto

La pestaña principal decía que, cuando la mascota propone algo en el chat («vamos a dormir»), «el motor la aplica» y que «el LLM propone, el motor dispone». El boceto de `take_turn` lo seguía: en su tercera transacción, `apply_proposals` aplicaba las propuestas del turno y guardaba la mascota.

Con el cuidado ya construido, ese camino tiene tres problemas:

- El chat se convierte en un atajo del cuidado. Basta con pedirle a la mascota que coma, se bañe y se duerma para cuidarla sin tocar la habitación.
- El modelo cambia el estado del juego. Aunque el motor valide, quien decide qué acción se intenta y cuándo es el modelo, y una inyección en el mensaje podría elegir por el cuidador.
- Habría dos caminos de escritura del cuidado: la ruta de cuidado, con su clave de idempotencia y sus rechazos, y el turno, con los suyos.

## Decisión

- Una acción propuesta es un botón («Darle tortilla», «A dormir») que llega con la respuesta de la mascota. Si el cuidador lo toca, el front llama a la ruta de cuidado de siempre, `POST /api/pets/{pet_id}/care-actions`, con una clave de idempotencia nueva que reutiliza en los reintentos.
- El turno nunca aplica una propuesta. `take_turn` no guarda la mascota ni escribe eventos de cuidado.
- El motor sigue validando en seco: pregunta si aceptaría cada propuesta ahora, sin aplicarla, y solo salen como botón las que aceptaría (criterio 5), como mucho dos.
- En el modo espejo no sale ningún botón: nadie cuida a su propia mascota.

## Alternativas descartadas

- Aplicar la propuesta en el turno, como decía la pestaña principal: tiene los tres problemas del contexto.
- Aplicarla en el turno con una confirmación previa del cuidador: añade un estado pendiente en el turno para lo que el botón ya resuelve con la ruta existente.

## Consecuencias

- Hay un solo camino de escritura del cuidado, con una sola idempotencia, unos solos rechazos y una sola animación de la reacción.
- Entre el turno y el toque, el estado puede cambiar: un botón que el motor aceptaba puede dar un rechazo al tocarlo. Es el mismo rechazo que en la habitación, y la mascota lo anima.
- El modelo nunca cambia el estado de la mascota: la garantía la da el código del turno, que no escribe estado, y no una frase del prompt.
- La pestaña principal de twochi-docs se corrige en el mismo ticket (TWO-62), y el boceto de `take_turn` de Arquitectura y convenciones se lee con este ADR: su `apply_proposals` es ahora la validación en seco.
