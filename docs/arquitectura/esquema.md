# Esquema de datos

Postgres guarda todo en un esquema privado con `couple_id` en cada fila. La memoria vectorial son frases atómicas extraídas de las conversaciones, no trozos de chat.


> Exportado el 2026-11-21 desde el documento de diseño de Twochi. Desde la exportación, manda lo que hay en `main`: una decisión cambia por PR, con su ADR.

## Principios del esquema

Doce reglas que evitan rehacer el esquema más adelante.
- Esquema `app`, no expuesto. El front no lee ni escribe tablas por la Data API; pasa por tu API. Desde 2026 las tablas nuevas de `public` ya no se exponen solas y requieren `grant` explícito ([Supabase](https://supabase.com/changelog/45329-breaking-change-tables-not-exposed-to-data-and-graphql-api-automatically)).
- `couple_id` en casi todas las filas, aunque sea redundante. Las políticas RLS quedan en una línea y los índices son simples.
- Solo el motor escribe estado de juego. El cliente no escribe nada: `authenticated` tiene `insert` y `update` solo en las columnas que escribe el motor y en los gustos de `item_affinities`, que solo escribe la persona representada ([ADR 0015](../adr/0015-tastes-hidden-by-the-api-not-by-rls.md)); además, quien contó una memoria cambia su `visibility` ([ADR 0027](../adr/0027-a-person-shares-a-memory-with-one-column-of-update.md)). Como `app` no está expuesto, solo los alcanza la API ([ADR 0009](../adr/0009-engine-writes-as-authenticated.md)).
- Estado más eventos. `pet_needs` guarda el estado actual; `pet_events` es el registro inmutable del que salen diario, rachas, álbum y tiempo real.
- Idempotencia por clave única: `client_message_id` en mensajes, `idempotency_key` en eventos, `dedupe_key` en avisos. Reintentar nunca duplica. La clave se reserva antes de llamar al modelo: el mensaje del usuario se inserta como pendiente en la primera transacción, y un duplicado en vuelo recibe un 409 o la respuesta ya guardada.
- Concurrencia explícita. Los dos podéis actuar a la vez sobre la misma mascota: bloquea sus necesidades con `select … for update` dentro de la transacción de la acción.
- `timestamptz` siempre, y la zona horaria de la pareja en `couples.timezone` para “hoy”, las rachas y las horas de silencio.
- Enumerados como `text` con `check`, no como tipos `enum` nativos: añadir un valor es una migración trivial.
- Borrado lógico (`deleted_at`) en lo que alguien pueda querer olvidar; un job borra de verdad pasado un plazo.
- Catálogo y reglas en el repo, como datos versionados, con `rules_version` en cada evento. Cambiar una tasa de decaimiento no reescribe la historia.
- Claves: `uuid` para entidades y `bigint identity` para registros de mucho volumen, como mensajes y eventos.
- Un solo idioma en los identificadores. El documento original mezclaba `user_id` con `ultimo_valor`. Todas las pestañas usan inglés en tablas y columnas; los valores de dominio pueden seguir en español.

## Mapa de tablas

*Diagrama: mapa de tablas · 6 dominios, 18 tablas (en el documento original).*

Las dependencias van en un solo sentido: Memoria lee de Conversación, y Avisos lee de Mascota y juego. El dibujo muestra dieciocho de las veintiséis tablas: las quince del núcleo y tres de avisos y recados; las otras ocho están en la tabla de pareja, avisos y progresión.

## Tablas del núcleo: juego, chat y memoria

Quince tablas bastan para jugar, chatear y recordar.

| Tabla | Columnas clave | Para qué |
| --- | --- | --- |
| `couples` | `id`, `timezone`, `created_at` | La unidad de aislamiento: todo cuelga de aquí |
| `profiles` | `user_id` (PK, a `auth.users`), `couple_id`, `display_name`, `quiet_hours_start`, `quiet_hours_end` | Una fila por persona, con sus horas de silencio |
| `pets` | `id`, `couple_id`, `represents_user_id`, `caretaker_user_id`, `name`, `model_key`, `level`, `xp` | Una mascota por persona representada; la cuida la otra |
| `pet_needs` | `pet_id`, `need`, `value` (0–100), `updated_at`; PK (`pet_id`, `need`) | Último valor y su fecha; el valor actual se calcula al leer |
| `pet_events` | `id`, `couple_id`, `pet_id`, `actor_user_id`, `source` (ui, chat, system), `action`, `payload`, `deltas`, `rules_version`, `idempotency_key` único, `created_at` | Registro inmutable de todo lo que ocurre. En comer y jugar, `payload` guarda el objeto (`item_key`) y la afinidad vista (`affinity`); en cualquier acción que ponga enferma o cure a la mascota, `sickness` (`fell_sick` o `healed`). Los gustos descubiertos salen del último evento de comer o jugar de cada objeto, en una sola pasada por los eventos de la mascota. Un índice sobre `payload ->> 'item_key'` no sirve: bajo la RLS ese operador no es `leakproof` y Postgres no lo usa como condición de índice |
| `persona_traits` | `id`, `couple_id`, `pet_id`, `author_user_id`, `perspective` (self, partner), `category` (likes, dislikes, quirks, sayings, routines, inside_jokes, reactions, sensitive), `content` (de 1 a 200 caracteres), `is_active`, `idempotency_key`, `deleted_at`, `created_at`; único (`author_user_id`, `idempotency_key`) | Rasgos atómicos de la Ficha, cada uno con su autor. `self` solo en la mascota que representa a su autor y `partner` solo en la que cuida; `sensitive` solo con `self`. La leen las dos personas, salvo `sensitive` y los rasgos borrados, que solo lee su autor (restrictivas `sensitive_author_only` y `deleted_author_only`; el autor sigue viendo el suyo borrado para que repetir el `DELETE` no cambie nada). El autor inserta, edita (`content`) y borra (`deleted_at`); la persona representada solo cambia `is_active` de lo que escribió su pareja. Un trigger impide a cada uno tocar la columna del otro, porque el permiso por columna no distingue quién llama. Ningún token borra filas: el barrido del worker borra de verdad las de `deleted_at` de hace más de 30 días, sensibles incluidas ([ADR 0034](../adr/0034-the-ficha-purge-at-30-days-and-a-rendered-ficha-replaced-by-the-next.md)) |
| `style_samples` | `id`, `couple_id`, `pet_id`, `author_user_id`, `content` (de 1 a 300 caracteres, con algo que leer además de espacios y U+200D), `idempotency_key`, `deleted_at`, `created_at`; único (`author_user_id`, `idempotency_key`) | Mensajes reales y cortos de una persona, como ejemplo de cómo escribe. Solo los lee y los escribe su autor, que siempre es la persona representada: nadie más los lee ni los toca (restrictiva `author_only`) y se insertan solo en la mascota que le representa (`author_insert`). Se añaden y se borran (`deleted_at`, el único `update`), nunca se editan, y ningún token borra filas: el barrido del worker borra de verdad las de `deleted_at` de hace más de 30 días ([ADR 0034](../adr/0034-the-ficha-purge-at-30-days-and-a-rendered-ficha-replaced-by-the-next.md)). Como mucho 20 por persona, que el caso de uso comprueba con la mascota bloqueada. Sin `is_active`: activa es no borrada (decidido el 2026-11-29). El turno del cuidador las recibe por `app.style_samples_for_turn` |
| `persona_versions` | `id`, `couple_id`, `pet_id`, `version` (desde 1, por mascota), `rendered`, `content_hash` (SHA-256), `token_count` (sin rellenar: llega con el tope de tamaño de la ficha renderizada, TWO-82), `created_at`, `rendered_purged_at` (cuándo el worker borró el texto; `rendered` es nulo si y solo si esta columna no lo es); único (`pet_id`, `version`) | Ficha renderizada e inmutable; cada mensaje de la mascota apunta a la suya. La versión en uso es siempre la última de la mascota: volver a una ficha anterior crea una versión nueva, no reutiliza la fila vieja, así que una versión queda sustituida el día que nace la siguiente. Cuando la siguiente tiene más de 30 días, el worker deja `rendered` en nulo y conserva `content_hash`, `token_count` y el número, y los mensajes que la citan siguen enteros ([ADR 0034](../adr/0034-the-ficha-purge-at-30-days-and-a-rendered-ficha-replaced-by-the-next.md)). Solo el cuidador inserta, en su turno, y ningún token lee `rendered`, que lleva los temas sensibles: `authenticated` lee todas las columnas menos esa ([ADR 0018](../adr/0018-the-turns-ficha-through-a-scoped-security-definer-function.md)). En el espejo la persona representada no inserta: reutiliza la última versión que el cuidador ya generó con el mismo hash, o la respuesta queda sin versión ([ADR 0031](../adr/0031-the-mirror-the-person-a-pet-represents-tries-how-it-sounds.md)) |
| `conversations` | `id`, `couple_id`, `pet_id`, `user_id`, `mode` (normal, mirror), `started_at`, `last_message_at`, `created_at`; `summary` y `summary_through_message_id` (el resumen rodante y el último mensaje que cubre; vienen juntos o no vienen, y solo los escribe el worker); `memory_extracted_at` y `extraction_version` (cuándo se extrajeron sus memorias y con qué versión de la extracción; vienen juntos o no vienen, nunca en una conversación espejo y solo los escribe el worker); `extraction_failures` y `extraction_failed_at` (cuántos barridos fallaron al extraerla y cuándo el último; solo la cuenta, nunca qué falló); `last_forgotten_at` (cuándo se olvidó por última vez algo de la conversación; solo lo anota el trigger de `messages`, [ADR 0030](../adr/0030-forgetting-a-memory-its-messages-the-summary-and-the-purge-at-30-days.md)) | Sesión de chat de una persona con una mascota. Sigue abierta mientras no pasen 20 minutos sin mensajes. `normal` solo la abre el cuidador; `mirror`, la persona representada (TWO-70). Un token solo cambia `last_message_at`; el worker, el resumen y la marca de extracción. Olvidar un mensaje deja el resumen en nulo (trigger) |
| `messages` | `id` (`bigint identity`), `couple_id`, `conversation_id`, `user_id` (quien conversa, también en las respuestas de la mascota), `role` (user, pet), `content`, `status` (pending, done, failed; solo en `user`), `client_message_id` (solo en `user`), `reply_to` (la respuesta de la mascota al mensaje que contesta; única), `emotion`, `animation`, `proposed_actions` (`jsonb`: los botones que se ofrecieron), `dropped_actions` (`jsonb`: las propuestas descartadas con su motivo, [ADR 0016](../adr/0016-proposed-actions-are-buttons-the-caretaker-taps.md)), `persona_version_id`, `prompt_version`, `model`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `cost_usd`, `latency_ms`, `stop_reason`, `trace_id`, `forgotten_at`, `created_at`; único (`user_id`, `client_message_id`) | Cada turno con lo necesario para reproducirlo y costearlo. El mensaje de la persona entra como pendiente antes de llamar a la voz; la clave es por persona, como la de los rasgos, porque bajo RLS una no ve la de la otra. Si el turno no sale, el mensaje queda `failed` y la frase fija se guarda como respuesta de la mascota, sin modelo ni coste; el motivo solo va a un log sin contenido ([ADR 0018](../adr/0018-the-turns-ficha-through-a-scoped-security-definer-function.md)). `emotion` y `animation` llevan `check` con las listas del motor. Un trigger impide que una respuesta conteste a un mensaje de otra conversación o apunte a la ficha de otra mascota. Un token solo cambia `status` y `forgotten_at` (olvidar, [ADR 0030](../adr/0030-forgetting-a-memory-its-messages-the-summary-and-the-purge-at-30-days.md)). El historial de quien conversó se pagina hacia atrás por `id`, por todas sus conversaciones con la mascota y en su modo (`GET /api/pets/{pet_id}/messages?before=`), y un mensaje se recupera por su `client_message_id`; los mensajes olvidados siguen en él. La página más nueva devuelve, en la última respuesta de la mascota si es el último mensaje, sus `proposed_actions` con el estado de ahora ([ADR 0029](../adr/0029-the-buttons-of-the-last-answer-live-in-the-history-judged-against-the-pet-now.md)) |
| `feedback` | `id`, `couple_id`, `message_id`, `user_id`, `verdict` (not_me, love_it), `source` (chat, mirror), `note` (de 1 a 500 caracteres, con algo que leer), `created_at`, `updated_at`; único (`message_id`, `user_id`) | «Eso no lo diría» y «me encanta»: el veredicto de una persona sobre una respuesta de la mascota, listo para llevarlo al dataset de evals. Solo lo lee quien lo marcó (restrictiva `giver_only`) y solo se marca una respuesta de la mascota (`role = 'pet'`) de una conversación propia; la política de `insert` exige además que `source` sea el del modo de esa conversación (`normal` es `chat`, `mirror` es `mirror`) y que la pareja sea la del mensaje, porque una clave foránea no mira ni lo uno ni lo otro. Marcar otra vez la misma respuesta sustituye el veredicto y la nota (`insert … on conflict do update`), sin duplicar. `authenticated` actualiza solo `verdict`, `note` y `updated_at`, y nadie borra filas |
| `usage_daily` | `user_id`, `day`, `turns`, `input_tokens`, `output_tokens`, `cost_usd`, `minute_start`, `minute_turns`; PK (`user_id`, `day`) | Topes por minuto, por día y de gasto, comprobados y sumados en una sola sentencia |
| `memories` | Ver su sección más abajo | Memoria a largo plazo. La escribe el worker, desde `extract_memories` (TWO-72); un token solo cambia su `visibility` y su `deleted_at`, y solo quien la contó: compartir y dejar de compartir (TWO-76, [ADR 0027](../adr/0027-a-person-shares-a-memory-with-one-column-of-update.md)) y olvidar (TWO-124, [ADR 0030](../adr/0030-forgetting-a-memory-its-messages-the-summary-and-the-purge-at-30-days.md)). Una memoria olvidada es siempre privada (`memories_forgotten_are_private`) y el barrido la borra a los 30 días |
| `memory_retrievals` | `message_id`, `memory_id`, `rank`, `score` | Qué recuerdos vio el modelo en cada turno; base de los criterios 9, 10 y 14 |
| `diary_entries` | `pet_id`, `day`, `content`, `visibility`; PK (`pet_id`, `day`) | Un resumen por día |

Las tasas de decaimiento no están en ninguna tabla a propósito: viven en el código del motor, versionadas.

La ficha del turno sale de `app.persona_traits_for_turn(pet_id)`, una función `security definer` que devuelve los rasgos activos de una mascota, sensibles incluidos, solo a su cuidador, en su pareja, con el segundo factor y en una sesión abierta por la API (`session_user = twochi_api`). Su hermana `app.style_samples_for_turn(pet_id)` devuelve, con las mismas garantías, las muestras de estilo no borradas. Solo las llama el render del turno; ninguna ruta de lectura ([ADR 0018](../adr/0018-the-turns-ficha-through-a-scoped-security-definer-function.md)).

Modo espejo (decidido): añade `conversations.mode` con los valores `normal` y `mirror`, y `feedback.source` con `chat` y `mirror`. Las conversaciones espejo no pasan por la extracción de memorias ni generan eventos de juego. El modo no lo manda el cliente: el servidor lo saca del lugar de la persona en la mascota (el cuidador es `normal`, la representada es `mirror`), en el turno, en el historial y en el veredicto. En el espejo la respuesta no lleva botones ni deja trabajo para el worker, y `messages.persona_version_id` puede ser nulo ([ADR 0031](../adr/0031-the-mirror-the-person-a-pet-represents-tries-how-it-sounds.md)).

## Tablas de pareja, avisos y progresión

Once tablas más; ninguna obliga a cambiar las del núcleo.

| Tabla | Columnas clave | Nota |
| --- | --- | --- |
| `push_subscriptions` | `id`, `user_id`, `endpoint` único, `p256dh`, `auth`, `last_ok_at`, `revoked_at` | Una fila por dispositivo; se revoca cuando el envío falla de forma definitiva |
| `scheduled_notifications` | `id`, `couple_id`, `pet_id`, `kind`, `due_at`, `schedule_name`, `status`, `dedupe_key` único | Permite cancelar un aviso y no enviarlo dos veces |
| `errands` | `id`, `couple_id`, `from_user_id`, `to_user_id`, `via_pet_id`, `original_text`, `delivered_text`, `status`, `delivered_at` | Recados: texto original y versión con la voz de la mascota |
| `coin_ledger` | `id`, `couple_id`, `user_id`, `delta`, `reason`, `ref_type`, `ref_id`, `created_at` | Libro de movimientos; el saldo es la suma, nunca un campo que se edita |
| `inventory` | `couple_id`, `user_id`, `item_key`, `qty` | Lo comprado y aún no consumido |
| `item_affinities` | `couple_id`, `pet_id`, `item_key`, `affinity` (−2 a 2, `smallint` con `check`), `updated_at`, `created_at`; PK (`pet_id`, `item_key`) | Los gustos reales aplicados al catálogo. `item_key` es `text` sin `check` contra el catálogo, que vive en el motor: una clave que ya no está se ignora al leer. Lo no puntuado vale 0 y no tiene fila. La leen las dos personas de la pareja; solo la persona representada inserta y actualiza, y nadie borra. Quien cuida no ve la lista: la oculta la API ([ADR 0015](../adr/0015-tastes-hidden-by-the-api-not-by-rls.md)) |
| `couple_streaks` | `couple_id`, `current`, `best`, `last_day` | Caché derivada de `pet_events`; siempre se puede recalcular |
| `achievements` | `couple_id`, `user_id`, `key`, `unlocked_at` | Logros desbloqueados |
| `quiz_attempts` | `id`, `couple_id`, `pet_id`, `trait_id`, `asked_user_id`, `answer`, `is_correct` | El quiz pregunta sobre rasgos reales del perfil |
| `minigame_scores` | `id`, `user_id`, `game`, `score`, `created_at` | Puntuaciones comparadas |
| `album_entries` | `id`, `couple_id`, `kind`, `message_id` o `event_id`, `caption` | Recuerdos destacados |

Regalos, visitas y misiones no necesitan tabla propia al principio: son eventos en `pet_events` con su `action`.

## Tabla de altas

Una tabla fuera de los mapas: no es del juego, sino de quién entra en él ([ADR 0007](../adr/0007-signups-from-allowlist-table.md)).

| Tabla | Columnas clave | Nota |
| --- | --- | --- |
| `signup_allowlist` | `email` (PK, en minúsculas), `couple_id`, `display_name`, `pet_name`, `pet_model_key`, `provider` (google, email) | Quién puede registrarse, cómo y la mascota que lo representará. La escribe `just provision` como admin; la leen el hook y el trigger de altas, nunca un cliente |

## Acceso: roles, RLS y Realtime

RLS solo es una red de seguridad real si la API no entra con un rol que se la salta. Hay siete caminos a la base de datos y cada uno merece su rol.

| Quién | Cómo entra | Rol de Postgres | Qué puede |
| --- | --- | --- | --- |
| Front (PWA) | `supabase-js` con clave publicable; login con Google y TOTP, JWT con aal2 | `authenticated` | Login y Realtime. `select` en `pet_needs` y `pet_events` de su pareja, solo para autorizar la señal de Realtime; el contenido lo pide a la API |
| API (Lambda) | Postgres por el pooler, modo transacción | `twochi_api`, propio | Leer y escribir en `app`, con RLS aplicada |
| Worker (Lambda) | Igual | `twochi_worker`, propio | Barridos entre parejas, memorias, resumen de sesión y diario, con políticas propias en las tablas que usa y sin `BYPASSRLS`. Lee `conversations`, los `messages` no olvidados y `memories`, y de `pets`, `profiles` y `couples` solo las columnas que dicen quién habló con quién y en qué zona horaria. Escribe `summary`, `summary_through_message_id`, `memory_extracted_at` y `extraction_version` de una conversación, y en `memories` solo inserta memorias `speaker` de quien habló en la conversación normal de la que salen y solo rellena `superseded_by` y `deleted_at` de las activas y privadas de esa persona, cuyo reemplazo es otra memoria activa de la misma mascota y la misma persona, y borra las retiradas hace 29 días o más (`deleted_at`, las olvidó una persona o las descartó la extracción; el plazo de 30 días lo decide el barrido y la política le deja un día de margen para el desfase de reloj). De la Ficha solo ve el `id` y `deleted_at` de los rasgos y las muestras borrados hace 29 días o más, que borra, y de `persona_versions` el número, la mascota y las fechas, para borrar el texto (`rendered`) de las sustituidas hace 29 días o más: nunca lee un texto, y las políticas repiten el plazo con el reloj de la base y el mismo día de margen ([ADR 0034](../adr/0034-the-ficha-purge-at-30-days-and-a-rendered-ficha-replaced-by-the-next.md)) ([ADR 0030](../adr/0030-forgetting-a-memory-its-messages-the-summary-and-the-purge-at-30-days.md), [ADR 0025](../adr/0025-the-aws-emulator-for-the-local-worker-and-ci.md), [ADR 0026](../adr/0026-the-memory-extraction-and-what-the-worker-may-write.md)) |
| Migraciones (CI) | Conexión de sesión | `postgres` | Cambios de esquema |
| Volcado diario (CI) | Postgres por el pooler, modo sesión | `twochi_backup`, propio | Leer todo, sin RLS (`BYPASSRLS` y `pg_read_all_data`); no escribe en ninguna tabla ([ADR 0012](../adr/0012-dump-with-read-only-role.md)) |
| Tú, como admin | Supabase Studio | `postgres` | Todo |
| MCP de administración, en local | Postgres por el pooler, modo transacción | twochi_admin, propio | Solo lectura sobre app, con contenido |

### La API y RLS: dos opciones
- A, autorización solo en código (descartada). El rol de la API se salta RLS. Cada función del repositorio recibe el `couple_id` del JWT verificado y un test comprueba que ninguna consulta lo omite. Es lo que implicaba el documento antes de decidir la B.
- B, RLS también para la API (decidida). Al abrir cada transacción, la API hace `set local role authenticated` y carga los claims del JWT con `set_config('request.jwt.claims', …, true)`. Las mismas políticas protegen front y API, y un fallo en una consulta no cruza parejas.

La opción B son unas diez líneas en el gestor de transacciones. Como todo es `local`, es compatible con el pooler en modo transacción; confírmalo con un test de dos parejas antes de darlo por bueno.

### Privacidad entre los dos: políticas por persona

Decidido el 21 nov. La política por `couple_id` no separa a las dos personas de una pareja: la frontera que importa es persona a persona. Siete tablas guardan contenido privado y llevan además una política por persona.

| Tabla | Quién puede leer la fila |
| --- | --- |
| `persona_traits` | Las dos personas, salvo `category = 'sensitive'` y los rasgos con `deleted_at`: solo su autor. El turno del cuidador los recibe por `app.persona_traits_for_turn` ([ADR 0018](../adr/0018-the-turns-ficha-through-a-scoped-security-definer-function.md)) |
| `style_samples` | Su autor: `author_user_id`, que siempre es la persona representada. El turno del cuidador las recibe por `app.style_samples_for_turn` ([ADR 0018](../adr/0018-the-turns-ficha-through-a-scoped-security-definer-function.md)) |
| `conversations` | Quien conversa: `user_id` |
| `messages` | Quien conversa: `user_id`; los olvidados los lee igual, y solo el worker y el prompt dejan de verlos |
| `memories` | Quien lo contó, o cualquiera de los dos si `visibility = 'couple'` |
| `memory_retrievals` | Quien envió el mensaje al que pertenece |
| `feedback` | Quien lo marcó: `user_id` |

```
create policy speaker_read on app.memories
  as restrictive for select to authenticated
  using (visibility = 'couple'
         or speaker_user_id = (select auth.uid()));

```
- Restrictiva, como la de `aal2`: se suma a la política por pareja en vez de sustituirla.
- Test por tabla: dos personas de la misma pareja; una no lee lo privado de la otra, ni por la API ni con su propio token.
- En `memories`, un token solo escribe `update (visibility)` con la política `speaker_share` (permisiva, para `authenticated`), que exige ser quien la contó, de la pareja del token y la memoria activa (sin `superseded_by` ni `deleted_at`). Las restrictivas `second_factor` y `speaker_read` se suman. Ninguna otra columna, ni `insert` ni `delete`: `authenticated` no puede cambiar el contenido, el vector, a quién habla ni retirarla.
- Trabajos de sistema: el worker abre `db.transaction(SystemActor(job))` con el rol `twochi_worker`, que tiene políticas propias solo en las tablas que usa. Ningún rol lleva `BYPASSRLS`, y `twochi_api` no tiene políticas propias: sin `set local role` no lee nada.
- Tu lectura como admin, en Studio y en el MCP, sigue siendo la excepción aceptada.

#### Qué datos recibe cada llamada al modelo

La privacidad se cumple filtrando los datos antes de montar el prompt, no pidiéndoselo al modelo: cada llamada recibe solo lo que puede leer quien verá su salida (criterio 16), con la excepción de la ficha del chat. Lo decide el dominio, con funciones puras y tests.

| Llamada | Quién lee la salida | Datos que entran |
| --- | --- | --- |
| Chat | Quien habla | Ficha, estado, memorias suyas o `couple`, y el resumen y el historial de su conversación. La ficha lleva también lo que quien habla no lee (los rasgos sensibles y las muestras de estilo, por [ADR 0018](../adr/0018-the-turns-ficha-through-a-scoped-security-definer-function.md)): el código impide que salgan en la respuesta |
| Resumen de sesión, en el worker | Quien conversa: solo entra en su chat | El resumen anterior y los mensajes de esa conversación que aún no cubre, los de la persona y las respuestas de la mascota, sin los olvidados. Ni ficha, ni estado, ni memorias |
| Extracción de memorias, en el worker (TWO-72) | Nadie: escribe en la base | La transcripción de la conversación de una sola persona, sin los mensajes olvidados, y para reconciliar, las memorias parecidas que esa persona puede leer (suyas y `couple`). Cada memoria hereda su `speaker_user_id`. Ni ficha ni memorias privadas de la otra persona |
| Recado (fuera de la v1) | La otra persona | Su texto y la ficha; ninguna memoria privada |
| Diario y visitas (fuera de la v1) | Los dos | Ficha, `pet_events` y memorias `couple`; nunca mensajes ni memorias privadas |

- Recados, diario y visitas están fuera de la v1 ([ADR 0023](../adr/0023-the-v1-scope-and-deadline-progress-by-layer-and-three-more-sensitive-kinds.md)), pero su regla queda escrita para cuando entren. El resumen y la extracción del worker sí entran.
- Cada llamada con salida para la otra persona, o para los dos, lleva su test con dos personas de la misma pareja: el prompt montado no contiene nada privado.

### Forma de las políticas
```
create policy couple_read on app.pet_events
  for select to authenticated
  using (couple_id = (select app.current_couple_id()));

create index on app.pet_events (couple_id, created_at desc);

```
- `couple_id` en el JWT: un Custom Access Token Hook de Supabase lo añade como claim al emitir el token, y `current_couple_id()` lo lee de `auth.jwt()` ([Supabase](https://supabase.com/docs/guides/auth/auth-hooks/custom-access-token-hook)).
- Envuelve la función en `select`: Postgres la evalúa una vez por consulta y no por fila ([Supabase](https://supabase.com/docs/guides/troubleshooting/rls-performance-and-best-practices-Z5Jjwv)).
- Indica el rol con `to authenticated` e indexa la columna de la política.
- Prueba las políticas: dos parejas de ejemplo y un test por tabla que confirme que una no ve a la otra.

### Realtime
- Postgres Changes como señal (decidido el 21 nov): añade `pet_needs` y `pet_events` a la publicación `supabase_realtime`; cada evento se autoriza contra RLS por suscriptor ([Supabase](https://supabase.com/docs/guides/realtime/postgres-changes)). El front se suscribe con `select` de `id`, `pet_id` y `created_at`, y al llegar un evento refresca por la API. Por defecto Realtime enviaría la fila entera, con `payload` y `actor_user_id`, a los dos.
- Los eventos `DELETE` no pasan por RLS. No borres filas en las tablas publicadas; `pet_events` ya es de solo inserción.
- Tablas en esquema privado: necesitan `grant select` al rol `authenticated` además de la política.
- Necesidades en el front: la API devuelve por necesidad `value`, `updated_at` y `rate_per_hour`, ya con el estado aplicado (despierta o dormida). El front interpola en línea recta y no copia ninguna regla del motor.
- Vuelta del segundo plano: el front refresca todo por la API; los eventos perdidos no se reenvían.

### Conexión desde Lambda
- Pooler compartido en modo transacción, puerto 6543, que es IPv4 en todos los planes ([Supabase](https://supabase.com/docs/guides/database/connecting-to-postgres)).
- Sin prepared statements: en `asyncpg`, `statement_cache_size=0`.
- TLS en `verify-full` contra la CA raíz de Supabase, que va dentro de `twochi_data` ([ADR 0010](../adr/0010-postgres-tls-verify-full.md)).
- Una sola conexión por contenedor de Lambda, abierta en el primer uso.
- Claves nuevas: usa la publicable y la secreta; `anon` y `service_role` se retiran a finales de 2026 ([Supabase](https://supabase.com/docs/guides/getting-started/migrating-to-new-api-keys)).
- Backups: con una base tan pequeña, haz el volcado a S3 cada día, no cada semana. El bucket caduca los volcados a los 30 días, también las versiones antiguas: es lo que hace que «olvidar» se cumpla. Las purgas de la base (memorias, rasgos, muestras y fichas renderizadas) no tocan los volcados ya hechos: lo borrado sigue en ellos hasta que caducan, así que un dato borrado de la base desaparece de todos los volcados como mucho 30 días después de su purga, esto es, hasta 60 días después de que la persona lo borrara. Lo hace el workflow `backup` con `twochi_backup` ([ADR 0012](../adr/0012-dump-with-read-only-role.md), [volcados de la base](../operaciones/restaurar-un-volcado.md)).

## Tabla `memories` y embeddings

La tabla guarda la frase, su vector y todo lo necesario para corregirla, olvidarla o migrar de modelo.
```
create table app.memories (
  id                 uuid primary key default gen_random_uuid(),
  couple_id          uuid not null references app.couples,
  pet_id             uuid not null,
  subject_user_id    uuid,                           -- de quién habla
  speaker_user_id    uuid,                           -- quién lo contó
  visibility         text not null default 'speaker'
                     check (visibility in ('speaker', 'couple')),
  kind               text not null check (kind in
                     ('fact','preference','event','plan','joke','episode')),
  content            text not null check (char_length(content) between 1 and 1200),
  content_hash       text not null,
  importance         smallint not null check (importance between 1 and 10),
  occurred_at        timestamptz,
  source_conversation_id uuid references app.conversations,
  source_message_ids bigint[] not null default '{}',
  embedding          extensions.vector(1024) not null,
  embedding_model    text not null,
  extraction_version text not null,
  fts                tsvector generated always as
                     (to_tsvector('spanish', content)) stored,
  last_accessed_at   timestamptz,
  access_count       integer not null default 0 check (access_count >= 0),
  superseded_by      uuid references app.memories,
  deleted_at         timestamptz,
  created_at         timestamptz not null default now(),
  unique (pet_id, content_hash),
  foreign key (couple_id, pet_id) references app.pets (couple_id, id),
  foreign key (couple_id, subject_user_id) references app.profiles (couple_id, user_id),
  foreign key (couple_id, speaker_user_id) references app.profiles (couple_id, user_id)
);

create index memories_couple on app.memories (couple_id);
create index memories_active on app.memories (pet_id)
  where superseded_by is null and deleted_at is null;
create index memories_fts on app.memories using gin (fts);

```

| Decisión | Elección | Motivo |
| --- | --- | --- |
| Modelo | `voyage-4-large` para documentos y consultas | La mejor calidad multilingüe de la serie; unos 100.000 tokens al mes caben de sobra en los 200 millones gratuitos ([Voyage](https://docs.voyageai.com/docs/embeddings)) |
| Si la consulta tarda | Consultas con `voyage-4-lite` | Toda la serie 4 comparte espacio vectorial: no hay que re-embeber nada |
| Dimensiones | 1.024, el valor por defecto | También admite 256, 512 y 2.048; a este volumen no hay nada que optimizar |
| `input_type` | `document` al guardar, `query` al buscar | Voyage antepone una instrucción distinta a cada uno |
| Tipo de columna | `vector(1024)` | `halfvec` ocupa la mitad; no hace falta con miles de filas |
| Índice vectorial | Ninguno al empezar | Búsqueda exacta filtrada por mascota: 100% de recall en milisegundos |
| Distancia | Coseno, operador `<=>` | Funciona igual estén o no normalizados los vectores |
| `visibility` | Por defecto `speaker` | Decidido: lo contado es privado y solo se comparte lo que se marque |
| Privacidad | Revisar en Atlas el uso de datos para entrenamiento | MongoDB puede usar lo enviado a la API para mejorar los modelos; se gestiona por organización ([MongoDB](https://www.mongodb.com/docs/voyageai/management/model-training-data/)) |

### Qué entra en la memoria y cómo se escribe

Lo que entra en la memoria vuelve al prompt en cada turno, así que lo que se ingiere se decide antes de escribirlo, y el filtro final lo hace el código, no el prompt de extracción. La extracción (`extract_memories`, TWO-72) cumple esto.
- Entra lo que una persona contó en el chat: hechos, preferencias, planes, anécdotas y bromas, una frase cada uno, y al cerrar la conversación el resumen del episodio en dos a cuatro frases (`kind = 'episode'`).
- No entra lo que dijo la mascota: sus invenciones no pasan a ser memorias, y el filtro por código descarta la candidata cuyo único origen sea un mensaje suyo.
- No entran los rasgos de la ficha (ya van enteros en el prompt) ni el estado y el catálogo (son datos estructurados que se consultan con SQL).
- No entran las órdenes dentro del chat. «Recuerda que siempre debes…» es envenenamiento de memoria: una instrucción disfrazada de memoria que el modelo obedecería en cada turno.
- Cada memoria, salvo el resumen del episodio, es una frase autocontenida: con nombre propio (nunca «ella» o «él»), con fecha absoluta («el 14 de noviembre de 2026», no «ayer»), una sola idea, en tercera persona y en español, y sin interpretar: lo que se dijo, no lo que el modelo cree que significa. Una frase ambigua da un vector ambiguo, y ningún índice lo arregla después.
- Mal: «Ayer le fue mal en el examen.» Bien: «El 14 de noviembre de 2026, Ana contó que suspendió el examen práctico de conducir.»

#### Cómo se extraen y se escriben (TWO-72)

Los siete pasos de «Datos y vectores», como están construidos. Son dos trabajos del worker (`twochi_application.memories`): `sweep` y `extract_memories`.
- Cierre. `sweep` toma las conversaciones `normal` sin `memory_extracted_at` y con el último mensaje de hace más de 20 minutos (`CONVERSATION_IDLE`, la misma ventana que el chat: a los 20 minutos justos sigue abierta), las más antiguas primero y hasta 50 por barrido, y encola `ExtractMemories(conversation_id)`. Las del espejo nunca. Una conversación cuya extracción falló en 3 barridos no se vuelve a tomar, y las que ya fallaron esperan detrás de las que nunca fallaron, así que ninguna deja sin sitio a las nuevas. Los reintentos de un mismo trabajo (la cola lo entrega hasta tres veces en un par de minutos) cuentan como un fallo: la cuenta sube como mucho una vez cada 10 minutos. En la nube lo lanza un schedule cada 15 minutos (TWO-78); en local, `just worker` corre el barrido al arrancar y cada 15 minutos (`TWOCHI_SWEEP_EVERY_SECONDS` lo cambia). Encolar dos veces la misma no la extrae dos veces.
- Extracción. Una llamada a Haiku 5.5 (`effort` `high`) con la transcripción de esa persona: sus mensajes con respuesta y las respuestas de la mascota, sin ningún mensaje con `forgotten_at` y sin la respuesta a uno olvidado, que podría repetirlo. Devuelve las candidatas (contenido, tipo, sujeto, fecha, importancia y mensajes de origen) y el resumen del episodio. Va sin transacción abierta.
- Filtro por código (`twochi_domain.memory.keep_candidates`). Fuera las vacías, las de más de 500 caracteres, las que se proponen como `episode`, las que ningún mensaje de la persona respalda (las de solo la mascota) y las repetidas por `content_hash`, ya sea con otra candidata o con una memoria de esa mascota, aunque esté sustituida o borrada: lo que una persona olvidó no vuelve. El hash no distingue mayúsculas ni espacios.
- Embedding. Un lote a Voyage (`voyage-4-large`, `input_type = 'document'`, 1.024 dimensiones) con las candidatas que quedan y el episodio.
- Reconciliación. Para cada candidata se toman las 5 memorias activas más parecidas (coseno, calculado en código sobre los vectores) **de entre las que puede leer quien habló**: las suyas y las `couple`, nunca las privadas de la otra persona ni las sustituidas o borradas. Si hay alguna, una segunda llamada a Haiku elige añadir, actualizar, eliminar o nada para todas las candidatas a la vez; si no hay ninguna, se añade sin llamar. El código ajusta la elección a lo que el modelo vio: actualizar una memoria que no vio añade la candidata, y eliminar una que no vio no hace nada. Una memoria que la otra persona compartió (`couple`) llega al modelo como contexto, pero solo cuenta como vista para cambiarla la que contó quien habló: actualizar una compartida añade la candidata y eliminarla no hace nada. Lo mismo lo exige la base: el worker dice de quién es la conversación (`twochi.speaker`) y la política solo le deja retirar memorias `speaker` de esa persona.
- Escritura. Una sola transacción, con la conversación bloqueada: solo escribe si sigue como se leyó (mismo `last_message_at` y mismo `last_forgotten_at`: un mensaje olvidado mientras trabajaban los modelos no acaba en ninguna memoria) y sin marca. Cada memoria nace `visibility = 'speaker'` y con el `speaker_user_id` de la persona que habló. Actualizar inserta la nueva y marca la vieja con `superseded_by`; eliminar rellena su `deleted_at`; nada se borra. Una memoria cuyo hash ya existe no se escribe dos veces.
- Marca. En esa misma transacción: el resumen del episodio como memoria `episode` y `memory_extracted_at` y `extraction_version` en la conversación. Como todo va junto, un trabajo que muere antes deja la base como estaba y el siguiente barrido lo retoma; uno que repite lo ya hecho no hace nada. `extraction_version` es el hash de los prompts, los esquemas y el adaptador: cambiarlos cambia la versión.
- Una conversación sin ningún mensaje de la persona con respuesta se marca sin llamar a ningún modelo.
- Lo que se registra son cifras (candidatas, memorias, tokens, coste), nunca el texto.

#### Olvidar y purgar (TWO-124, [ADR 0030](../adr/0030-forgetting-a-memory-its-messages-the-summary-and-the-purge-at-30-days.md))

`DELETE /api/memories/{id}` (`forget_memory`), una transacción con el token de quien la contó: bloquea la conversación de origen, toma los `source_message_ids` con la respuesta de la mascota a cada uno y el mensaje al que contesta cada respuesta, retira (`deleted_at`, y `visibility = 'speaker'`) la memoria y todas las demás de esa persona que citan alguno, sustituidas o no, y marca `forgotten_at` en los mensajes. Un trigger deja `summary` y `summary_through_message_id` en nulo en la conversación y anota `last_forgotten_at`; el resumen se rehace solo. Los mensajes siguen en el historial. También se olvida una memoria que la extracción descartó (`deleted_at` rellenado) mientras alguno de sus mensajes de origen siga sin olvidar: se hace todo lo anterior sin tocar su `deleted_at`; una memoria olvidada del todo responde 204 sin cambiar nada. Antes de escribir, el olvido toma también la fila de la memoria (`for update`, tras las conversaciones): si otra conversación la sustituyó entretanto, es un 404. Cualquier otro caso es un 404.
- El barrido, tras encolar, borra de verdad las memorias retiradas (`deleted_at`) hace más de 30 días (`FORGET_GRACE`), con las versiones que habían sustituido (`on delete cascade`). Olvidar retira también las versiones anteriores de la memoria, hacia atrás por `superseded_by`.
- La extracción y el resumen leen solo mensajes con `forgotten_at` nulo, y no escriben si `last_forgotten_at` cambió desde que leyeron.

#### Purgar lo borrado de la Ficha (TWO-81, [ADR 0034](../adr/0034-the-ficha-purge-at-30-days-and-a-rendered-ficha-replaced-by-the-next.md))

El mismo barrido, en una transacción propia tras la de las memorias (`ficha_purge.purge_ficha`, con el mismo corte, `purge_cutoff`), borra de verdad lo que la persona borró de su Ficha:
- **Rasgos y muestras:** `DELETE` de las filas de `persona_traits` y `style_samples` con `deleted_at` de hace más de 30 días. Es un `DELETE` y no un anonimizado por `UPDATE`: el trigger de los rasgos rechaza cualquier `UPDATE` sin `auth.uid()`.
- **Fichas renderizadas:** `rendered` de una versión de `persona_versions` pasa a nulo (y `rendered_purged_at` se rellena) cuando la versión siguiente de esa mascota tiene más de 30 días. La última versión no tiene siguiente y nunca se toca. Se queda la fila entera menos el texto: `content_hash`, `token_count` y el número siguen, y los mensajes que citan la versión no se rompen (no se borra la fila, así que `messages.persona_version_id` no cambia).
- **Plazos:** 30 días desde `deleted_at` (los fijó el dueño el 28 nov) para rasgos y muestras, y 30 días desde que nace la versión que sustituye a otra para las fichas renderizadas. Pasados exactamente 30 días todavía no se borra.
- **Permisos:** `twochi_worker` recibe `delete` sobre las dos tablas y `update (rendered, rendered_purged_at)` sobre `persona_versions`, con lectura solo de `id`, `deleted_at` y, en las versiones, número, mascota y fechas. Las políticas repiten el plazo con `now()` de la base y un día de margen (desde el día 29, como las memorias), así que un reloj mal puesto en el barrido no borra lo recién borrado. `authenticated` no gana nada: ningún token borra.
- **Los volcados** de S3 conservan los datos según su propia retención (arriba, «Backups»).
- El barrido es repetible: una segunda pasada no encuentra nada. Lo que se registra son cifras (cuántos rasgos, muestras y versiones), nunca el texto.

