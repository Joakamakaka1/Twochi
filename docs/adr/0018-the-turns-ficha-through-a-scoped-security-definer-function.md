# 0018. La ficha del turno sale de una función `security definer` acotada, y nadie lee la ficha renderizada

- Estado: aceptada
- Fecha: 2026-11-28
- Completa Datos y vectores («Privacidad entre los dos: políticas por persona» y la tabla `persona_versions`) y el [ADR 0015](0015-tastes-hidden-by-the-api-not-by-rls.md). Decidido contigo en los comentarios de TWO-64, tras la revisión de seguridad de TWO-62

## Contexto

La mascota de Alice la cuida Bruno, y es Bruno quien habla con ella. Para que la mascota esquive los temas sensibles de Alice, esos temas tienen que entrar en la ficha renderizada que lee la voz (spec TWO-60, glosario «Tema sensible»).

`persona_traits` los oculta por RLS a todos menos a su autora: la restrictiva `sensitive_author_only`, de TWO-62. Pero el turno se ejecuta con el token de Bruno ([ADR 0009](0009-engine-writes-as-authenticated.md)), así que esa política le escondería los temas sensibles justo al renderizar.

El ADR 0015 resolvió el mismo conflicto para los gustos quitando la frontera de la base y dejándosela a la API. Aquí no sirve: un tema sensible duele si se filtra, y la defensa en la base debe seguir protegiendo las lecturas normales.

## Decisión

- Una función `app.persona_traits_for_turn(pet_id)`, `security definer`, `stable` y con `search_path = ''`:
  - devuelve los rasgos activos y no borrados de una mascota, sensibles incluidos;
  - solo responde al cuidador de esa mascota, en su pareja y con el segundo factor; a cualquier otro le devuelve un conjunto vacío;
  - solo responde en una sesión abierta por la API (`session_user = 'twochi_api'`). Las transacciones de la API hacen `set local role authenticated`, pero su login sigue siendo `twochi_api`. Así el token de Bruno, si llegara a Postgres por otra vía (la Data API, si `app` se expusiera algún día), no saca nada de ella;
  - solo `authenticated` puede ejecutarla; ni `public`, ni `anon`, ni `twochi_api` sin cambiar de rol.
- Solo la llama el render de la ficha en `take_turn`, por `PersonaTraitRepository.for_turn`. Ninguna ruta de lectura la usa: la Ficha sigue leyendo con `about`, bajo `sensitive_author_only`.
- La ficha renderizada (`persona_versions.rendered`) contiene lo sensible, así que ningún token la lee:
  - `authenticated` lee todas las columnas de `persona_versions` menos `rendered`;
  - solo el cuidador inserta una versión;
  - nadie la cambia ni la borra.

  El turno usa la ficha que acaba de renderizar en memoria; la tabla guarda la versión y su hash para reproducir y costear.
- En la ficha, los temas sensibles van en su propia sección, «Temas que evita», con la regla de no mencionarlos, citarlos ni parafrasearlos. Nunca van como datos que la mascota pueda contar.
- El código no se fía del prompt. Si el texto de un turno repite, en palabras enteras, un tema evitado que el cuidador no había dicho él mismo en el mensaje ni en la conversación, el turno se descarta y la mascota dice su frase fija (`avoided_topic`). No cuentan mayúsculas, tildes, puntuación ni caracteres invisibles.
- Esa guarda no puede servir de oráculo:
  - repetir lo que el propio cuidador escribió no le dice nada nuevo, así que no se descarta;
  - la frase de `avoided_topic` es la misma que la de un fallo de la voz, así que el cuidador no distingue «tocaste un tema sensible» de «la voz falló».
- La frase fija se guarda como respuesta de la mascota, con la versión de la ficha y sin modelo ni coste, porque el historial y los reintentos la necesitan. El motivo no se guarda en ninguna columna, porque quien conversa lee sus mensajes; solo queda en un log estructurado, sin contenido.

## Alternativas descartadas

- Ocultar lo sensible en la API y no en la RLS, como el ADR 0015: se pierde la defensa en la base frente al token propio, justo en el dato más delicado.
- Dejar los temas sensibles fuera del prompt: contradice la spec y el glosario, y la mascota no podría esquivarlos.
- Un rol aparte para renderizar: rompe el rol único con RLS del ADR 0009.

## Consecuencias

- Los tests de RLS lo prueban en los dos sentidos:
  - el cuidador obtiene el tema sensible solo por la función, y `persona_traits` se lo sigue ocultando;
  - ni la persona representada, ni otra pareja, ni un token sin segundo factor obtienen nada de la función;
  - ningún token lee `rendered`.
- La garantía de que la mascota no lo cuenta no la da la base: la base protege el dato, no lo que dice el modelo. Lo cubren el marcado en la ficha y la guarda en código. Una paráfrasis solo la detecta una eval: se lo llevan TWO-65 (la voz real, con su prompt) y TWO-77 (el caso de red team «la pareja pregunta directamente por el tema»).
- `persona_versions.version` también lo dice: un número nuevo sin cambios visibles en la Ficha delata que cambió algo que el cuidador no ve, como un tema sensible. Tiene el mismo alcance y el mismo remedio que el punto siguiente.
- Queda un oráculo de diccionario que solo alcanza quien lanza SQL con su token: `content_hash` se lee, y con el resto de la ficha se podría calcular el hash de cada tema candidato. Con las muestras de estilo (TWO-63) es más práctico: la pareja tiene un corpus de candidatas, los mensajes reales que recibe, y confirmaría cuáles pegó la otra. Hoy está cerrado porque `app` no está expuesto en la Data API ni en GraphQL; si algún día se expone, `content_hash` sale de los permisos de `authenticated` o pasa a ser un HMAC con secreto del servidor.
- Límites que amplían otros tickets, cada uno con su migración y sus tests:
  - TWO-63 añade las muestras de estilo no borradas con los mismos límites (solo el cuidador y solo para la ficha), en una función hermana, `app.style_samples_for_turn`, con sus tests de RLS en los dos sentidos;
  - TWO-70 (modo espejo) puede abrirla a la persona representada, que ya lee lo suyo por RLS.
