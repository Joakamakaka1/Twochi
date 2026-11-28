# 0017. Las escrituras que fijan un valor no llevan clave de idempotencia

- Estado: aceptada
- Fecha: 2026-11-28
- Completa Arquitectura y convenciones («API», la línea de idempotencia) y Datos y vectores («Principios del esquema»). Generaliza la exención que el [ADR 0015](0015-tastes-hidden-by-the-api-not-by-rls.md) hizo para el `PUT` de gustos

## Contexto

La convención dice que toda escritura lleva su clave (`client_message_id`, `idempotency_key`), para que reintentar devuelva la respuesta original y no duplique nada. El ADR 0015 ya sacó de esa regla `PUT /api/tastes/me/{item_key}`: fija una afinidad, así que repetirlo deja lo mismo.

La Ficha (TWO-62) trae tres escrituras más del mismo tipo: `PATCH /api/persona-traits/{id}` cambia el texto o fija `is_active`, y `DELETE /api/persona-traits/{id}` marca `deleted_at`. La revisión las señaló porque no llevan clave. Hacía falta decidir si cada caso así pide su propia excepción o si la regla distingue dos clases de escritura.

## Decisión

- Una escritura que fija un valor absoluto no lleva clave de idempotencia: un `PUT` que fija un recurso, un `PATCH` que fija un campo a un valor dado y un `DELETE` lógico que marca un recurso como borrado. Repetirla deja el mismo estado, y la respuesta describe ese estado.
- Una escritura que crea algo o aplica una acción sí la lleva: un `POST` que añade una fila (un rasgo, un mensaje) o que aplica un cuidado. Repetirla sin clave crearía un duplicado o aplicaría la acción otra vez.
- Un `DELETE` repetido de quien borró responde lo mismo que el primero (`204`). Por eso el autor sigue leyendo su fila borrada.
- Esta regla sustituye a la exención del ADR 0015, que pasa a ser un caso de ella.

## Alternativas descartadas

- Una clave en cada `PATCH` y `DELETE`: añade una columna y una comprobación para protegerse de un duplicado que no puede ocurrir.
- Un ADR por cada ruta que fija un valor: repite el mismo razonamiento cada vez y deja la regla general sin escribir.

## Consecuencias

- Dos peticiones distintas que fijan el mismo campo no se distinguen de un reintento: gana la última, como en cualquier `PUT`. Si un caso necesita ver los conflictos, lleva su propia versión del recurso, no una clave.
- Un reintento de un `PATCH` que llega después de otro cambio deshace ese cambio. Con dos personas y escrituras de un solo campo, se acepta.
- Quien añade una ruta clasifica su escritura con esta regla. Si crea algo o aplica una acción, lleva clave.
