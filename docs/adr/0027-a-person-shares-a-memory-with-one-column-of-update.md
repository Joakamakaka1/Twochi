# 0027. Una persona comparte una memoria con una sola columna de `update`

- Estado: aceptada
- Fecha: 2026-12-02
- Completa [Datos y vectores](../arquitectura/esquema.md) («Privacidad entre los dos: políticas por persona»), el [ADR 0009](0009-engine-writes-as-authenticated.md) y el [ADR 0026](0026-the-memory-extraction-and-what-the-worker-may-write.md), que dejaba «compartir» para este ticket. Ticket TWO-76

## Contexto

Lo que una persona le cuenta a la mascota es privado (`visibility = 'speaker'`) y solo ella lo lee. La pantalla Recuerdos le deja pasarlo a `couple`, para que su pareja lo lea y salga algún día en el diario y las visitas, y volver atrás. Hasta ahora ningún token escribía en `memories`: la escribía el worker, y la persona solo la leía.

La API actúa con el token de la persona (ADR 0009), así que quien comparte es el rol `authenticated` y es RLS la que decide. Un rol de servicio que escribiera por la persona, o una función `security definer`, se saltaría justo la regla que importa: quién puede cambiar el contenido más privado de la pareja.

## Decisión

- `authenticated` recibe `update (visibility)` en `memories`, y nada más: ni otra columna, ni `insert` ni `delete`. Un token no puede cambiar lo que dice una memoria, quién la contó, su vector ni retirarla.
- La política `speaker_share` (permisiva, `for update to authenticated`) exige, en lo que se lee y en lo que queda escrito, que la memoria sea de la pareja del token, que la haya contado quien llama y que siga activa (sin `superseded_by` ni `deleted_at`). Se suma a las restrictivas que ya había, `second_factor` (aal2) y `speaker_read`.
- Los valores posibles los sigue limitando el `check` de la columna: `speaker` o `couple`.
- Compartir lo que ya está compartido (o dejar de compartir lo privado) no cambia nada y no falla.
- La API responde 404 `not_found` a quien no puede cambiarla, sea porque no existe, está retirada, la contó su pareja o es de otra pareja: no distingue unos casos de otros. Una memoria `couple` de la pareja se ve, pero tampoco es de quien la lee para cambiarla.
- El caso de uso aplica la misma regla en el dominio (`may_change_visibility`) antes de escribir, y la consulta repite la condición. La política es la red; el código dice lo mismo para dar su 404.
- «Olvida esto» (`deleted_at`) y la purga a los 30 días son de TWO-124 ([ADR 0030](0030-forgetting-a-memory-its-messages-the-summary-and-the-purge-at-30-days.md)): añade su columna a este permiso con su propia política, `speaker_forget`.

## Alternativas descartadas

- Una función `security definer` que cambie la visibilidad: se salta RLS en la escritura, que es donde más importa, y añade una función con privilegios en la zona más delicada.
- Que la escriba el worker a petición de la API: el rol del worker no actúa por una persona (ADR 0026) y haría falta otra cola solo para un `update` de una columna.
- Dar `update` de la fila entera y limitar con políticas: una política no limita columnas; el permiso por columna sí.

## Consecuencias

- Es un cambio de permisos de `authenticated` sobre contenido privado, zona delicada. Lo cubren los tests de `packages/data/tests/test_rls.py`: dos personas de la misma pareja, dos parejas, una memoria retirada o sustituida, cada columna por separado con su «permission denied», un valor de visibilidad fuera de `speaker` y `couple`, y un token sin segundo factor.
- Cuando otra persona lee una memoria compartida, la lee como lo que su pareja comparte con su mascota, en solo lectura. Dejar de compartir hace que desaparezca de su lista en la siguiente lectura; lo que ya entró en un prompt o en un resumen no se recupera.
- El worker no retira una memoria compartida: `worker_retire` sigue pidiendo `visibility = 'speaker'` (ADR 0026), y compartir es lo primero que la deja fuera. Si la persona corrige después algo que ya compartió, la extracción añade la memoria nueva, privada, y la compartida sigue activa y visible para su pareja hasta que la persona deje de compartirla o la olvide. No se filtra nada, pero tampoco se actualiza solo. Ampliar `worker_retire` a las memorias propias compartidas sería ampliar los permisos del worker: tampoco lo hizo TWO-124 (ADR 0030), que lo deja a mano de quien lo compartió.
- Si `app` se expone algún día en la Data API, esta decisión se revisa con la de 0009.
