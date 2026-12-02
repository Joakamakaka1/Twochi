# 0025. El emulador de AWS para el worker en local y en CI

- Estado: aceptada
- Fecha: 2026-12-01
- Completa «Tests» de [Arquitectura y convenciones](../arquitectura/arquitectura-y-convenciones.md) (el emulador de AWS para `messaging`) y [Datos y vectores](../arquitectura/esquema.md) («Acceso»: el rol `twochi_worker`). Ticket TWO-69

## Contexto

El trabajo lento sale del turno: lo hace un worker que lee una cola SQS. Para probarlo igual que en la nube, en local y en CI, hace falta algo que hable SQS. El diseño nombraba «el emulador de AWS» sin más. Antes de fijarlo se comprobó con fuentes primarias que existe, qué hace y si sirve.

## Decisión

Se usa el AWS Emulator oficial de AWS, fijado en la versión 1.0.498, con el hash SHA-256 del paquete y la imagen base por su resumen. La firma del paquete se verificó con la clave cuya huella documenta AWS.

- Es de AWS, de licencia CC0, y habla SQS, Scheduler y SSM, que son lo que usa la nube del proyecto ([qué es](https://docs.aws.amazon.com/emulator/latest/userguide/what-is-service.html), [versiones](https://docs.aws.amazon.com/emulator/latest/userguide/versioning.html), [fidelidad](https://docs.aws.amazon.com/emulator/latest/userguide/fidelity.html)).
- AWS no publica imagen, solo la receta ([Docker](https://docs.aws.amazon.com/emulator/latest/userguide/getting-started-docker.html)): `infra/emulator/Dockerfile` la construye con el paquete fijado (`downloads.aws.com/aws-emulator/packages/aws-emulator/LTS/aws-emulator-1.0.498-1-x86_64.rpm`). 1.0.498 es la última versión anterior al 18 de noviembre, como pide la espera de las demás dependencias.
- Habla HTTPS y genera en cada arranque sus credenciales y su certificado en `~/.aws/emulator/<puerto>/` ([apuntar el SDK](https://docs.aws.amazon.com/emulator/latest/userguide/point-sdk-to-emulator.html), [seguridad](https://docs.aws.amazon.com/emulator/latest/userguide/security.html)). `scripts/emulator.py` las pasa al SDK por las variables de entorno que AWS documenta, y quita de su entorno toda variable `AWS_` heredada, para que ninguna cuenta real firme lo que corre aquí.
- La telemetría va apagada en la imagen y en el arranque ([telemetría](https://docs.aws.amazon.com/emulator/latest/userguide/telemetry.html)).
- No comprueba IAM: prueba el código, nunca los permisos. Los permisos de producción siguen siendo cosa de Terraform y de TWO-78.
- Puerto: 9297 en la carpeta principal y 100 más por número de ranura, publicado solo en `127.0.0.1`, con 2 GB de memoria como tope.

La alternativa de simular SQS con un doble en memoria no sirve para el criterio del ticket: un test tiene que encolar, leer y borrar de verdad.

## El rol `twochi_worker`

Rol de login `NOINHERIT NOBYPASSRLS`, sin pertenencia a ningún otro, como el de la API. Solo puede:

- Leer todas las conversaciones y los mensajes que no se olvidaron (política `worker_read`: `forgotten_at is null`). Un mensaje olvidado es invisible para el rol, aunque una consulta olvide filtrarlo.
- Cambiar `summary` y `summary_through_message_id` de una conversación, y nada más de ella.

No escribe en ninguna otra tabla ni lee ninguna otra. Cada ticket que dé otro trabajo al worker añade lo que ese trabajo necesite, con su migración y su test. Un test de datos enumera todas las tablas, columnas y funciones de `app` y comprueba el permiso exacto del rol. La contraseña local sale de `supabase/seed.sql`; la de producción la crea una persona (TWO-78).

## Límites conocidos

- Resuelto en el [ADR 0030](0030-forgetting-a-memory-its-messages-the-summary-and-the-purge-at-30-days.md) (TWO-124): olvidar un mensaje descarta el resumen de su conversación con un trigger, que se rehace desde lo que queda; la respuesta de la mascota se marca con él y `summary_through_message_id` no estorba, porque los mensajes nunca se borran. Un pliegue en vuelo no se guarda si algo se olvidó mientras tanto.
- La cola del worker se crea con una cola de mensajes fallidos y tres intentos por trabajo, para que un trabajo que siempre falla no pague a Haiku sin fin. TWO-78 tiene que repetirlo en Terraform.

## Consecuencias

- `just up` arranca el emulador junto a Supabase y crea la cola del worker; `just down` y `just slot-down` lo paran. `just worker` lanza el worker local con la clave de desarrollo.
- CI arranca el emulador con el mismo script, antes de `just check-py`. El cambio no pide permisos, secretos ni entornos.
- Actualizar el emulador es cambiar a la vez la versión y el hash del `Dockerfile`, tras comprobar la firma.
