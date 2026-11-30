# infra/bootstrap

Lo que debe existir antes de que corra el pipeline y lo que no debe estar al alcance del stack: los buckets de larga vida, la zona `twochi.jcvstro.dev`, el proveedor OIDC de GitHub, los roles `twochi-plan`, `twochi-apply` y `twochi-backup`, el límite de permisos de los roles del stack, dos protecciones de cuenta y la detección de amenazas con sus avisos. Se aplica a mano, con tu usuario de administración. El pipeline nunca aplica esta carpeta.

| Recurso | Para qué |
| --- | --- |
| `twochi-tfstate-<cuenta>` | Estado de `bootstrap` y del stack, con bloqueo nativo de S3. Nunca guarda secretos ([ADR 0003](../../docs/adr/0003-secrets-out-of-terraform-state.md)) |
| `twochi-artifacts-<cuenta>` | Zips de las Lambdas, con nombre por hash. Existe antes del stack porque el zip se sube antes del `apply` |
| `twochi-backups-<cuenta>` | Volcados diarios de la base, caducan a los 30 días |
| `twochi-dataset-<cuenta>` | Dataset dorado y muestras de estilo: datos reales, nunca en git |
| `twochi.jcvstro.dev` en Route 53 | Zona del dominio, con un CAA que autoriza a ACM, delegada desde Cloudflare. Ver [ADR 0002](../../docs/adr/0002-route53-subzone-delegated-from-cloudflare.md) |
| Proveedor OIDC | GitHub Actions entra sin claves de AWS |
| `twochi-ci-read` | Lecturas de los servicios del stack, y nada más. Sustituye a `ReadOnlyAccess`, que también lee contacto, impuestos, pagos, facturas y CloudTrail de la cuenta |
| `twochi-plan` | `twochi-ci-read` para `terraform plan -lock=false` en el push a `main`. Confía solo en `ref:refs/heads/main` del `sub` inmutable del repositorio: ningún PR lo asume ([ADR 0020](../../docs/adr/0020-the-agent-team-decides-and-a-gate-it-cannot-change-merges.md)) |
| `twochi-apply` | Escribe el stack, solo desde el entorno `prod` (solo desde `main`, sin revisión obligatoria desde el [ADR 0021](../../docs/adr/0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md)) |
| `twochi-backup` | Sube los volcados de la base, solo desde el entorno `backup` (solo desde `main`, sin aprobación). Solo crea objetos: ni lee, ni lista, ni borra, ni sobrescribe ([ADR 0011](../../docs/adr/0011-backup-role-create-only.md)) |
| `twochi-workload-boundary` | Techo de permisos de cada rol que crea el stack |
| Bloqueo de acceso público de la cuenta | Ningún bucket puede hacerse público, diga lo que diga una política |
| `ExternalAccess-6KkUmMA8mfdV` | Access Analyzer: detecta si una política abre algo a otra cuenta. AWS admite uno por cuenta y región; este quedó de un proyecto anterior y `bootstrap` lo adopta con un `import`, con su nombre, porque renombrarlo lo recrea |
| GuardDuty | Un detector en cada región habilitada, con S3 y la red de las Lambdas; el resto de planes, desactivados ([ADR 0006](../../docs/adr/0006-detection-in-bootstrap.md)) |
| `twochi-guardduty-forward` y `twochi-findings-forwarder` | Regla en cada región salvo `eu-west-1` y su rol: llevan los hallazgos al bus `default` de `eu-west-1` |
| `twochi-guardduty-findings`, `twochi-access-analyzer-findings` y `twochi-security-alerts` | Reglas centrales y tema: los hallazgos de GuardDuty y los activos de Access Analyzer llegan a tu correo |

Los cuatro buckets usan el módulo `infra/modules/private_bucket`: privados, cifrados, solo por TLS y con `prevent_destroy`.

## Qué no pueden hacer los roles de CI

Los logs de Actions son públicos y un `plan` ejecuta el código del PR, así que lo que estos roles puedan leer puede acabar publicado.

- Los dos: solo leen los servicios del stack, y GuardDuty no está entre ellos; solo `eu-west-1`, `us-east-1` y `eu-north-1`; ni el estado de `bootstrap` ni quién recibe los avisos de seguridad; ningún parámetro de SSM ni secreto, y `kms:Decrypt` solo cuando Lambda descifra el environment de una función `twochi-*`, que nunca lleva secretos ([ADR 0005](../../docs/adr/0005-ci-reads-lambda-environment.md)); ningún objeto fuera de los buckets de estado y de artefactos, y ni siquiera la lista de claves de backups y dataset; ni líneas de log, anomalías, mensajes de SQS ni el informe de credenciales.
- `twochi-apply`, además:
  - no asume ningún rol ni toca el IAM de `bootstrap`, salvo para leerlo;
  - en los buckets de `bootstrap` solo lee, escribe y borra objetos (nunca en `bootstrap/*` ni en los de datos) y lista;
  - no escribe nada de GuardDuty, no toca el tema ni las reglas de los avisos de seguridad (solo los lee) y no borra la zona ni Access Analyzer;
  - no crea Function URL públicas, no da permiso de invocación a nada que no sea CloudFront, EventBridge, Scheduler o SNS, no saca logs a otra cuenta, no abre colas ni temas a otras cuentas y solo suscribe correos;
  - no cambia los registros CAA, NS ni DS de la zona;
  - no toca `twochi-backup`, que entra en la lista de IAM protegida de `bootstrap`.
- Los roles que crea el stack llevan el límite de permisos: solo el código que corre en una Lambda lee parámetros u objetos. Un rol cuya confianza se abriera a otra cuenta no obtendría eso, y Access Analyzer lo detecta.
- Quien aplica cambia lo que corre en producción, y desde el [ADR 0021](../../docs/adr/0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md) `prod` ya no pide tu clic: los controles son la puerta, las guardas del plan y el aviso del orquestador en el chat antes de fusionar un cambio de `infra/` que cree o amplíe recursos, o de permisos.

## El rol de backups

`twochi-backup` solo tiene `s3:PutObject` en `twochi-backups-<cuenta>/*`, y solo si la subida manda `If-None-Match: *` (S3 la rechaza si la clave ya existe), sin clave de cifrado propia (SSE-C) y en la clase `STANDARD`. El bucket borra las versiones antiguas al día siguiente, así que sobrescribir un volcado lo destruiría.

- Cada volcado lleva una clave nueva, con fecha y hora; repetir una clave falla con `412 Precondition Failed`.
- La subida es un solo `PUT` desde un fichero, hasta 5 GB: `aws s3api put-object --if-none-match '*'`. Cualquier subida sin esa cabecera falla con `AccessDenied`, y también cualquier subida por partes, que no la manda en sus primeros pasos; por eso, nada de `aws s3 cp` ni de tuberías.
- Restaurar es cosa de una persona, con su usuario de administración: el rol no lee ni lista el bucket.
- El job de volcado (`.github/workflows/db-dump.yml`) entra en la base con `twochi_backup`, un rol de Postgres que solo lee ([ADR 0012](../../docs/adr/0012-dump-with-read-only-role.md)). Puesta en marcha y restauración: [volcados de la base](../../docs/operaciones/restaurar-un-volcado.md).

## Antes de aplicar un rol nuevo

Crea antes su entorno de GitHub, con su política de rama. GitHub crea al vuelo, sin política, el entorno que nombra un job, así que entre el `apply` y la creación a mano cualquier rama del repositorio podría asumir el rol. Para `twochi-backup`, el entorno `backup`: solo la rama `main` y sin revisores, para que el job diario corra solo. Solo lo declaran los jobs de volcado. Compruébalo: `gh api repos/Joakamakaka1/Twochi/environments/backup` debe mostrar `deployment_branch_policy` con `custom_branch_policies: true`, `protected_branches: false` y ninguna regla de revisores, y `gh api repos/Joakamakaka1/Twochi/environments/backup/deployment-branch-policies` una sola política, `main`, de tipo `branch`.

## Primer apply

Con tu usuario de administración, en otra terminal, fuera del alcance de la IA:

1. `aws login`.
2. Estado local la primera vez: el bucket aún no existe. Crea `backend_override.tf` (está en `.gitignore`):

   ```hcl
   terraform {
     backend "local" {}
   }
   ```

3. `terraform init`, `terraform plan -out=bootstrap.tfplan`, lee el plan y `terraform apply bootstrap.tfplan`.
4. Borra `backend_override.tf` y lleva el estado al bucket: `terraform init -migrate-state -backend-config="bucket=$(terraform output -raw state_bucket)"`. Después, borra el `terraform.tfstate` local y `bootstrap.tfplan`.

## Después del apply

- En Cloudflare, los registros `NS` de `twochi` con los valores de `terraform output zone_name_servers` (TWO-14).
- En GitHub, como secretos, para que los logs públicos los enmascaren (llevan el ID de la cuenta): `AWS_PLAN_ROLE_ARN`, `TF_STATE_BUCKET` y `TF_ARTIFACTS_BUCKET` en el repositorio, `AWS_APPLY_ROLE_ARN` en el entorno `prod`, y `AWS_BACKUP_ROLE_ARN` y `BACKUPS_BUCKET` en el entorno `backup`. Ese entorno lleva además `BACKUP_DB_PASSWORD`, que no sale de Terraform ([volcados de la base](../../docs/operaciones/restaurar-un-volcado.md)). Los secretos del entorno `backup` y los tokens de Bitwarden los guarda el asistente de [secretos de despliegue](../../docs/operaciones/secretos-de-despliegue.md), que lee el ARN y el bucket de AWS sin mostrarlos. Con ellos y la variable `SUPABASE_URL` (ver `infra/stack`), el `plan` de los PR y el despliegue en `main` dejan de saltarse.

## Cambios posteriores

Un cambio aquí es un PR de zona delicada y otro `plan` y `apply` tuyos. Con tu usuario de administración, desde la raíz del repositorio y con la rama ya en `main`:

1. `aws login` y, una vez por clon, `terraform -chdir=infra/bootstrap init -backend-config="bucket=twochi-tfstate-<cuenta>"`.
2. `just bootstrap-plan`: el `plan` con las guardas de `plan_check.py`, las mismas que el del stack. Solo deja `bootstrap.tfplan` si el plan las pasa; si una falla, no hay nada que aplicar.
3. Lee el plan y aplícalo tal cual: `terraform -chdir=infra/bootstrap apply bootstrap.tfplan`. Después, borra `bootstrap.tfplan`.
4. `just bootstrap-verify`: el simulador de IAM sobre `twochi-apply` tal como quedó. Las acciones del deploy (subir el zip, el estado del stack, `lambda:UpdateFunctionCode`, `cloudfront:UpdateDistribution`, `iam:PassRole`…) deben dar `allowed`, y desactivar GuardDuty o tocar los buckets y el estado de `bootstrap`, `explicitDeny`. La salida oculta el ID de la cuenta: va como evidencia en el issue del cambio.

Este `plan` no corre en CI, ni en los PR ni en `main`. `twochi-plan` no puede leer `bootstrap/*` del estado, que lleva el correo de los avisos en claro, ni GuardDuty, y los logs de Actions son públicos. Darle esa lectura debilitaría el rol para ahorrarse un paso que de todos modos haces tú, porque el `apply` es manual.

Las guardas son las del stack con una excepción: aquí hay `Allow` sobre `*` legítimos, de acciones que no admiten otro recurso. Pasan solo si están en [`plan-guard-allow.json`](plan-guard-allow.json) con su `Sid`, la política donde viven (el documento y el recurso que lleva su JSON) y cada una de sus acciones. Un `Allow` sobre `*` nuevo, el mismo copiado en otra política o una acción más en uno de la lista fallan hasta que un PR los añada. Ese PR amplía permisos de IAM y espera a una persona ([ADR 0014](../../docs/adr/0014-game-first-care-is-v1-and-the-ai-merges.md)). Ni con la lista pasa un `Deny` con `NotAction` sobre todos los recursos: deniega todo lo demás, como hizo `LeaveDetectionAlone` en el primer deploy (TWO-25).

El `plan` pide `alert_email`, el correo de los avisos de seguridad. Es personal y no entra en git: ponlo en `terraform.tfvars` (ignorado) como `alert_email = "..."` o en `TF_VAR_alert_email`. Tras el primer `apply` con él, AWS envía un correo de confirmación: hasta que lo confirmes, no llega ningún aviso.

No pulses el enlace del correo. Una suscripción confirmada así se puede dar de baja sin credenciales, con solo su ARN, y el `Deny` de `twochi-apply` no lo impide. Confírmala con tu admin, pasando el `Token` que va en la URL del enlace:

```sh
aws sns confirm-subscription --region eu-west-1 --topic-arn <ARN de twochi-security-alerts> --token <token> --authenticate-on-unsubscribe true
aws sns get-subscription-attributes --region eu-west-1 --subscription-arn <ARN devuelto>   # ConfirmationWasAuthenticated = true
```

Si algo confirma antes por el enlace, como un escáner de correo, borra la suscripción y vuelve a aplicar.

Para comprobar el camino entero, crea hallazgos de muestra con `aws guardduty create-sample-findings` en `eu-west-1`, en otra región por defecto y en `eu-south-2`, que es opt-in. Si no llega un correo, mira `FailedInvocations` de la regla de reenvío de esa región y de la central. Los hallazgos de Access Analyzer que ya estaban activos antes del `apply` no generan evento: revísalos una vez en la consola.

Los permisos de `twochi-apply` van por servicio: el primer `apply` del stack dirá qué falta. Se añade en su propio PR, acotado a la cuenta y a `twochi-*`, nunca con `*` como recurso salvo las acciones que no admiten otro.
