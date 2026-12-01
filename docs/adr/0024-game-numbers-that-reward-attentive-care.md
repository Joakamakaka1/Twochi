# 0024. Números de partida que premian cuidar: la energía llega a la noche, se cura quien deja de pedir y el cariño del gusto solo si sube

- Estado: aceptada
- Fecha: 2026-12-01
- Se aparta de los «Números de partida» del documento de diseño (las tasas por hora, lo que cuesta jugar y el umbral de curarse) y del [ADR 0014](0014-game-first-care-is-v1-and-the-ai-merges.md) en nada más. Completa el [ADR 0015](0015-tastes-hidden-by-the-api-not-by-rls.md) en el cariño de los gustos. Ticket TWO-113, de la spec TWO-112

## Contexto

El 1 de diciembre de 2026 una auditoría de diseño simuló una semana con el motor real (`twochi_domain`) para varios perfiles de pareja. Con los números de partida, cuidar bien no se notaba:

- Con tres visitas al día (8:00, 14:00 y 22:30, dormida de noche) la mascota pasaba el 50 % del tiempo triste y solo el 25 % feliz. Despierta, el día gastaba unos 80 de energía y cuatro partidas otros 32, más de lo que da una noche, y cada noche contestaba «necesito dormir antes de jugar».
- Curarse pedía todas las necesidades en 40 o más, pero la mascota deja de pedir cosas en 30: con los anillos casi llenos seguía enferma y ya no pedía nada.
- La comida o la actividad favorita sumaba su +5 o +10 de cariño aunque la necesidad ya estuviera a 100.

Dejar la mascota dormida todo el día salía casi gratis: las necesidades bajaban poco y no había motivo para visitarla.

## Decisión

Decidido por el orquestador, con la simulación de la auditoría (variante «V4») y dentro del alcance de la v1 ([ADR 0023](0023-the-v1-scope-and-deadline-progress-by-layer-and-three-more-sensitive-kinds.md)). Los números cambian en `needs.py` y `care.py` del dominio; cambia también `RULES_VERSION`, de `2026-11-26` a `2026-12-01`, para que los eventos nuevos lo anoten. Los nacimientos leen la versión de la función SQL `app.rules_version()`, así que la migración `20261201160100_bump_rules_version.sql` la reemplaza con `create or replace` y nada más: conserva su propietario, sus permisos y su `search_path`.

| Número | Antes | Ahora |
| -- | -- | -- |
| Energía despierta, por hora | −5 | −4 |
| Energía que gasta jugar | 8 | 5 |
| Higiene dormida, por hora | −3 | −1,5 |
| Diversión dormida, por hora | −3,5 | −2 |
| Cariño dormido, por hora | −4 | −2 |
| Curarse: todas las necesidades en | 40 o más | 30 o más |
| Cariño de un gusto (+5 / +10) | siempre | solo si esa acción subió su necesidad |

No cambia: el hambre (−6 despierta y −3 dormida), el resto de las tasas despiertas, la energía dormida (+12), enfermar (media por debajo de 20), el umbral de triste ni lo que cuesta cada cuidado salvo jugar.

### Curarse

Se cura cuando todas las necesidades están en 30 o más, el mismo nivel por debajo del cual la mascota pide algo. Enfermar sigue siendo una media por debajo de 20, así que la histéresis sigue: entre 20 de media y 30 en cada necesidad queda enferma.

### El cariño del gusto

El +5 o +10 de cariño de una comida o actividad que le gusta se suma solo si esa acción subió de verdad la necesidad a la que sirve (hambre al comer, diversión al jugar). Con la necesidad ya a 100 la acción se acepta, no es un rechazo, y la necesidad queda igual; el cariño también, y jugar sigue gastando su energía. Si la necesidad sube aunque sea poco, el cariño entra entero.

### Lo que deja de valer del motor

Dormida, la media de las necesidades ahora sube mientras la energía no está llena (la energía gana 12 por hora y las otras cuatro pierden 8,5 juntas), antes bajaba. Lo que importa a la enfermedad sigue cierto: entre dos acciones la media nunca baja de 20 y vuelve a subir, así que quien la marca sigue siendo la siguiente acción. Con las tasas nuevas la media sube dormida, y por eso la propiedad «la media nunca sube» se sustituye por tres: despierta, la media solo baja; dormida, sube con la energía; y dormida, desde una media de 20 o más, nunca baja de 20.

## Evidencia

Simulación del motor real, siete días, un cuidador que rellena lo que está por debajo de 75 y da tres caricias en cada visita, con comida y actividad neutras. Los scripts de la simulación no están en el repositorio.

| Perfil | Antes | Con estos números |
| -- | -- | -- |
| Atento: 8:00, 14:00 y 22:30, dormida de noche | 25 % del tiempo feliz, 50 % triste; «necesito dormir antes de jugar» 8 veces por semana | 64 % feliz, 7 % triste; 3 veces por semana |
| Dos visitas: 8:30 y 21:30 | 60 % triste | 19 % triste |
| Se olvida un día y la dejó dormida | enferma ese día | ya no enferma |
| Una visita al día y la duerme | n. d. | 21 % triste: olvidarse sigue costando |

Curar desde todo a 0 pasa de unas 4,7 horas de sueño a unas 3,3.

El 7 % triste de la tabla salió de una variante que además quita la energía del suelo de «triste»: el cansancio dejaba de entristecerla. Esa regla no se adopta: el [glosario](../../GLOSSARY.md) dice que una necesidad muy baja deja a la mascota como mucho triste, la energía incluida. Con las reglas del motor tal como quedan, el atento da:

- **11 % triste y 64 % feliz** si arranca la semana con la primera noche despierta (la simulación de la auditoría: la mañana del segundo día la encuentra triste, con la diversión a 0; desde el tercer día ninguna mañana está triste).
- **0 % triste y 76,5 % feliz** con la rutina ya en marcha, es decir, dormida a 80 desde el domingo por la noche: el estado normal de quien la duerme cada noche.

`packages/domain/tests/test_attentive_week.py` guarda la intención con la segunda: ni una mañana triste ni enferma y, como mucho, un 10 % del tiempo triste o enferma. No está ajustado para pasar: con el arranque despierto el 10 % no se cumpliría por un punto.

## Alternativas descartadas

- **Una noche aún más suave** (higiene, diversión y cariño a −1 por hora): dejarla dormida todo el día salía casi gratis.
- **Que la energía baja no la entristezca:** contradice el glosario, no se hace.
- **Cambiar el umbral de enfermar:** se queda en media por debajo de 20.
- **Que se duerma sola al llegar a 0 de energía, que repetir la misma comida canse y que las cosquillas den diversión:** fuera de la v1 (spec TWO-112).

## Riesgos

- **Cuidar menos sale más barato.** La noche suave y el curarse en 30 bajan el coste de olvidarse. Se mide: una visita al día sigue dejándola triste el 21 % del tiempo.
- **Los números salen de una simulación con un cuidador inventado.** Con una pareja real pueden moverse; son números de partida y se cambian con un ADR y un `RULES_VERSION` nuevos.
- **Los eventos anteriores** siguen anotando `2026-11-26`: el histórico no se reescribe.

## Cómo se deshace

Se devuelven los números de la tabla a su valor de «Antes» en `needs.py` y `care.py`, se sube `RULES_VERSION` otra vez y una migración nueva reemplaza `app.rules_version()` con esa versión; ninguna migración se borra. Los tests de tasas, de jugar, de curarse y del cariño del gusto dicen cuál es cada número, y `test_attentive_week.py` dejará de pasar: es la señal de que se vuelve al comportamiento anterior.

## Consecuencias

- El glosario («Enferma») recoge el umbral de curarse.
- Los tests del dominio que fijaban los números viejos cambian con su motivo en el PR: las tasas, jugar, curarse, el cariño del gusto y la propiedad de la media dormida.
- Esta decisión no toca el front. Las frases del bocadillo, las marcas de la bandeja y el resto de la spec TWO-112 van en sus tickets.
