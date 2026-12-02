# 0029. Los botones de la última respuesta viven en el historial, juzgados contra la mascota de ahora

- Estado: aceptada
- Fecha: 2026-12-02
- Completa el [ADR 0016](0016-proposed-actions-are-buttons-the-caretaker-taps.md) (los botones y el criterio 5) y el [ADR 0028](0028-the-turn-by-events-the-guard-before-showing-and-a-turn-that-outlives-its-reader.md) (el turno recuperado por su clave). Ticket TWO-125

## Contexto

La mascota propone en el chat («Darle tortilla», «Jugar: pelota») y los botones salían del turno que acababa de llegar, guardados solo mientras la hoja seguía abierta. Cerrar el chat sin tocarlos y volver a abrirlo los perdía: el historial no traía `proposed_actions`. Un turno recuperado por su `client_message_id` tampoco los traía. Los botones ya se guardan en `messages.proposed_actions` desde TWO-67, así que lo que falta es devolverlos.

## Decisión

- **Viven en el servidor, en el historial.** `GET /api/pets/{pet_id}/messages` pone `proposed_actions` en cada mensaje, y solo la última respuesta de la mascota los trae, si es el último mensaje de la conversación y la página es la más nueva. Un botón es `{action, item_key, done}`. Las respuestas anteriores, las páginas antiguas y los mensajes de la persona traen la lista vacía.
- **Se juzgan con la mascota de ahora.** El caso de uso `list_messages` repite en seco el criterio 5 contra la mascota tal como está (`reopened_buttons`, en el dominio, con las mismas reglas que `vet_proposals`): una mascota dormida, una necesidad llena o las caricias de la hora agotadas quitan el botón. Entre el turno y el nuevo estado el botón puede dejar de tener sentido, y la hoja no lo enseña.
- **Un botón ya usado sale como «hecho».** Es el que tiene un cuidado del cuidador de la misma acción y objeto en `pet_events` (origen `ui`) posterior a la respuesta, y sale aunque el motor ya lo rechazara por haber cumplido su efecto (la necesidad que llenó está llena). El historial no guarda qué botón tocó cada vez: el cuidado es el rastro, y vale igual si el cuidador dio de comer desde la habitación.
- **La hoja lo lee del historial siempre.** Los botones de la hoja salen de la última respuesta del historial, que se vuelve a leer al acabar cada turno (también el recuperado por su clave, que sigue sin traer botones propios), al abrir la hoja y tras un cuidado aplicado desde un botón. Así hay una sola fuente. Los botones desaparecen cuando se envía el siguiente mensaje.

## Alternativas descartadas

- **Guardarlos en el cliente durante la visita**: no sobrevive a recargar ni a cambiar de dispositivo, y es estado del juego que manda el motor. `localStorage` queda descartado por lo mismo.
- **Poner los botones en la respuesta del mensaje recuperado por su clave**: el historial ya se lee justo después, y un camino menos que juzgar.
- **Una columna que marque el botón usado**: el cuidado ya es el registro, y el toque pasa por la ruta de cuidado, que no conoce el mensaje.

## Consecuencias

- El contrato de la API cambia: `MessageOut.proposed_actions`, siempre presente. El front regenera sus tipos.
- La lectura de la página más nueva cuesta dos consultas más (los cuidados desde la respuesta y las caricias de la hora) solo cuando la última respuesta ofreció botones.
- Un botón que se vio en una lectura puede cambiar en la siguiente: de ofrecido a «hecho», o a desaparecer. Entre el turno y el toque el estado puede cambiar igualmente, y el motor decide al tocar (ADR 0016).
- Una hoja ya abierta con la lectura anterior en caché enseña un instante los botones de esa lectura hasta que llega la nueva; el motor decide al tocar.
