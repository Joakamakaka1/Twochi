# 0027. El turno por eventos: la guarda antes de mostrar, un turno que sobrevive a quien lo lee y la espera del cliente

- Estado: aceptada
- Fecha: 2026-12-02
- Completa el [ADR 0022](0022-the-real-voice-regenerates-on-the-guard-and-reads-traits-as-data.md) («pasar la guarda antes de emitir nada por SSE (TWO-71)») y el boceto de `take_turn` de [Arquitectura y convenciones](../arquitectura/arquitectura-y-convenciones.md#un-caso-de-uso-de-principio-a-fin). Se aparta de la spec TWO-60 en dos puntos que se dicen abajo. Ticket TWO-71

## Contexto

La respuesta de la mascota llega por partes: primero su emoción y su clip, y luego el texto según se escribe. El JSON sigue siendo el contrato base (`POST /api/pets/{pet_id}/turns`) y el SSE es una forma más de pedirlo, con `Accept: text/event-stream`. Al montarlo salen cuatro problemas que el JSON no tenía.

- **Lo que se muestra ya no se puede retirar.** Con el turno entero, el código descarta antes de que nadie lea nada una respuesta que dice un tema que la mascota evita o recita una muestra de estilo (ADR 0018 y 0022). Por partes, el cuidador lo habría leído ya.
- **Pydantic AI no da parciales de este esquema.** Su validación parcial exige todos los campos del objeto, y el turno los pide todos (`emotion`, `animation`, `text`, `proposed_actions`): hasta el final no devolvería nada. `NativeOutput` no es negociable (el esquema va por `output_config`, no por una tool).
- **Quien lee puede irse.** Una pantalla que se bloquea, un túnel o una red mala cortan la conexión a mitad. Si el turno muriera con ella, la mascota habría respondido (y costado) sin que el cuidador pudiera leerla.
- **Tras la primera línea de la respuesta ya no hay 500.** Un 404, un 409 o un 503 tienen que salir antes de abrir el flujo.

## Decisión

- **La guarda se pasa antes de mostrar.** El caso de uso (`stream_turn`) recibe el texto acumulado de la voz y, antes de dar nada al cuidador, lo corta en palabras enteras (`shown_text`: la última puede seguir creciendo, y puede ser el comienzo de un tema) y le aplica los mismos criterios de código que al turno entero, menos «vacío» (`partial_faults`). Si salta uno, para la voz y lo mostrado se sustituye por la frase fija (`reemplazo`); un tema evitado da la misma frase que un fallo, sin pista. La comprobación del turno entero (`turn_faults`) sigue después como última barrera, así que un tema que sea la última palabra tampoco pasa.
- **Por SSE, la voz no regenera ante la guarda.** El ADR 0022 hacía la segunda llamada si saltaba la guarda. Con texto ya mostrado no se puede regenerar sin que el cuidador lea dos respuestas, así que el adaptador solo hace la segunda llamada mientras no haya dado ningún texto (un 429 o un 529 al abrir, un truncado sin palabras). Pasado ese punto, un fallo es el de la voz y el caso de uso lo sustituye por la frase fija. La regeneración sigue en el turno en JSON. Se aparta de la spec en que «las dos llamadas dentro del plazo» ya no valen una vez que hay texto.
- **El parcial se lee con un lector tolerante, y solo el objeto final se valida.** `partial_turn` lee el JSON a medias (`pydantic_core.from_json` con `allow_partial='trailing-strings'`): la emoción y el clip salen cuando ambos valores están enteros, y el texto, tal como va. Esto se aparta de la spec («los validadores de salida miran el parcial»): el motor valida el objeto final, como decía, y el parcial no pasa por Pydantic AI. Una emoción o un clip entero no puede ser el comienzo de otro, y lo comprueba un test del motor; si un valor nuevo lo rompiera, el test falla.
- **El primer evento es la conexión abierta, y el latido es un comentario.** Salen `: open` al abrir y `: ping` cada 10 s (configurable en `create_app`) mientras no pasa nada. Son comentarios SSE: ningún lector los toma por un evento, y mantienen viva la conexión ante CloudFront o un proxy. Los eventos con nombre son `estado`, `texto`, `fin` y `reemplazo`, y `fin` y `reemplazo` llevan el turno en JSON, el mismo de la ruta sin SSE.
- **El turno corre solo y sobrevive a quien lo lee.** El cuerpo de la respuesta lee los eventos de una cola que llena una tarea propia. Si el cliente se va, la tarea sigue, guarda el mensaje y encola `TurnRecorded`, y el cliente lo pide por su `client_message_id`. El primer paso del caso de uso (reservar el mensaje, mirar a quién se habla, leer la ficha) corre antes de abrir el flujo, así que el 404, el 409 y el 422 son los mismos problemas de siempre.
- **Nada es definitivo hasta `fin`.** El mensaje guardado, las métricas, la versión de la ficha y las propuestas salen del objeto completo, en la misma tercera transacción que el turno en JSON (`take_turn` y `stream_turn` comparten `_settle`). Un fallo a mitad no guarda el turno como bueno: el mensaje queda fallido y la frase fija es la respuesta de la mascota. Una tercera transacción que falla es también un `reemplazo`, no un 500: el mensaje sigue pendiente hasta que su reintento lo dé por perdido.
- **El cliente espera por eventos, no por un plazo único.** `fetch` con `ReadableStream` (un POST con cabeceras propias no puede ser un `EventSource`). La espera total sigue en 30 s (el turno tiene 25), y entre dos lecturas hay un silencio máximo de 15 s: más que eso con un latido cada 10 s es una conexión rota. Cualquier byte, un latido incluido, cuenta como vida. Si la conexión se corta, calla demasiado o termina sin `fin`, el cliente pide el mensaje por su clave (`GET /api/pets/{pet_id}/messages/{client_message_id}`) hasta unos 25 s, con esperas de 1 a 5 s: si el mensaje no existe es una conexión perdida y se reenvía con la misma clave, y si la mascota no ha contestado al final es el servidor lento. Los 409 de un reenvío siguen esperando como antes (TWO-110). Lo recuperado así no trae botones: la historia no los guarda (TWO-125).
- **Sin dependencias nuevas.** FastAPI ya trae `EventSourceResponse` y el formato de las tramas (`fastapi.sse`); la ruta devuelve esa respuesta con su propio cuerpo, y el latido propio de FastAPI (15 s, privado) no se usa.
- **El contrato.** El OpenAPI dice en la respuesta 200 que, con `Accept: text/event-stream`, hay un flujo de eventos, y describe cuáles. Los tipos de los eventos `estado` y `texto` no están en el OpenAPI (el generador solo incluye los esquemas que cuelgan de un modelo de respuesta): el cliente los escribe a mano y desconfía de lo que lee (`readTurnEvent` descarta lo desconocido o mal formado), de modo que un evento malo nunca rompe el turno.

## Alternativas descartadas

- **Mostrar el parcial y confiar en que el turno entero lo corrija**: el cuidador ya habría leído el tema.
- **Regenerar tras mostrar**: dos respuestas distintas en la pantalla de quien lee, y el doble de coste.
- **Retener todo el texto hasta el final**: es el turno en JSON con otro formato; pierde lo que el ticket quiere.
- **Un validador de salida de Pydantic AI para el parcial**: el esquema exige todos los campos y no devuelve nada hasta el final.
- **El turno ligado a la conexión**: una red que se corta a la mitad pierde una respuesta ya pagada.
- **`EventSource`**: no envía cuerpo ni cabeceras propias.

## Consecuencias

- Un tema evitado, una muestra recitada o un texto fuera de criterio se corta como mucho una palabra antes de verse, nunca después. Lo que la guarda no vea (deletreos, paráfrasis) sigue en las reglas del prompt y las evals, como dice el ADR 0022.
- Un turno por SSE que falla a mitad cuesta lo ya generado y no da una segunda oportunidad.
- Un cliente que se va deja el turno corriendo hasta su plazo de 25 s. Cada turno sigue contando para los topes (TWO-66).
- La comprobación a través de CloudFront (que no corte el flujo ni lo agrupe) va en el ticket de despliegue.
- Los botones que sobreviven a cerrar el chat o a recuperar un turno son TWO-125.
