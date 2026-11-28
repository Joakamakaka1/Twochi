# 0019. TypeScript 7 para `tsc` y TypeScript 6 para las herramientas, con alias que se vigilan cada semana

- Estado: aceptada
- Fecha: 2026-11-28
- Completa Arquitectura y convenciones («Checks», la fila de tipos) y cambia cómo se mantienen dos dependencias del front: dejan de recibir PR de Dependabot. Decidido en TWO-80; cierra el PR #6

## Contexto

TypeScript 7.0, el compilador nativo, [no trae API de JavaScript](https://devblogs.microsoft.com/typescript/announcing-typescript-7-0/#running-side-by-side-with-typescript-6.0). La 7.1 traerá una nueva, y distinta de la de 6.x. Dos herramientas del front usan la de 6.x:

- **typescript-eslint** (`lint`, con `strictTypeChecked` y `projectService`) se niega a correr: «typescript-eslint does not support TS 7.0». Su backend para la 7.1 existe desde la 8.73.0, pero es experimental ([#12803](https://github.com/typescript-eslint/typescript-eslint/pull/12803)).
- **openapi-typescript** (`check-generated`) falla: `ts.factory` no existe en la 7.0. Además, el proyecto [está en modo mantenimiento desde el 19 de septiembre](https://github.com/openapi-ts/openapi-typescript/issues/2874) y no soportará TS 7 nunca.

`tsc --noEmit` y vitest pasan con la 7.0.2. Vite y vitest no cargan el compilador. Microsoft publica `@typescript/typescript6` para estos casos: vuelve a exportar la API de 6.0 y trae el ejecutable `tsc6`, así que convive con el `tsc` de la 7.

El spike de TWO-80 comparó cuatro opciones: quedarse en 6.x, ejecutar las dos versiones a la vez, esperar a la 7.1 y sustituir el generador. El usuario eligió ejecutar las dos ya.

## Decisión

### Dos compiladores por alias

En `apps/web` y `packages/api-client`:

```json
"@typescript/native": "npm:typescript@7.0.2",
"typescript": "npm:@typescript/typescript6@6.0.2"
```

- `tsc` (`typecheck` y `build`) es TypeScript 7.
- Todo lo que importa `typescript` (typescript-eslint, `ts-api-utils` y openapi-typescript) recibe la API de 6.0. El compilador real de esa API es `typescript@^6`, que `@typescript/typescript6` resuelve por su cuenta como `@typescript/old`. Un parche 6.0.x llega al lockfile sin que salga ninguna versión nueva de `@typescript/typescript6`.
- No se activa el backend experimental de typescript-eslint para la 7.1.

### El lint ve TypeScript 6 y `tsc` ve TypeScript 7

El lint tipado razona con los tipos de 6.0 y `tsc` con los de 7.0. Microsoft garantiza que el código que compila limpio en 6.0 con `stableTypeOrdering` y sin `ignoreDeprecations` compila igual en 7.0.

Comprobado el 28 de noviembre: `apps/web` y `packages/api-client` compilan sin errores con `tsc6 --noEmit --stableTypeOrdering`, con `tsc6 --noEmit` y con el `tsc` de la 7, y ningún `tsconfig` usa `ignoreDeprecations`. El flag no se deja en los `tsconfig`. Las [notas de la 6.0](https://devblogs.microsoft.com/typescript/announcing-typescript-6-0/) lo presentan como ayuda temporal para migrar y avisan de que puede ralentizar la comprobación hasta un 25 %.

Si algún día el lint y `tsc` discrepan (una regla que se queja de un tipo que `tsc` acepta, o al revés), se reproduce con `tsc6 --noEmit --stableTypeOrdering`. Lo que diga `tsc` 7 manda en los tipos.

### Dependabot ya no los actualiza: los vigila un job semanal

Las tareas de actualización de Dependabot [ignoran las dependencias con alias `npm:`](https://github.com/dependabot/dependabot-core/pull/15070). Ninguno de los dos compiladores recibirá PR de versión ni de seguridad. Las alertas sí llegan. Para pnpm, el grafo de dependencias sale del [análisis estático del lockfile](https://docs.github.com/en/code-security/supply-chain-security/understanding-your-software-supply-chain/dependency-graph-supported-package-ecosystems), que guarda los nombres reales. Comprobado el 28 de noviembre con `gh api repos/{owner}/{repo}/dependency-graph/compare/main...two-80-typescript-7`: el grafo ve `typescript` 7.0.2 y `@typescript/typescript6` 6.0.2 en `pnpm-lock.yaml`, junto al `typescript` 6.0.3 que ya estaba, y las alertas del repo están activadas.

Aun así, esto relaja un control. El job semanal de abajo lo compensa solo en parte: no ve avisos de seguridad, puede tardar unos 14 días en avisar y no abre la subida. Por eso, según el [ADR 0014](0014-game-first-care-is-v1-and-the-ai-merges.md), este cambio lo fusiona una persona.

Para que no se queden atrás:

- El workflow `typescript-watch.yml` se ejecuta cada lunes a las 06:41 UTC, la mañana en que llega la tanda semanal de Dependabot. También se puede lanzar a mano.
- Ejecuta `just typescript-watch` (`.github/scripts/typescript_watch.py`), que compara las versiones del lockfile con npm. No necesita `pnpm install`. Mira tres paquetes: TypeScript 7, `@typescript/typescript6` y el TypeScript 6 que este resuelve dentro (`typescript@^6`, solo la línea 6). Solo cuenta una versión estable que npm siga listando (su mapa `time` conserva las retiradas) y que lleve publicada al menos los siete días de `minimumReleaseAge`, el mismo plazo que pnpm y Dependabot.
- Si alguno está atrás, el job falla y GitHub manda un correo a quien cambió por última vez su línea `cron`, como con `backup.yml`. El fallo dice qué subir y cómo: el alias en los dos `package.json` o, para el TypeScript 6 interno, `pnpm -r update typescript`. Esto último se comprobó con pnpm 12 sobre una copia del workspace con el TS 6 interno rebajado a 6.0.2: lo sube a 6.0.3 y no toca los `package.json`.
- Quien recibe el aviso, o el orquestador cuando atiende la tanda de Dependabot, abre la subida como cualquier PR de dependencias, con `just check` completo.
- Si ya ningún workspace instala los alias, el job falla y pide retirar esta vigilancia. Si solo uno vuelve a un `typescript` normal, el job no falla: Dependabot vuelve a cubrir ese workspace y el job sigue vigilando el otro.

`.github/dependabot.yml` no cambia. Dependabot ya se salta los alias, y un `ignore` explícito podría tapar sus actualizaciones de seguridad si algún día empieza a entenderlos.

## Alternativas descartadas

- **Quedarse en 6.0.3 e ignorar la 7.0.x en Dependabot.** Era la recomendación del spike: sin dos compiladores y sin vigilancia propia. Se descartó para usar ya la 7 en `tsc`.
- **Esperar a la 7.1 estable.** No basta: openapi-typescript no la soportará nunca y el soporte de typescript-eslint para la 7.1 es experimental. Al llegar seguiríamos necesitando TS 6 para alguna herramienta.
- **Vigilar a mano** (el orquestador ejecuta `pnpm outdated -r` en cada tanda). No cuesta código, pero depende de que alguien se acuerde. `pnpm outdated` tampoco ve el TypeScript 6 interno, que es una dependencia transitiva.
- **Un `ignore` en Dependabot para `typescript` y `@typescript/typescript6`.** No evita ningún PR que hoy se abra, y podría bloquear actualizaciones de seguridad en el futuro.

## Consecuencias

- `typecheck` pasa de unos 2,4 s a 0,45 s en `apps/web`.
- Hay dos compiladores en `node_modules`, y `pnpm install` avisa de dos peers sin cumplir. openapi-typescript pide `typescript@^5.x`, como ya pasaba con la 6.0.3. typescript-estree pide `@typescript/native` ≥ 7.1 para su backend experimental, que no se usa.
- Las subidas de los dos compiladores son manuales, a partir del aviso semanal. Un parche de seguridad puede tardar hasta unos 14 días en avisar: los 7 de espera más lo que falte hasta el lunes.
- `node_modules/typescript` es la cuña, que no trae `tsserver.js`. El editor usa su TypeScript propio o la extensión de TS 7, nunca «Use Workspace Version» ni un `typescript.tsdk` que apunte a `node_modules/typescript/lib`.
- Esto se revisa cuando llegue cualquiera de estas tres cosas: la 7.1 estable, el soporte de typescript-eslint para la 7.1 fuera de experimental o la sustitución de openapi-typescript y openapi-fetch, que siguen sin mantenimiento. Si ninguna herramienta necesita ya la API de 6.0, se vuelve a un solo `typescript`, se borran el job y su script y Dependabot vuelve a encargarse.
