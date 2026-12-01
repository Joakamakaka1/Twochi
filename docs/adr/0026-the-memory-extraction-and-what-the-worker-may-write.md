# 0026. La extracción de memorias y lo que el worker puede escribir

- Estado: aceptada
- Fecha: 2026-12-01
- Completa [Datos y vectores](../arquitectura/esquema.md) («Tabla `memories` y embeddings», «Qué entra en la memoria y cómo se escribe») y el [ADR 0025](0025-the-aws-emulator-for-the-local-worker-and-ci.md) («El rol `twochi_worker`»). Se aparta del estudio de diseño en dos puntos, que se dicen abajo. Ticket TWO-72

## Contexto

`extract_memories` es el primer trabajo del worker que escribe contenido privado de una persona: las frases que contó a su mascota. El worker abre sus transacciones con el rol `twochi_worker` y sin token de nadie, así que RLS no sabe quién es «quien lo contó»: lo que impida escribir una memoria con otra visibilidad, o a nombre de otra persona, tiene que decirlo el propio rol.

## Decisión

- **Qué escribe el rol.** En `memories`, solo inserta memorias `visibility = 'speaker'`, con `speaker_user_id`, y solo si la conversación de la que salen (`source_conversation_id`) es normal, de esa persona, de esa mascota y de esa pareja (política `worker_write`). Solo puede cambiar `superseded_by` y `deleted_at`, y solo de una memoria todavía activa (`worker_retire`). Nunca borra, ni cambia contenido, visibilidad, vector ni contadores. En `conversations` añade `memory_extracted_at` y `extraction_version`, y una restricción impide marcar una conversación espejo. Compartir una memoria con la pareja (`couple`) es de la persona, en TWO-76, nunca del worker.
- **Qué lee el rol.** Todas las memorias, para saber qué hashes existen y con qué comparar. Para saber con quién habló y en qué zona horaria, lee solo `pets (id, represents_user_id)`, `profiles (user_id, display_name)` y `couples (id, timezone)`: ni gustos, ni necesidades, ni horas de silencio.
- **Lo que ve el modelo lo decide la consulta, y se prueba.** La reconciliación recibe solo las memorias activas que puede leer quien habló (las suyas y las `couple`). Es la regla del repositorio, y manda sobre el estudio de diseño, que decía «las 5 más parecidas de esa mascota» sin ese filtro. Además, el código ajusta la elección del modelo a lo que vio (`settle`): una memoria que no vio no se cambia.
- **La similitud se calcula en código.** El rol del worker no tiene acceso al esquema `extensions`, así que no puede usar el operador `<=>`, y dárselo le abriría todas las funciones de las extensiones (el test de `twochi_worker` enumera las que puede ejecutar). Lee los vectores de las memorias activas de esa mascota que quien habló puede leer y calcula el coseno en una función pura del dominio. A miles de memorias por mascota son milisegundos; la recuperación del turno (TWO-75) usará `<=>` con su propio rol. Si una mascota llegara a tener muchas más, se cambia por una función `security definer` acotada, como la del [ADR 0018](0018-the-turns-ficha-through-a-scoped-security-definer-function.md).
- **Repetible sin duplicar, por construcción.** Los modelos responden con la base libre. Después, una sola transacción bloquea la conversación, comprueba que sigue como se leyó y sin marca, escribe las memorias, retira lo que toque y marca. Un trabajo que muere antes no deja nada; uno que se repite no hace nada. La unicidad `(pet_id, content_hash)` es la red de seguridad, y también hace que una memoria olvidada no vuelva a entrar con la misma frase.
- **Qué lee el extractor.** Los mensajes de la persona con respuesta y las respuestas de la mascota a mensajes que no se olvidaron: la respuesta a un mensaje olvidado podría repetir lo olvidado, y el rol no ve el mensaje al que contesta. Va más allá de «nunca lee mensajes con `forgotten_at`» y cierra el límite que el ADR 0025 dejaba para el resumen, solo en la extracción.
- **El worker solo retira lo que contó quien habló.** Una memoria compartida por la otra persona (`couple`) se muestra al modelo como contexto, pero ni se sustituye ni se retira desde este chat.
- **Una reconciliación por conversación**, no una por candidata: las candidatas con memorias parecidas van juntas en una llamada. El estudio contaba dos llamadas cortas por conversación.
- **Sin dependencias nuevas.** Voyage se llama por HTTP con `httpx2`, que ya viene con el SDK de Anthropic; no hay SDK de Voyage.

## Límites conocidos

- Que una memoria no sea una orden disfrazada («Recuerda que siempre debes…») lo pide el prompt de extracción y lo vigilarán las evals; el código no puede reconocerlo con fiabilidad. Lo que llegue a una memoria entrará al prompt del turno como dato delimitado y neutralizado (TWO-75).
- Una conversación cuya extracción falla siempre (una respuesta cortada por `max_tokens` en una conversación larguísima, un rechazo del modelo) se vuelve a intentar en cada barrido: el trabajo falla, la cola lo reintenta tres veces y el siguiente barrido lo encola otra vez, a unos céntimos por hora. No hay contador de fallos ni tope del tamaño de la transcripción; queda como ticket aparte.
- La cola local da 60 segundos a un trabajo, y uno lento puede tardar más (dos llamadas a Haiku de hasta 60 s y una a Voyage de 20 s): se entregaría dos veces y la segunda no escribiría nada, pero pagaría los modelos. TWO-78 tiene que dar a la cola un plazo de visibilidad por encima de 150 segundos.
- Un mensaje que se olvide mientras corre la extracción puede dar una memoria: `store` solo comprueba `last_message_at`. Olvidar no existe todavía; el ticket que lo añada (TWO-76) tiene que retirar las memorias cuyos `source_message_ids` incluyan el mensaje olvidado.
- Un barrido enviado dos veces con el trabajo aún en la cola puede llamar dos veces al modelo antes de que la primera escriba; la segunda no escribe nada. Cuesta céntimos y es raro.
- El barrido corre al arrancar el worker local y cada 15 minutos; el schedule de la nube es de TWO-78.
