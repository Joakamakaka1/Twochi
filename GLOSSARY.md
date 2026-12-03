# Twochi

Juego de mascota virtual para una pareja: cada mascota es una caricatura cariñosa de una de las dos personas y la cuida la otra. Cada término lleva entre paréntesis su identificador en el código.

## Personas

**Pareja** (`Couple`):
Las dos personas que juegan juntas. Es la unidad de aislamiento: nada de una pareja llega a otra.
_Evitar_: grupo, cuenta

**Persona representada** (`represents_user`):
La persona de la pareja a la que caricaturiza una mascota.

**Cuidador** (`caretaker`):
La persona que cuida una mascota: siempre la pareja de la persona representada.
_Evitar_: dueño

**Ficha** (`Persona`):
Lo que el juego sabe de una persona para que su mascota hable como ella: rasgos, gustos y muestras de estilo. Es también la pantalla donde cada persona la escribe, desde la barra inferior, con dos pestañas: «Cómo soy yo» y «Cómo te veo».
_Evitar_: perfil, persona

**Rasgo** (`PersonaTrait`):
Un dato atómico de la ficha, de una frase, con su autor y su perspectiva: lo dice la propia persona o su pareja. Va en una de las categorías fijas: gustos (`likes`), disgustos (`dislikes`), manías (`quirks`), expresiones típicas (`sayings`), rutinas (`routines`), bromas internas (`inside_jokes`), reacciones (`reactions`) y temas sensibles (`sensitive`). Lo edita y lo borra solo quien lo escribió; la persona representada puede desactivar (`is_active`) los que su pareja escribió de ella.

**Perspectiva** (`perspective`):
Quién dice un rasgo de la persona a la que caricaturiza la mascota. «Cómo soy yo» (`self`) es lo que la persona dice de sí misma; «cómo te veo» (`partner`), lo que dice su pareja. Si chocan, gana `self`.

**Tema sensible** (`sensitive`):
Un rasgo que la mascota esquiva con humor suave porque a su persona le duele. Solo lo escribe la propia persona, con perspectiva `self`, y solo lo ve ella.

**Muestra de estilo** (`StyleSample`):
Un mensaje real y corto de una persona, que su mascota toma como ejemplo de cómo escribe. Solo lo ve quien lo pega.

**Lista de altas** (`signup_allowlist`):
Los correos que pueden registrarse, cada uno con su pareja, su nombre visible y la mascota que lo representará. La rellena `just provision` desde un fichero local; fuera de ella nadie se registra.
_Evitar_: lista blanca, invitación

**Pareja de prueba** (`test_couple`):
La pareja ficticia del usuario de humo y de un segundo usuario que nunca entra. Existe para que el humo tenga una mascota que cuidar sin tocar el juego de la pareja real.

**Usuario de humo** (`smoke`):
La única cuenta con contraseña: entra con contraseña y TOTP para la prueba de humo en producción.

## Mascota y cuidado

**Casa** (`Home`):
La pantalla donde vive la mascota que cuidas, con cuatro habitaciones: cocina, baño, dormitorio y salón. Casa abre en la habitación donde la dejaste, también al recargar la página mientras dura la visita (la pestaña); si es la primera vez, en el dormitorio si la mascota duerme y en la cocina si no.

**Mascota** (`Pet`):
El avatar 3D de una persona de la pareja, con sus necesidades, su nivel y su voz.
_Evitar_: avatar, personaje

**Necesidad** (`Need`):
Una de las cinco medidas de 0 a 100 que bajan con el tiempo real: hambre (`hunger`), energía (`energy`), higiene (`hygiene`), diversión (`fun`) y cariño (`affection`).
_Evitar_: stat, barra

**Despierta / dormida** (`asleep`):
El estado de la mascota que decide a qué ritmo cambia cada necesidad. Solo su cuidador la duerme y la despierta; nunca se despierta sola.

**Ánimo** (`Mood`):
El estado visible de la mascota, sacado de la media de sus necesidades: feliz, normal, triste o enferma. Una necesidad muy baja la deja como mucho triste.
_Evitar_: humor, felicidad

**Enferma** (`sick`):
El ánimo más bajo. Empieza cuando la media de las necesidades cae por debajo de 20 y dura hasta que el cuidador devuelve todas a 30 o más, el nivel por debajo del cual la mascota pide algo, aunque la media ya haya subido ([ADR 0024](docs/adr/0024-game-numbers-that-reward-attentive-care.md)). Ponerse enferma (`fell_sick`) y curarse (`healed`) quedan anotados en el evento de la acción que lo provocó. Estar enferma no cambia ninguna regla: solo cómo se ve y lo que dice.

**Bocadillo** (`Bubble`):
Una frase corta que dice la mascota en Casa sin pasar por el chat, según su ánimo, lo que pide y lo que acaba de pasar. Es genérica: la voz de su persona la pone el chat.
_Evitar_: mensaje, turno

**Primera visita** (`firstVisit`):
Mientras una persona no ha hecho ningún cuidado: ningún gusto descubierto, ninguna racha (récord 0) y ella no ha cuidado hoy, aunque su pareja sí (si la pareja solo acarició o bañó, que no deja gusto ni racha, también la ve). El bocadillo se presenta en su voz y explica la casa, «sin probar» y la racha, con sus frases en orden, una cada 8 segundos aproximadamente para que se lean enteras antes del primer cuidado; deja de hacerlo en cuanto hay un cuidado suyo, o antes si una necesidad pide.

**Cosquillas** (`tickle`):
La reacción a muchos toques seguidos sobre la mascota. Solo se ve: no cambia ninguna necesidad.

**Acción de cuidado** (`CareAction`):
Lo que hace el cuidador desde la interfaz para cambiar las necesidades: dar de comer una comida, jugar a una actividad, acariciar, bañar, dormir o despertar.
_Evitar_: interacción

**Rechazo** (`Rejection`):
Por qué el motor no aplica una acción de cuidado: no eres el cuidador (`not_caretaker`), está dormida (`asleep`), ya duerme (`already_asleep`), ya está despierta (`already_awake`) o está demasiado cansada para jugar (`too_tired`). No es un error: la mascota lo anima.

**Caricia efectiva** (`effective`):
Una caricia que sube el cariño al menos un punto. Con tres caricias efectivas en la última hora, la siguiente se acepta pero no sube nada y no cuenta como efectiva; con el cariño ya lleno pasa lo mismo.

**Acción** (`Action`):
Un cambio de estado que el motor valida y aplica. Siempre lo pide el cuidador: desde la interfaz o tocando el botón de una acción propuesta en el chat.

**Catálogo** (`catalog`):
Las comidas y las actividades que el cuidador puede elegir, las mismas para las dos mascotas y versionadas con las reglas del juego. En la v1 todas son gratis e ilimitadas.
_Evitar_: tienda, inventario

**Comida** (`food`):
Un objeto del catálogo que se da en la cocina y sube el hambre.

**Actividad** (`activity`):
Un objeto del catálogo con el que se juega en el salón y sube la diversión.
_Evitar_: juego (es el juego entero)

**Afinidad** (`affinity`):
Cuánto le gusta a una mascota una comida o una actividad, de −2 a 2. La pone la persona a la que representa; lo que no ha puntuado vale 0. Cuanto más le gusta, más sube la necesidad, y lo que le gusta o le encanta también le da cariño, pero solo si la necesidad sube de verdad, **al menos un punto**: con ella ya a 100, o a menos de un punto de 100 (una necesidad «llena» siempre baja un poco), la acción se acepta y no da cariño. Una caricia que sube el cariño menos de un punto se aplica sin efecto y no gasta una de las 3 de la hora.
_Evitar_: preferencia, valoración

**Tus gustos** (`tastes`):
La sección de la pestaña «Cómo soy yo» de la Ficha donde cada persona puntúa, con cinco caras, la afinidad de la mascota que la representa con cada objeto del catálogo. Solo enseña los gustos propios: los de la mascota que cuidas se descubren cuidándola.

**Gusto descubierto** (`discovered`):
Una comida o una actividad que el cuidador ya ha dado a su mascota, con la reacción que vio la última vez. El cuidador no ve la afinidad: la descubre cuidando. Sale del último evento que dio ese objeto, nunca de los gustos puntuados, así que si la persona representada cambia un gusto, la bandeja sigue con la cara vista hasta que se le vuelve a dar. Lo que nunca se ha dado lleva en la bandeja la marca «sin probar», que no dice nada del gusto.

**Asco** (`disgust`):
Lo que hace la mascota con una comida o una actividad que odia (afinidad −2): la acepta, le sube poco la necesidad y lo muestra con una reacción cómica. No es un rechazo: el motor sí aplica la acción.
_Evitar_: rechazo cómico

**Petición** (`asks`):
Cuando una necesidad baja de 30, la mascota la pide en Casa. Ocurre dentro de la app; no es un aviso. Si pide varias, el bocadillo pide primero comida, baño o cariño (la más baja de las tres, y a igualdad la primera en el orden de las necesidades), después jugar, si le queda energía para ello (15 o más), y la cama al final; Casa destaca el anillo de la necesidad que pide el bocadillo (`hintedNeed`), no el de la más baja. Una necesidad que sube no pide, sea cual sea su valor: dormida, la energía sube y no pide.

**Petición suave** (`soft`):
Lo que dice la mascota cuando no está feliz y ninguna necesidad pide: la más baja por debajo de 70, la línea de feliz. Es la primera frase al abrir Casa y tras cada cuidado; después se reparte entre las demás frases que rotan. Solo la dice el bocadillo; no marca el anillo (la petición lo marca desde 30).

**Invitación a la cama** (`bedtime`):
Lo que dice la mascota de noche, de las 21 a las 5, cuando está despierta y no tiene nada que pedir ni petición suave que hacer: la primera frase al abrir Casa y tras cada cuidado invita a acostarla; después se reparte entre las demás frases que rotan. Es una pista: la mascota no se duerme sola.

**Algo que le encante** (`loved`):
Lo que pide la mascota cuando solo le falta cariño y ya ha gastado las caricias de la hora: algo que le guste mucho, sin decir qué (el gusto se descubre cuidando, [ADR 0015](docs/adr/0015-tastes-hidden-by-the-api-not-by-rls.md)).

**Evento** (`PetEvent`):
El registro inmutable de algo que ocurrió a una mascota, del que salen el diario, las rachas y el álbum.

**Nacimiento** (`birth`):
El momento en que nacen las dos mascotas de una pareja: cuando se registra su segunda persona. Nacen despiertas, con las cinco necesidades a 80, y es el primer evento de cada una.

## Conversación y memoria

**Conversación** (`Conversation`):
Una sesión de chat de una persona con una mascota.
_Evitar_: hilo, sesión

**Turno** (`Turn`):
Una respuesta de la mascota en el chat: emoción, animación, texto y acciones propuestas. Llega entero, en JSON, o por eventos (SSE): `estado` con la emoción y el clip, `texto` con lo escrito hasta ahora, y al final `fin` con el turno entero y sus botones, o `reemplazo` con la frase fija en lugar de lo mostrado, si el turno no salió o la guarda cortó lo que iba a decir. Nada es definitivo hasta `fin` ([ADR 0028](docs/adr/0028-the-turn-by-events-the-guard-before-showing-and-a-turn-that-outlives-its-reader.md)).
_Evitar_: mensaje de la IA

**Acción propuesta** (`proposed_actions`):
Lo que la mascota pide en su turno («¿me haces tortilla?»), que llega como un botón («Darle tortilla») para el cuidador. Si lo toca, se aplica como cualquier acción de cuidado, con sus rechazos. El motor solo decide en seco qué botones se muestran: nunca aplica una propuesta en el turno ([ADR 0016](docs/adr/0016-proposed-actions-are-buttons-the-caretaker-taps.md)). Al volver a abrir el chat, la última respuesta conserva los suyos, los usados como «hecho» ([ADR 0029](docs/adr/0029-the-buttons-of-the-last-answer-live-in-the-history-judged-against-the-pet-now.md)).
_Evitar_: acción automática

**Propuesta descartada** (`dropped_actions`):
Una acción propuesta que no llega como botón, con su motivo, anotada en el mensaje de la mascota: el motor la habría rechazado (`refused`, con su rechazo), no habría subido ninguna necesidad (`no_effect`), su objeto no encaja con la acción (`bad_item`), ya había un botón igual (`duplicate`) o pasaba de dos (`over_limit`).

**Resumen de sesión** (`summary`):
El resumen rodante de una conversación, que sustituye en el prompt a los mensajes más antiguos para que la mascota no pierda el hilo.

**Frase fija** (`fallback`):
Lo que dice la mascota cuando el turno no sale (el modelo falla, tarda o rechaza, o se alcanza un tope): una frase escrita de antemano, una por caso, que no cambia nada del juego.

**«Eso no lo diría»** (`feedback`, `not_me`):
La marca que pone una persona en una respuesta de la mascota que no suena a su persona, con una nota opcional. Su contraria es «me encanta» (`love_it`). Cada una queda como un caso para las evals y solo la ve quien la marcó.

**Memoria** (`Memory`):
Una frase atómica que la mascota recuerda de lo que le contaron, con quién la contó y quién puede verla.
_Evitar_: recuerdo (salvo en la pantalla Recuerdos; el resto del uso, reservado al álbum), contexto

**Candidata** (`MemoryCandidate`):
Una memoria como la propone el modelo al extraer, antes de que el código decida si se guarda.

**Reconciliación** (`MemoryChoice`):
Lo que se decide con cada candidata frente a lo que la mascota ya recuerda: añadirla (`add`), sustituir una memoria (`update`), retirar una (`delete`) o nada (`nothing`). Nunca se destruye nada.

**Barrido** (`sweep`):
El trabajo del worker que, cada 15 minutos, encuentra las conversaciones normales sin actividad desde hace más de 20 minutos y sin memorias extraídas, y encola la extracción de cada una.

**Episodio** (`episode`):
La memoria que resume en dos a cuatro frases de qué se habló en una conversación, escrita al extraer las demás.

**Recuerdos** (la pantalla, `Recollections`):
La pantalla donde cada persona ve las memorias que la mascota que cuida guarda de lo que le contó, para compartirlas u olvidarlas, y en solo lectura lo que su pareja compartió con su propia mascota.

**Recordar** (`recall`, `RecallCandidate`, `Recalled`):
Lo que hace la mascota en cada turno del chat normal: busca entre las memorias que puede leer quien le habla las más cercanas a lo que dice (30), las puntúa por parecido, recencia e importancia y se queda con como mucho 8, que entran al prompt como datos. Queda anotado qué memorias se le dieron a cada respuesta (`memory_retrievals`), y solo lo ve quien envió el mensaje. Si no hay ninguna lo bastante parecida, o el servicio de vectores falla, el turno sigue sin recuerdos. El modo espejo no recuerda.

**Olvidar** (`forget`):
Que la persona le pida a la mascota que deje de saber una memoria que ella contó («Olvida esto» en Recuerdos). La memoria se retira y deja de leerla también la pareja si la había compartido; con ella se retiran los mensajes de los que salió (`forgotten_at`), las demás memorias que los citan y el resumen de esa conversación. Los mensajes siguen en el historial de quien los escribió. A los 30 días el barrido borra de verdad toda memoria retirada, también las que descarta la extracción (**purga**). Solo lo decide quien la contó.

**Visibilidad** (`visibility`):
Quién puede ver una memoria: solo quien la contó (`speaker`) o los dos (`couple`). Pasar una memoria de `speaker` a `couple` es **compartirla**, y volver, **dejar de compartirla**: solo lo decide quien la contó.

**Modo espejo** (`mirror`):
Chatear con tu propia mascota para comprobar que suena a ti con tu Ficha de ahora; se abre desde «Cómo soy yo» con «Prueba cómo suenas», en la misma hoja del chat. El servidor lo decide por quién eres respecto a la mascota (el cuidador chatea en `normal`; la persona a la que representa, en `mirror`). Tiene su propio historial, no escribe memorias ni cambia el juego, no da botones, y cada respuesta se puede marcar con «Eso no lo diría yo» (`not_me`) o «Suena a mí» (`love_it`), que se guardan con origen `mirror`.

**Diario** (`DiaryEntry`):
El resumen corto del día de una mascota, sin lo privado de quien lo contó.

## Vínculo de pareja

**Recado** (`Errand`):
Un mensaje que una persona pide a su mascota que lleve a la de su pareja, entregado con la voz de la mascota.
_Evitar_: mensaje, nota

**Regalo**:
Un objeto de la tienda que una persona envía a la mascota de su pareja.

**Racha** (`streak`):
Días seguidos en que los dos han cuidado a su mascota. Un día cuenta para una persona si hizo al menos una acción de cuidado aplicada ese día, desde la interfaz o el chat: ni los rechazos ni lo que hace el sistema cuentan. El día es el natural de la pareja, en su zona horaria y con corte a medianoche; el cambio de hora no lo parte ni lo repite. No hay día de gracia: un día ya terminado en que uno de los dos no cuidó rompe la racha. El día de hoy no la rompe mientras no termine: la racha actual es la que acaba ayer, y suma hoy cuando los dos ya han cuidado. La mejor racha es la más larga que ha tenido la pareja en todo su historial, nunca menor que la actual. El estado de hoy se dice desde quien mira: hoy ya cuenta, te falta a ti, le falta a tu pareja o os falta a los dos (el tipo `TodayState`, con los valores `counted`, `you_missing`, `partner_missing` y `both_missing`); la mejor racha es `best`. La racha que acabó (`ended`) es la longitud de la que se rompió ayer: terminó anteayer y ayer no contó; vale 0 en cualquier otro caso, así que Casa la dice solo el día siguiente a romperse. El récord a batir (`to_beat`) es la más larga de las rachas que terminaron antes de la actual; vale 0 mientras no ha habido ninguna, y no cambia porque hoy cuente ni porque la actual ya lo supere. El momento de la racha es lo que la relectura de Casa hace notar: que hoy acaba de contar o que se acaba de batir el récord, es decir, que la actual pasa el récord a batir (`streakMoment`, en el front); ese día y no los siguientes, y nunca la primera racha de la pareja. La mascota lo dice en su bocadillo después del último cuidado (4 segundos de resultado y luego 4 de racha; si llega otro cuidado, o unas cosquillas, mientras espera o mientras lo dice, vuelve a esperar a que acabe y dura sus 4 segundos enteros) y, al abrir Casa sin ningún cuidado en curso, es lo primero que se ve. Cuenta como dicho solo cuando el bocadillo lo enseña de verdad, y se dice una sola vez por mascota y día natural del dispositivo, aunque Casa se monte otra vez o se recargue la página; la insignia enseña el récord solo cuando es mayor que la racha actual o, sin racha en marcha, que la que acabó. Se calcula al leer, de los eventos.

**Monedas** (`coins`):
La moneda del juego, que se gana cuidando, jugando y con misiones.

**Aviso** (`notification`):
Una notificación push programada, por ejemplo cuando una necesidad cruza un umbral.

**Álbum** (`album`):
Momentos destacados guardados: frases graciosas, primeros regalos.
