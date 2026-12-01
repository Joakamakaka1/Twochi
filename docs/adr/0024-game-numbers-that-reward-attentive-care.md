# 0024. Números de partida que premian cuidar: la energía llega a la noche, se cura quien deja de pedir y el cariño del gusto solo si sube

- Estado: aceptada
- Fecha: 2026-12-01
- Se aparta de los «Números de partida» del documento de diseño: las tasas por hora, lo que cuesta jugar, el umbral de curarse y el cariño de los gustos. Ticket TWO-113, de la spec TWO-112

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
| Cariño de un gusto (+5 / +10) | siempre | solo si esa acción subió su necesidad al menos 1 punto (enmienda de TWO-119) |

No cambia: el hambre (−6 despierta y −3 dormida), el resto de las tasas despiertas, la energía dormida (+12), enfermar (media por debajo de 20), el umbral de triste ni lo que cuesta cada cuidado salvo jugar.

### Curarse

Se cura cuando todas las necesidades están en 30 o más, el mismo nivel por debajo del cual la mascota pide algo. Enfermar sigue siendo una media por debajo de 20, así que la histéresis sigue: entre 20 de media y 30 en cada necesidad queda enferma.

### El cariño del gusto

El +5 o +10 de cariño de una comida o actividad que le gusta se suma solo si esa acción subió de verdad la necesidad a la que sirve (hambre al comer, diversión al jugar): al menos 1 punto (véase la enmienda de TWO-119, abajo). Con la necesidad ya a 100, o a menos de un punto de 100, la acción se acepta, no es un rechazo; el cariño no entra, y jugar sigue gastando su energía. Si la necesidad sube un punto o más, el cariño entra entero.

### Enmienda del 1 de diciembre: «sube al menos 1 punto» (TWO-119)

La regla «solo si esa acción subió su necesidad» se escribió como `después > antes`, y no frenaba nada: las necesidades bajan sin parar, así que una necesidad «llena» está siempre un pelo por debajo de 100, y cuatro segundos después de llenarla una comida sube 0,0067 y el cariño entraba entero. En el juego, el sushi favorito a una mascota con el hambre llena dio «💗+10» tres de tres veces junto a «¡No me cabe nada más!», y cinco toques cada 4 s subían el cariño de 40 a 90. Jugar tenía el mismo fallo.

Ahora la necesidad del objeto (hambre al comer, diversión al jugar) tiene que subir **al menos 1 punto** (`MIN_RISE`, en `care.py`) para que el gusto dé su cariño; si sube menos, la acción se aplica igual, la necesidad sube lo poco que subió y el cariño no entra. El punto está del lado seguro de lo que ve el front, que da por «lleno» una subida que redondea a 0 (menos de 0,5): nunca saldrá la frase de lleno junto a un «💗». Con exactamente un punto el cariño entra entero.

La misma idea cierra la caricia: una caricia que subiría el cariño menos de 1 punto (con el cariño ya lleno) se aplica **sin efecto**: no cambia el cariño, queda con `effective` falso y no gasta una de las 3 caricias de la hora, como una pasada del límite. Antes, con el cariño lleno, subía 0,003, quedaba efectiva y gastaba una; con el cariño lleno tres toques seguidos dejaban sin caricias a quien volvía media hora después con el cariño ya bajo. La racha no cambia: cuenta los eventos aplicados, no los efectivos, y el front decide la frase por los `deltas` (una subida que redondea a 0 es «ya tengo bastante»), no por `effective`.

`RULES_VERSION` pasa de `2026-12-01` a `2026-12-01.2` (misma fecha, segunda revisión) y la migración `20261201160200_bump_rules_version_for_real_rises.sql` la reemplaza con `create or replace`, igual que la `20261201160100`. Los eventos de entre las dos versiones siguen anotando `2026-12-01`. Se deshace volviendo a `after > before`, con otra versión y otra migración.

### Lo que deja de valer del motor

Dormida, la media de las necesidades ahora sube mientras la energía no está llena (la energía gana 12 por hora y las otras cuatro pierden 8,5 juntas), antes bajaba. Lo que importa a la enfermedad sigue cierto: entre dos acciones la media nunca baja de 20 y vuelve a subir, así que quien la marca sigue siendo la siguiente acción. Con las tasas nuevas la media sube dormida, y por eso la propiedad «la media nunca sube» se sustituye por tres: despierta, la media solo baja; dormida, sube con la energía; y dormida, desde una media de 20 o más, nunca baja de 20.

## Evidencia

Simulación del motor real, siete días, un cuidador que rellena lo que está por debajo de 75 y da tres caricias en cada visita, con comida y actividad neutras. «Antes» son las cifras de la auditoría. «Ahora» se midió con el motor tal como queda en este ADR, en dos arranques: con la primera noche despierta, como en la auditoría, y con la rutina ya en marcha (dormida a 80 desde el domingo). Los scripts de la simulación no están en el repositorio.

| Perfil | Antes | Ahora, primera noche despierta | Ahora, rutina en marcha |
| -- | -- | -- | -- |
| Atento: 8:00, 14:00 y 22:30, dormida de noche | 25 % feliz, 50 % triste; «necesito dormir antes de jugar» 8 veces por semana | 64 % feliz, 11 % triste; 3 veces | 76 % feliz, 0 % triste; ninguna |
| Dos visitas: 8:30 y 21:30 | 60 % triste | 22 % triste | 13 % triste |
| Atento que olvida el día 3 y la deja dormida | enferma ese día | no enferma; 14 % triste | no enferma; 4 % triste |
| Una visita al día, a las 21:00, y la duerme | n. d. | 21 % triste y 19 % enferma (el primer día, despierta desde el domingo) | 2 % triste, nunca enferma |
| Una visita al día, a las 8:00, y no la duerme | n. d. | 87 % enferma | 85 % enferma |

Según la auditoría, curar desde todo a 0 pasa de unas 4,7 horas de sueño a unas 3,3.

El 7 % triste de la auditoría salió de una variante que además quita la energía del suelo de «triste»: el cansancio dejaba de entristecerla. Esa regla no se adopta: el [glosario](../../GLOSSARY.md) dice que una necesidad muy baja deja a la mascota como mucho triste, la energía incluida. Con las reglas del motor tal como quedan, el atento da:

- **11 % triste y 64 % feliz** si arranca la semana con la primera noche despierta (la simulación de la auditoría: la mañana del segundo día la encuentra triste, con la diversión a 0; desde el tercer día ninguna mañana está triste).
- **0 % triste y 76,5 % feliz** con la rutina ya en marcha, es decir, dormida a 80 desde el domingo por la noche: el estado normal de quien la duerme cada noche.

`packages/domain/tests/test_attentive_week.py` guarda la intención con la segunda: ni una mañana triste ni enferma y, como mucho, un 10 % del tiempo triste o enferma. No está ajustado para pasar: con el arranque despierto el 10 % no se cumpliría por un punto.

## Alternativas descartadas

- **Una noche aún más suave** (higiene, diversión y cariño a −1 por hora): dejarla dormida todo el día salía casi gratis.
- **Que la energía baja no la entristezca:** contradice el glosario, no se hace.
- **Cambiar el umbral de enfermar:** se queda en media por debajo de 20.
- **Que se duerma sola al llegar a 0 de energía, que repetir la misma comida canse y que las cosquillas den diversión:** fuera de la v1 (spec TWO-112).

## Riesgos

- **Cuidar menos sale más barato, y con la rutina en marcha casi gratis si la duermes.** Una visita al día a las 21:00, en la que la duermes, la deja triste el 2 % del tiempo y nunca enferma; lo que sí cuesta es no dormirla (una visita a las 8:00 sin dormirla la deja enferma el 85 % del tiempo) y no tener la rutina (el 21 % triste y el 19 % enferma del primer día). Es el precio de que cuidar bien se note; si resulta demasiado barato, se sube la caída dormida en un ADR nuevo.
- **Los números salen de una simulación con un cuidador inventado.** Con una pareja real pueden moverse; son números de partida y se cambian con un ADR y un `RULES_VERSION` nuevos.
- **Los eventos anteriores** siguen anotando `2026-11-26`: el histórico no se reescribe.

## Cómo se deshace

Se devuelven los números de la tabla a su valor de «Antes» en `needs.py` y `care.py`, se sube `RULES_VERSION` otra vez y una migración nueva reemplaza `app.rules_version()` con esa versión; ninguna migración se borra. Los tests de tasas, de jugar, de curarse y del cariño del gusto dicen cuál es cada número, y `test_attentive_week.py` dejará de pasar: es la señal de que se vuelve al comportamiento anterior.

## Consecuencias

- El glosario recoge el umbral de curarse («Enferma») y que el cariño del gusto solo entra si la necesidad sube al menos un punto («Afinidad»).
- Los tests del dominio que fijaban los números viejos cambian con su motivo en el PR: las tasas, jugar, curarse, el cariño del gusto y la propiedad de la media dormida.
- Esta decisión no toca el front. Las frases del bocadillo, las marcas de la bandeja y el resto de la spec TWO-112 van en sus tickets.
