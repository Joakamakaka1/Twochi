# Secretos de despliegue: Bitwarden, GitHub y el entorno `backup`

Los secretos de Twochi viven en Bitwarden Secrets Manager y se usan sin leerlos ([ADR 0003](../adr/0003-secrets-out-of-terraform-state.md)). Esta página dice dónde va cada uno. El asistente `scripts/bitwarden_wizard.sh` te lleva paso a paso por todo lo que pide tu login (TWO-10).

## Lanzarlo

Desde la raíz del repositorio, con `gh` autenticado, `jq` y `bws` (`scoop install bws`). `bws` es obligatorio: prueba cada token antes de guardarlo y, sin él, el asistente no arranca. En Git Bash:

```bash
bash scripts/bitwarden_wizard.sh
```

O desde PowerShell, con el `bash` de Git y no el de WSL:

```powershell
& "C:\Program Files\Git\bin\bash.exe" scripts/bitwarden_wizard.sh
```

Se puede parar con Ctrl-C y volver a lanzar. Pregunta antes de sustituir un secreto que ya existe, y también cuando `gh` no puede comprobar si existe. Por eso sirve para rotar un token: al sustituir uno, te pide revocar el antiguo en Bitwarden (la machine account → Access tokens) y lo deja en la lista final de lo que queda por hacer.

Ningún valor secreto se muestra, se escribe en disco ni pasa por un argumento: van por stdin a `gh` y por variables de entorno a `bws` y `jq`. El nombre del bucket de backups, que no es secreto, sí es un argumento de `aws s3api head-bucket`. `bws` corre con una configuración temporal sin ficheros de estado. El único fichero que queda es `.env.bitwarden-wizard`, que git ignora y solo guarda la URL de la bóveda. Los tests de `scripts/test_bitwarden_wizard.py` ejecutan sus funciones con `gh` y `bws` falsos.

## Qué queda y dónde

| Qué | Dónde | Quién lo lee |
|---|---|---|
| Proyectos `twochi-dev`, `twochi-prod` y `twochi-ci-pr` | Bitwarden Secrets Manager | sus machine accounts |
| Machine account `agente-dev` (lee solo `twochi-dev`) | su token, en tu bóveda personal | Claude Code con `bws run` en tu equipo |
| Machine account `ci-pr` (lee solo `twochi-ci-pr`) | secreto de repositorio `BWS_CI_PR_TOKEN` | los jobs sin entorno, como los de los PR |
| Machine account `ci-prod` (lee solo `twochi-prod`) | secreto `BWS_CI_PROD_TOKEN` del entorno `prod` | los jobs de `prod`, que ya no esperan tu aprobación ([ADR 0021](../adr/0021-the-orchestrator-merges-everything-and-what-is-sensitive-waits-in-the-chat.md)) |
| `AWS_BACKUP_ROLE_ARN` y `BACKUPS_BUCKET` | entorno `backup` | el volcado ([ADR 0011](../adr/0011-backup-role-create-only.md)) |
| `BACKUP_DB_PASSWORD` | `twochi-prod` y entorno `backup` | el volcado ([ADR 0012](../adr/0012-dump-with-read-only-role.md)) |
| `SUPABASE_POOLER_HOST` | variable de repositorio | el volcado |

Los dos tokens de CI tienen nombres distintos a propósito. Con el mismo nombre, un job de `prod` sin su secreto recibiría el de repositorio sin avisar. Así llega vacío y falla. El plan gratuito de Bitwarden no admite una cuarta machine account.

## Etapas

1. La región de tu bóveda (`.com` o `.eu`) y los tres proyectos.
2. Las tres machine accounts, cada una con un solo proyecto y permiso «Can read», nunca «Can read, write».
3. El token de `ci-pr` va a `BWS_CI_PR_TOKEN`. Antes, una llamada real con `bws project list` comprueba que funciona y que solo ve `twochi-ci-pr`. La prueba mira qué proyectos ve el token, no si es de solo lectura: eso depende del permiso de la etapa 2.
4. El token de `ci-prod` va a `BWS_CI_PROD_TOKEN` de `prod`, con la misma prueba.
5. El token de `agente-dev`: se prueba y lo guardas en tu bóveda. No va a GitHub.
6. El ARN de `twochi-backup` y el bucket de backups se leen con la CLI de AWS y tu sesión (`aws login`) y se guardan en `backup`.
7. `BACKUP_DB_PASSWORD`: la creas en `twochi-prod` y la pegas una vez. El asistente comprueba, con el token de `ci-prod`, que coincide con la de Bitwarden antes de guardarla en `backup`.
8. `SUPABASE_POOLER_HOST`: el host del session pooler, que copias del diálogo Connect de Supabase. Vale `*.pooler.supabase.com` o `*.pooler.supabase.co` ([ADR 0010](../adr/0010-postgres-tls-verify-full.md)). Con la respuesta vacía, la etapa se salta.
9. La comprobación: la lista de secretos con su fecha y el workflow `check-secrets`.

## Comprobar sin leer valores

`check-secrets` es un workflow manual con un job por ámbito: repositorio, `prod` y `backup`. Comprueba que cada secreto llega al job, no está vacío y, si tiene forma fija (un ARN, un bucket o un host), que la cumple. El log solo dice el nombre y si está bien. El job de `prod` ya no espera tu aprobación (ADR 0021) y no crea un despliegue (`deployment: false`), así que no cambia el historial que lee `deploy.yml`. Se lanza al final del asistente, o a mano tras una rotación:

```powershell
gh workflow run check-secrets.yml --repo Joakamakaka1/Twochi --ref main
```

## Lo que no hace

- No escribe en SSM. Los parámetros de SSM los escribirá el workflow Bitwarden → SSM del carril de despliegue (ADR 0003), que aún no existe.
- No pone la contraseña en la base ni activa `backup.yml`. Las dos cosas esperan a que TWO-32 lleve la migración del rol a producción ([volcados de la base](restaurar-un-volcado.md)).
- No prueba `bws run` con el token de `agente-dev` en la sesión de la IA. Esa prueba va con el entorno de la IA (TWO-17).
