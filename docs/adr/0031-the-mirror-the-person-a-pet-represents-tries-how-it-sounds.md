# 0031. El espejo: la persona a la que representa una mascota prueba cómo suena

- Estado: aceptada
- Fecha: 2026-12-03
- Completa el [ADR 0009](0009-engine-writes-as-authenticated.md) (el turno con el token de quien habla), el [ADR 0016](0016-proposed-actions-are-buttons-the-caretaker-taps.md) (los botones), el [ADR 0018](0018-the-turns-ficha-through-a-scoped-security-definer-function.md) (la ficha del turno), el [ADR 0028](0028-the-turn-by-events-the-guard-before-showing-and-a-turn-that-outlives-its-reader.md) (el turno por eventos) y el [ADR 0029](0029-the-buttons-of-the-last-answer-live-in-the-history-judged-against-the-pet-now.md) (los botones en el historial). Ticket TWO-70

## Contexto

La mascota de Alice es una caricatura de Alice que cuida Bruno. Hasta ahora solo Bruno podía hablar con ella, y Alice no tenía forma de comprobar si, con la ficha que ha escrito, la mascota suena a ella. La base ya lo tenía previsto: `conversations.mode` (`normal` o `mirror`), `feedback.source` (`chat` o `mirror`) y las políticas de RLS que exigen que el modo y el origen coincidan con el lugar de la persona en la mascota. Lo que faltaba era el caso de uso, la API y la hoja.

## Decisión

- **El modo lo decide el servidor, por la relación.** `chat_mode(people, user)` da `normal` al cuidador y `mirror` a la persona representada, y `None` a cualquier otra, que recibe el mismo 404 de siempre. El cliente no manda ningún parámetro de modo: `POST /api/pets/{pet_id}/turns`, `GET /api/pets/{pet_id}/messages` y `POST /api/messages/{id}/feedback` se comportan según quién llama. Una persona es cuidadora de una mascota y espejo de la otra, y cada una tiene su historial. El contrato de la API no cambia: `TurnOut.mode` ya existía y ahora puede valer `mirror`.
- **En el espejo no se escribe nada del juego.** La mascota no propone botones: se descartan sin evaluarlos, `proposed_actions` y `dropped_actions` quedan vacíos y no se toca el motor, ni eventos, ni necesidades. No se encola `TurnRecorded`, así que no se resume ni se extraen memorias (el barrido del worker ya ignoraba las conversaciones `mirror`). El historial del espejo nunca trae botones, ni aunque la fila guardada tuviera alguno. Se mantiene el cerrojo de la mascota (`pets.lock`), que serializa duplicados y no escribe nada.
- **La ficha se lee con las consultas normales bajo RLS**, no con `persona_traits_for_turn` ni `style_samples_for_turn` (ADR 0018). Bajo RLS la persona representada lee sus rasgos, los temas sensibles que escribió ella (solo ella puede escribirlos: `sensitive` va siempre con `self`), lo que su pareja escribió de ella y sus propias muestras: es lo que sabe de sí. Es exactamente lo que lee el cuidador por `persona_traits_for_turn` y `style_samples_for_turn`, así que la ficha renderizada sale igual, byte a byte. Cada turno renderiza la ficha de ese momento, así que editar un rasgo y volver a preguntar usa la versión nueva. No se abre ningún permiso ni migración nuevos.
- **La versión de la ficha se reutiliza o queda nula.** Solo el cuidador inserta en `persona_versions`. En el espejo, `PersonaVersionRepository.find` mira, sin escribir, si el cuidador ya generó una versión con el mismo hash y la enlaza; si no, `persona_version_id` queda nulo. El hash es del texto renderizado, así que coincide con el del cuidador siempre que este haya chateado con esa misma ficha, y no antes.
- **La hoja es la misma.** «Prueba cómo suenas», en «Cómo soy yo», abre `ChatSheet` con la mascota de la persona y `mirror`: cambian los textos (la mascota se llama «tu mascota», porque la ficha no trae su nombre), no hay botones de propuesta ni reacción sobre la escena y cada respuesta lleva «eso no lo diría yo» y «suena a mí». La ficha compone la hoja desde `app`, como compone «Tus gustos»: una feature no importa otra.
- **Quién habla.** En el espejo la persona hace de su pareja: el prompt no cambia y la mascota oye «te habla <pareja>», que es con quien suena de verdad. Es una decisión de producto reversible (el texto de ayuda de la Ficha lo dice así) y se anota en el PR.
- **Las marcas.** Cada respuesta del espejo lleva «Eso no lo diría yo» (`not_me`) y «Suena a mí» (`love_it`), las dos con `source = 'mirror'`. Es una decisión de producto reversible (el texto de ayuda de la Ficha lo dice así) y se anota en el PR.
- **Las marcas.** Cada respuesta del espejo lleva «Eso no lo diría yo» (`not_me`) y «Suena a mí» (`love_it`), las dos con `source = 'mirror'`.

## Alternativas descartadas

- **Un parámetro `mode` en la petición**: el cliente decidiría lo que la base ya decide por la relación, y habría que defenderse de un valor falso.
- **Una pantalla de chat nueva**: duplica la hoja con su historial, sus marcas y su teclado.
- **Una política `insert` en `persona_versions` para la persona representada**: daría reproducibilidad a los evals del espejo, pero es un permiso nuevo sobre datos de la pareja (podría envenenar el texto guardado para un hash) y no se justifica todavía. Si los evals de espejo lo piden, se abre otro ticket y se pide el OK del dueño.
- **Abrir `persona_traits_for_turn` a la persona representada**: no hace falta, porque ya ve todo lo que entra en su ficha (lo suyo, lo que su pareja escribió de ella y sus muestras), y abrir una función `security definer` más es superficie nueva sin ganar nada.

## Consecuencias

- Una respuesta del espejo sobre una ficha recién editada, que el cuidador aún no ha usado, no queda ligada a una versión: el dataset de evals con `source = 'mirror'` pierde reproducibilidad en esos casos hasta que el cuidador chatee con esa ficha.
- La ficha del espejo es la misma que oye el cuidador. Lo que cambia es la persona que habla: en el espejo hace de su pareja.
- El espejo gasta voz como el chat normal, pero no cuenta en ningún tope de uso mientras no exista (TWO-66).
- La RLS decide si quien llama es cuidador, representado o nada; que la pareja no lea nada del espejo de la otra persona lo cubren los tests de RLS, del caso de uso y de la API, incluido un token que mezcla el `sub` de una pareja con el `couple_id` de otra.
