# 0034. La purga a los 30 días de lo borrado de la Ficha y la ficha renderizada sustituida por la siguiente

- Estado: aceptada
- Fecha: 2026-12-03
- Completa [Datos y vectores](../arquitectura/esquema.md) («Tablas del núcleo», «Purgar lo borrado de la Ficha»), el [ADR 0018](0018-the-turns-ficha-through-a-scoped-security-definer-function.md) (la ficha renderizada que ningún token lee) y el [ADR 0030](0030-forgetting-a-memory-its-messages-the-summary-and-the-purge-at-30-days.md) (la purga de las memorias, cuyo corte reutiliza). Se aparta del esquema en un punto: `persona_versions` ya no tiene un único registro por contenido. Ticket TWO-81

## Contexto

Los rasgos (`persona_traits`) y las muestras de estilo (`style_samples`) se borran con `deleted_at`, y nada los purgaba: el texto de lo que la persona borró, temas sensibles incluidos, se guardaba para siempre. El dueño fijó el 28 nov el plazo: **30 días** desde el borrado.

`persona_versions.rendered` agrava el problema. Cada cambio de la Ficha crea una fila inmutable con todo el texto de ese día (rasgos, muestras y «Temas que evita»), de modo que un tema o una muestra borrados siguen vivos en todas las versiones antiguas, sin plazo. No llegan a la otra persona (ningún token lee `rendered`), pero rompen el derecho de borrado que promete el plazo.

## Decisión

### Rasgos y muestras: `DELETE` a los 30 días

El barrido (`sweep`, TWO-72) llama a `purge_ficha`, en una transacción propia tras la de las memorias, con el corte de las memorias (`purge_cutoff`: más de 30 días, a los 30 justos aún no). Borra con `DELETE` las filas de `persona_traits` y `style_samples` con `deleted_at` anterior al corte. Tiene que ser un `DELETE`: el trigger de los rasgos rechaza cualquier `UPDATE` sin `auth.uid()`, y el dueño pidió borrado de verdad, no anonimizado. Se borran también los sensibles y los que escribió la pareja, de todas las parejas: el worker trabaja entre parejas, sin ningún token.

### Fichas renderizadas: se borra el texto, no la fila

La versión sustituida hace más de 30 días pierde `rendered` (pasa a nulo) y se anota `rendered_purged_at`; se conservan la fila, el número, `content_hash` y `token_count`. Motivos para no borrar la fila:

- Los mensajes de la mascota la citan (`messages.persona_version_id`, sin `on delete`). Borrar la fila obligaría a dejar esa clave en nulo, lo que pide permisos de escritura nuevos sobre `messages` (zona delicada, fuera de este ticket), y perdería el hash y los tokens de cada turno, que sirven para reproducirlo y costearlo (historia 83).
- El texto es lo único sensible de la fila.

`rendered` pasa a admitir nulo, con `check ((rendered is null) = (rendered_purged_at is not null))`. La marca existe para que el worker no lea nunca el texto: filtra por `rendered_purged_at is null`, no por `rendered is not null`, y así tampoco reescribe cada 15 minutos las que ya limpió.

### Cuándo está sustituida una versión: la última es la que está en uso

«Sustituida hace 30 días» necesita saber cuál es la versión en uso y cuándo dejó de serlo. Con el esquema anterior no se sabía: había una fila por contenido (`unique (pet_id, content_hash)`) y volver a una ficha anterior **reutilizaba la fila vieja**, que quedaba en uso con un número menor que el de la que la había sustituido. Una purga por «tiene una versión posterior de hace 30 días» habría borrado el texto de la ficha que se está usando.

Se elige que **la versión en uso sea siempre la última de la mascota**: se quita la restricción única por contenido, y `resolve` compara el hash con el de la última versión; si es el mismo la reutiliza, y si no (también si es el de una anterior), crea la siguiente. Una versión queda sustituida el día que nace la siguiente, y la última no tiene siguiente y no se toca nunca. El coste es una fila más cuando alguien deshace un cambio de la Ficha; el turno ya tomaba el bloqueo de la mascota, así que dos turnos no numeran la misma versión. Los mensajes antiguos siguen citando su versión, que ya no es única por contenido pero lo es por número.

Alternativa descartada: calcular la versión en uso como la del último mensaje de la mascota. Falla si cambias la Ficha y aún no hay mensaje, y deja una consulta con más casos que contar que una columna de números.

### Permisos del rol del worker

Migración `20261203210300_add_ficha_purge.sql`, y nada más allá de lo que hace el barrido:

- `persona_traits` y `style_samples`: `delete` y `select (id, deleted_at)`. Un `DELETE` con condición lee las filas, así que las políticas de lectura (`worker_read`) y de borrado (`worker_purge`) dicen las dos lo mismo: `deleted_at < now() - interval '29 days'` (el margen, abajo). El rol no ve el contenido de ninguna fila, ni siquiera de las que puede borrar, y no ve las activas ni las borradas hace menos.
- `persona_versions`: `select (id, pet_id, version, created_at, rendered_purged_at)` y `update (rendered, rendered_purged_at)`. No lee `rendered` ni `content_hash`. La política `worker_clear` solo deja actualizar una fila sin limpiar cuya siguiente versión nació hace más de 29 días, y exige que la fila resultante quede marcada: no puede reescribir el texto ni devolverlo a la vida. No hay `delete` sobre `persona_versions`.
- `authenticated` no gana nada: sigue sin `delete` en ninguna tabla, y el test `test_authenticated_holds_only_the_engines_privileges` lo comprueba.

### Los 30 días, con un día de margen en la base (como las memorias)

El plazo es del código: `purge_cutoff` (30 días, a los 30 justos aún no). Pero la base lo repite con su propio reloj y **un día de margen**, como hace TWO-134 con las memorias (ADR 0030): las políticas dejan borrar o limpiar **desde el día 29** (`now() - interval '29 days'`) y ni un minuto antes. Así un fallo del corte del código (un reloj o una zona horaria mal puestos) no puede borrar, sin vuelta atrás, lo que se acaba de borrar o de sustituir: con el código adelantado hasta un día, la base se niega a lo que pide antes de tiempo, y con el reloj de la base y el del trabajo desacordados, borra tarde y no pronto. El margen es del rol, no del plazo: el producto sigue prometiendo 30 días.

## Consecuencias

- Cambio de permisos del rol `twochi_worker` sobre contenido privado y con borrado irreversible: zona delicada y de control. Entra en el OK condicional del dueño del 1 dic al rol. Lo cubren `packages/data/tests/test_worker_role.py` (lo que el rol puede y no puede, con filas de hace 28, 29,5 y 31 días), `packages/data/tests/test_rls.py` (ningún token borra) y `packages/application/tests/test_purge_ficha.py` (el barrido de punta a punta, repetible).
- Lo que se borró en la base sigue en los volcados diarios de S3 hasta que caduquen a los 30 días ([Datos y vectores](../arquitectura/esquema.md), «Backups»): un dato borrado por la persona desaparece de todo como mucho 60 días después.
- Lo que ya entró en un prompt antes de borrar no se recupera.
- Se limpia también el texto de las versiones antiguas aunque lo que llevan no se haya borrado: nada lee una versión antigua, y es lo que da al plazo un solo significado.

## Límites conocidos

- El borrado de cuenta (cuando exista) tendrá su propio camino: este plazo no lo sustituye.
- Si el barrido deja de correr, nada se borra: es el mismo riesgo que el de las memorias y se vigila con ellas. Nada se borra antes, tampoco. Si `purge_ficha` falla, el barrido falla tras haber encolado las extracciones y el bucle lo repite, como ya pasa con la purga de las memorias: encolar de nuevo una extracción ya hecha no hace nada.
- La ficha en uso conserva su texto mientras sea la última: si se borra un rasgo o una muestra y la mascota no vuelve a chatear, el texto de la última versión, que aún lo lleva, sigue ahí hasta el siguiente turno que cree otra versión. Nada lo lee fuera del turno, y el siguiente cambio de la Ficha empieza el plazo de 30 días de esa versión.
- En el espejo (ADR 0031), `find` devuelve la última versión con el mismo hash; puede ser una ya sustituida y con el texto limpiado. No importa: el mensaje solo la cita.
- Las filas de `persona_versions` que ya existían no se ajustan: en una base donde una ficha anterior estuviera en uso por haberse reutilizado su fila, se limpiaría su texto a los 30 días del cambio hasta que el siguiente turno cree una versión nueva. Aún no hay datos reales (el chat no está en producción).
- El permiso de lectura de `persona_versions` (`worker_read`, `using (true)`) deja al rol ver el `id`, la mascota, el número y las fechas de todas las versiones: la subconsulta de `worker_clear` lo necesita para saber cuál es la siguiente. Nunca el texto ni el hash.
- Las fechas que las políticas comparan las escribe quien llama: `deleted_at` de un rasgo o una muestra (solo su autor) y `created_at` de la versión (solo el cuidador), y un token no las acota (ADR 0030 ya acepta lo mismo en las memorias). Quien las adelanta solo adelanta la purga de lo suyo: su propio rasgo o muestra, o el texto de una versión anterior de la Ficha de la mascota que cuida. Se acepta; cerrarlo pediría fechar con el reloj de la base o recortar el permiso de `created_at`, fuera de este ticket.
- `purge_cutoff` vive en `twochi_domain.memory` y su docstring habla de memorias; sirve a los dos. Si hubiera una tercera purga, se le daría un nombre neutro.
- Una versión limpiada ya no se puede reproducir con su texto: se conservan el hash y los tokens, no el texto.
