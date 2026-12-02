# 0029. Olvidar un recuerdo: la memoria, sus mensajes, el resumen y la purga a los 30 días

- Estado: aceptada
- Fecha: 2026-12-02
- Completa [Datos y vectores](../arquitectura/esquema.md) («Tabla `memories` y embeddings»), el [ADR 0025](0025-the-aws-emulator-for-the-local-worker-and-ci.md) («Límites conocidos»: el resumen rodante), el [ADR 0026](0026-the-memory-extraction-and-what-the-worker-may-write.md) («Límites conocidos»: la carrera con la extracción) y el [ADR 0027](0027-a-person-shares-a-memory-with-one-column-of-update.md), que dejaba «olvidar» y `worker_retire` de las memorias compartidas para este ticket. Ticket TWO-124

## Contexto

«Olvida esto» en Recuerdos le pide a la mascota que deje de saber algo que su persona le contó. Olvidar tiene que cumplirse de verdad: ni la memoria, ni lo que la pareja leía de ella, ni los mensajes de los que salió, ni el resumen de la conversación, ni otra memoria que repita lo mismo pueden seguir vivos ni volver a leerse. Los mensajes, en cambio, **no se borran**: siguen en el historial de quien los escribió, solo dejan de leerlos la extracción, el resumen y el prompt.

## Decisión

### Qué hace olvidar

`DELETE /api/memories/{id}` (204) llama a `forget_memory`, que en **una transacción**, con el token de la persona y bajo RLS:

1. Bloquea la conversación de la que salió la memoria (`source_conversation_id`), como hace la extracción, para que lo que una escribe lo vea la otra.
2. Toma como orígenes los `source_message_ids` de la memoria **y**, de cada uno, la respuesta de la mascota (`reply_to`) y el mensaje al que contesta: la frase de la persona puede estar en la respuesta, y al revés. Solo los de quien llama.
3. Retira (`deleted_at`) la memoria, **las versiones anteriores que sustituyó** (`superseded_by`, hacia atrás: olvidar «le gusta el sushi y el ramen» olvida también «le gusta el sushi») y **todas las demás de la persona que citan alguno de esos mensajes**, activas o ya sustituidas, incluido el episodio de la conversación, que cita todos los mensajes de la persona. Olvidar el episodio es, pues, olvidar toda la conversación. Una memoria sustituida también se retira: lleva el texto olvidado y, sin esto, nunca se purgaría.
4. Marca `forgotten_at` en los mensajes de origen de todas ellas.

Solo la persona que la contó puede olvidarla, y solo mientras está activa. Cualquier otro caso (no existe, sustituida, la contó su pareja, es de otra pareja, token sin segundo factor) es un 404 `not_found` igual para todos. Repetir el `DELETE` de una memoria que esa misma persona ya olvidó responde igual que el primero (204), como pide el [ADR 0017](0017-writes-that-set-a-value-need-no-key.md): quien la olvidó sigue leyendo su fila. El caso de uso aplica la regla en el dominio (`may_forget`); las políticas la repiten.

### La pareja deja de leer lo compartido, también contra la base

Se elige la primera opción de la nota de seguridad de TWO-76 (la memoria pasa a `speaker` al olvidar), pero **garantizada por la tabla**, no por el SQL de quien la escribe: `memories_forgotten_are_private` (`deleted_at is null or visibility = 'speaker'`). Olvidar fija `deleted_at` y `visibility = 'speaker'` en la misma sentencia; ninguna escritura, de un token, del worker o de un administrador, deja una memoria olvidada compartida. La política `speaker_read` ya impide leer lo privado de otra persona, así que la pareja deja de leerla por su token contra la tabla. La otra opción (que las lecturas excluyan lo retirado) no sirve con RLS: la fila nueva de un `update` también tiene que pasar las políticas de lectura, y quien la olvida no podría retirarla.

### Permisos nuevos de `authenticated` (control)

- `memories`: `update (deleted_at)`, además de `visibility` (ADR 0027). La política `speaker_forget` pide, antes, que sea de quien llama, de su pareja y no olvidada, y después, que quede olvidada: sirve para olvidar y para nada más, no deshace un olvido y no comparte nada. Una memoria sustituida cuyo dueño intenta compartirla ahora da un error de RLS en lugar de 0 filas: sigue sin cambiar nada.
- `messages`: `update (forgotten_at)`, además de `status`. Es el permiso nuevo sobre `messages` que **espera el OK del dueño antes de fusionar** (ticket TWO-124). La política `speaker_update` pasa a exigir que el mensaje no esté olvidado: la marca es de un solo sentido, y `speaker_only` ya limita a los mensajes propios. Un token puede marcar como olvidado cualquier mensaje suyo, haya o no memoria detrás: solo se esconde de la extracción, el resumen y el prompt lo que es suyo.
- Quien llama puede poner un `deleted_at` cualquiera, también uno antiguo, y adelantar así la purga de **su propia** memoria. No afecta a nadie más.

### El resumen rodante

Se **descarta**, no se marca. Un trigger (`app.stamp_forgotten_message`, `security definer` y `search_path` vacío, solo sobre `forgotten_at` pasando de nulo a no nulo) deja `summary` y `summary_through_message_id` en nulo en la conversación del mensaje y anota `last_forgotten_at`. Así el resumen deja de existir en el mismo instante, también si el mensaje se olvida por otro camino que esta ruta, y el token no necesita escribir ninguna de las dos columnas. El resumen se reconstruye solo, desde los mensajes que quedan, cuando vuelven a pasar de 12 sin cubrir. `summary_through_message_id` (FK sin `on delete`) no estorba: los mensajes nunca se borran.

### La carrera con la extracción y con el resumen

El trigger anota `last_forgotten_at`. La extracción lo lee con la conversación y su escritura, que ya bloquea la fila, solo sigue si es el mismo, como ya hacía con `last_message_at`; el pliegue del resumen, igual. Un mensaje olvidado mientras los modelos trabajan deja ese trabajo sin escribir nada, y el siguiente barrido (o turno) lo repite sin él. El olvido bloquea la misma fila primero, así que o ve la memoria que la extracción acaba de escribir y la retira, o la extracción ve el mensaje olvidado. Cierra el límite que el ADR 0026 dejaba (TWO-124).

### La purga

El barrido (`sweep`) borra de verdad las memorias olvidadas hace **más de 30 días** (`FORGET_GRACE`, regla de dominio; a los 30 justos aún no). El rol `twochi_worker` recibe `delete` sobre `memories` con una política que solo deja borrar las que tienen `deleted_at`: el plazo es del código, no del rol, porque un reloj de la base y el del trabajo no tienen por qué coincidir. `deleted_at` también lo rellena la extracción cuando el modelo descarta una memoria (ADR 0026), así que la purga borra a los 30 días **toda memoria retirada**, la olvidó una persona o la descartó la extracción: nada del diseño pedía conservar las segundas más tiempo. Un worker defectuoso o comprometido podría retirar memorias privadas de alguien (ADR 0026) y purgarlas; ya podía dejarlas inservibles, y ahora no se recuperarían, riesgo que se acepta como el de ese ADR. Una memoria ya sustituida por la que se purga se borra con ella (`superseded_by` pasa a `on delete cascade`): sin esto la clave foránea haría fallar la purga, y soltar el puntero devolvería la versión vieja a la vida como activa.

Tras la purga, una re-extracción no recupera lo olvidado: el mensaje de origen sigue olvidado y ninguna consulta del worker lo ve, así que ninguna candidata puede citarlo.

### Memorias compartidas y `worker_retire`

No se amplía `worker_retire`: sigue sin dejar al worker retirar memorias `couple`. Lo compartido no se actualiza solo cuando la persona corrige algo (lo dice el ADR 0027); lo cambia a mano quien lo compartió, o lo olvida. Ampliarlo daría al worker un poder nuevo sobre lo que la pareja lee, y esto no lo necesita.

Forgetting no bloquea ninguna conversación si la memoria no tiene `source_conversation_id`: sin conversación no hay extracción en vuelo que la compita.

## Alternativas descartadas

- Borrar los mensajes olvidados: pierde el historial de quien los escribió, y no se pidió.
- Que el token escriba `summary`: dejaría escribir contenido a la persona en una columna del worker.
- Un campo «resumen caducado» en la conversación que escribe el token: una carrera con el pliegue en vuelo, y un permiso más sin necesidad.
- Una función `security definer` que haga todo el olvido: se salta RLS donde más importa, como dice el ADR 0027. El trigger solo toca dos columnas de la conversación del mensaje que acaba de olvidarse.

## Consecuencias

- Cambio de permisos de `authenticated` sobre `memories` y `messages` y del rol del worker sobre `memories`: zona delicada y de control. Lo cubren los tests de dos personas y dos parejas (también con un token que mezcla el `sub` de una con el `couple_id` de la otra) en `packages/data/tests/test_rls.py`, `test_worker_role.py`, `packages/application/tests/test_forget_memory.py` y `apps/api/tests/test_app.py`.
- Lo que ya entró en un prompt o en una respuesta antes de olvidar no se recupera. Las copias de seguridad guardan lo olvidado hasta que caduquen a los 30 días ([Datos y vectores](../arquitectura/esquema.md), «Backups»).
- El prompt del turno lee los mensajes con `forgotten_at` nulo (consulta de la capa de datos, `twochi_data.chat`) y un resumen que ya no lleva lo olvidado. Las memorias en el prompt (TWO-75) tendrán que leer solo las no retiradas, por su propio rol.
