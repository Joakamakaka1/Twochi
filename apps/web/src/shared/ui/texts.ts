// Every text the interface shows, in one place: changing or translating them is
// editing this file.

const FAILURE = "Algo ha fallado. Inténtalo de nuevo.";

// The pet a person cares for, by its name; its description until Recuerdos knows the name.
const CARED_PET = "la mascota que cuidas";
const caredPet = (petName: string | null) => petName ?? CARED_PET;
const caredPetFirst = (petName: string | null) => petName ?? "La mascota que cuidas";

export const texts = {
  appName: "Twochi",
  loading: "Cargando…",
  failure: FAILURE,
  retry: "Reintentar",
  // The discreet notice in the frame while the device has no network.
  offline: "Sin conexión",
  // What a failed request says, by kind (`errorKind`): no network, the server down or slow, or
  // the API's own error.
  errors: {
    offline: "Sin conexión. En cuanto vuelva la red, se recupera sola.",
    server: "No hemos podido hablar con el servidor: puede estar caído o ir lento. Prueba en un rato.",
    api: FAILURE,
  },
  // «Tus gustos», a section of the Ficha: each person rates the pet that represents them
  // (GLOSSARY.md, «Afinidad»).
  tastes: {
    title: "Tus gustos",
    intro: "Tu mascota es como tú. Dile qué te gusta: tu pareja lo descubrirá cuidándola.",
    kinds: { food: "Comidas", activity: "Actividades" },
    faces: { "-2": "Lo odio", "-1": "No me gusta", "0": "Me da igual", "1": "Me gusta", "2": "Me encanta" },
    // What is announced once a rating is saved; the face comes in lower case.
    saved: (item: string, face: string) => `Guardado: ${item}, ${face.toLocaleLowerCase("es")}`,
  },
  // Every confirmation (borrar un rasgo, olvidar un recuerdo, cerrar sesión) asks the same way: the
  // question, the safe answer first with this one word, then «Sí, …».
  confirm: { keep: "Mejor no" },
  // The bar at the bottom: the screens of the app, also the name of each in the tab's title.
  nav: {
    label: "Pantallas",
    screens: { home: "Casa", persona: "Ficha", memories: "Recuerdos" },
  },
  // Recuerdos (GLOSSARY.md, «Recuerdos»): what the pet keeps of what its caretaker told it,
  // and what the partner shared with their own pet. Two pets are in it and they are told apart
  // by words: the one the person cares for, by its name (`petName`, null while it is not known),
  // and «tu mascota», the one that is the person's own caricature, cared for by their partner.
  memories: {
    title: "Recuerdos",
    intro: (petName: string | null) =>
      `${caredPetFirst(petName)} guarda lo que le has contado. Es privado: solo lo ves tú hasta que decidas compartirlo, y puedes pedirle que lo olvide.`,
    mine: {
      title: (petName: string | null) => `Lo que le has contado a ${caredPet(petName)}`,
      empty: (petName: string | null) =>
        `${caredPetFirst(petName)} todavía no recuerda nada de lo que le has contado. Cuando charles con ${caredPet(petName)}, lo importante irá apareciendo aquí.`,
    },
    shared: {
      title: "Lo que tu pareja ha compartido con tu mascota",
      intro: "Lo que tu pareja ha querido que sepa tu mascota, la que es tu caricatura. Aquí solo se lee.",
      empty: "Tu pareja aún no ha compartido nada con tu mascota.",
    },
    states: { private: "Solo tú", shared: "Compartido con tu pareja" },
    share: "Compartir",
    unshare: "Dejar de compartir",
    shareNamed: (content: string) => `Compartir «${content}» con tu pareja`,
    unshareNamed: (content: string) => `Dejar de compartir «${content}»`,
    // Forgetting asks first, in the memory's own place, as every confirmation does.
    forget: "Olvida esto",
    forgetNamed: (content: string) => `Olvidar «${content}»`,
    forgetQuestion: (content: string) => `¿Olvidar «${content}»?`,
    // Forgetting an episode forgets the facts of its conversation, and forgetting a fact takes the
    // episode of its conversation with it, so one text tells it for both kinds: the API does not say
    // the kind of a memory.
    forgetHint: (petName: string | null) =>
      `${caredPetFirst(petName)} dejará de recordarlo y también olvidará lo demás que salió de esa conversación. Si lo compartiste, tu pareja tampoco lo verá. Seguirá en tu historial del chat.`,
    confirmForget: "Sí, olvidar",
    // Said in the status region once the API has stored the change.
    notices: {
      shared: "Compartido con tu pareja.",
      unshared: "Ahora solo lo ves tú.",
      forgotten: (petName: string | null) => `${caredPetFirst(petName)} ya no lo recuerda.`,
    },
    gone: "Ese recuerdo ya no está disponible para cambiarlo. La lista se ha actualizado.",
  },
  // The Ficha (GLOSSARY.md, «Ficha», «Rasgo» and «Perspectiva»).
  persona: {
    title: "Tu ficha",
    tabs: { me: "Cómo soy yo", partner: "Cómo te veo" },
    sections: {
      mine: "Tus rasgos",
      aboutMeByPartner: "Lo que tu pareja dice de ti",
      aboutPartnerByMe: "Lo que dices de tu pareja",
      aboutPartnerByThem: "Lo que tu pareja dice de sí",
    },
    // The short help that asks for concrete traits.
    hint: "Escribe cosas concretas, de una frase: «odia el cilantro» mejor que «es especial con la comida».",
    switchHint: "Si algo no te representa, desactívalo y tu mascota no lo usará.",
    empty: {
      mine: "Aún no has escrito ningún rasgo.",
      aboutMeByPartner: "Tu pareja aún no ha escrito nada de ti.",
      aboutPartnerByMe: "Aún no has escrito nada de tu pareja.",
      aboutPartnerByThem: "Tu pareja aún no ha escrito nada de sí.",
    },
    categories: {
      likes: "Gustos",
      dislikes: "Disgustos",
      quirks: "Manías",
      sayings: "Expresiones típicas",
      routines: "Rutinas",
      inside_jokes: "Bromas internas",
      reactions: "Reacciones",
      sensitive: "Temas sensibles",
    },
    sensitiveNote: "Solo lo ves tú. Tu mascota lo esquivará con humor.",
    category: "Categoría",
    content: "Rasgo",
    add: "Añadir",
    edit: "Editar",
    save: "Guardar",
    cancel: "Cancelar",
    delete: "Borrar",
    editing: (content: string) => `Editar «${content}»`,
    deleting: (content: string) => `Borrar «${content}»`,
    // Deleting asks first, in the item's own place, as every confirmation does.
    deleteQuestion: (content: string) => `¿Borrar «${content}»?`,
    confirmDelete: "Sí, borrar",
    // What is announced once a write is saved (role="status"). The text goes after a colon and
    // without quotation marks of its own: it may carry guillemets, and they would nest.
    saved: {
      traitAdded: (content: string) => `Rasgo añadido: ${content}`,
      traitEdited: (content: string) => `Rasgo guardado: ${content}`,
      traitDeleted: (content: string) => `Rasgo borrado: ${content}`,
      traitOn: (content: string) => `Tu mascota usará: ${content}`,
      traitOff: (content: string) => `Tu mascota ya no usará: ${content}`,
      sampleAdded: (content: string) => `Muestra añadida: ${content}`,
      sampleDeleted: (content: string) => `Muestra borrada: ${content}`,
    },
    switchLabel: (content: string) => `Usar «${content}»`,
    active: "Activo",
    inactive: "Desactivado",
    switchedOffByPartner: "Tu pareja lo ha desactivado",
    // What the Ficha says when the API refuses another trait: the text stays in the box.
    traitsFullFailure:
      "Ya has escrito el máximo de rasgos sobre esta persona. Borra alguno para añadir otro; lo que has escrito sigue en el campo.",
    draftProblems: {
      empty: "Escribe el rasgo antes de guardarlo.",
      too_long: (max: number) => `Un rasgo es una frase: como mucho ${String(max)} caracteres.`,
    },
    // Style samples (GLOSSARY.md, «Muestra de estilo»): only their author sees them.
    samples: {
      title: "Cómo escribes",
      hint: "Pega mensajes reales y cortos tuyos, tal como los escribes. Solo los ves tú; tu mascota los usa para imitar cómo escribes, no para citarlos.",
      empty: "Aún no has pegado ninguna muestra.",
      label: "Mensaje",
      count: (count: number, max: number) => `${String(count)} de ${String(max)} muestras`,
      full: (max: number) => `Ya tienes ${String(max)}, el máximo. Borra una para añadir otra.`,
      fullFailure: "Ya tienes el máximo de muestras. Borra una para añadir otra.",
      deleting: (content: string) => `Borrar la muestra «${content}»`,
      deleteQuestion: (content: string) => `¿Borrar la muestra «${content}»?`,
      draftProblems: {
        empty: "Pega el mensaje antes de guardarlo.",
        too_long: (max: number) => `Una muestra es un mensaje corto: como mucho ${String(max)} caracteres.`,
      },
    },
    // What the Ficha still needs for the pet to sound like its person.
    missing: {
      title: "Para que tu mascota suene a ti",
      traits: (count: number) =>
        count === 1 ? "Falta 1 rasgo tuyo" : `Faltan ${String(count)} rasgos tuyos`,
      samples: (count: number) =>
        count === 1 ? "Falta 1 muestra de estilo" : `Faltan ${String(count)} muestras de estilo`,
      done: "Tu ficha ya tiene lo que tu mascota necesita para sonar a ti.",
    },
    // The way into the mirror (GLOSSARY.md, «Modo espejo»), in «Cómo soy yo».
    mirror: {
      open: "Prueba cómo suenas",
      hint: "Habla con tu mascota como lo haría tu pareja y comprueba si suena a ti con tu ficha de ahora. Nada de lo que digas se recuerda ni cambia a tu mascota.",
    },
  },
  // The chat of the person a pet represents with it, in the same sheet (GLOSSARY.md,
  // «Modo espejo»): the pet has no name here, as the Ficha does not carry it.
  mirror: {
    petName: "Tu mascota",
    title: "Así suena tu mascota",
    empty: "Escribe algo, como lo haría tu pareja, y mira cómo te responde tu mascota.",
    placeholder: "Escribe como lo haría tu pareja…",
    thinking: "Tu mascota está pensando…",
    marks: {
      group: "¿Suena a ti?",
      verdicts: { not_me: "Eso no lo diría yo", love_it: "Suena a mí" },
    },
  },
  // The chat over Casa (GLOSSARY.md, «Conversación» and «Turno»).
  chat: {
    open: (petName: string) => `Hablar con ${petName}`,
    title: (petName: string) => `Charla con ${petName}`,
    close: "Cerrar",
    expand: "Ampliar la charla",
    empty: (petName: string) => `Escribe algo a ${petName} para empezar.`,
    label: "Tu mensaje",
    placeholder: (petName: string) => `Escribe a ${petName}…`,
    send: "Enviar",
    count: (count: number, max: number) => `${String(count)}/${String(max)}`,
    thinking: (petName: string) => `${petName} está pensando…`,
    you: "Tú",
    unanswered: "Sin respuesta",
    waiting: "Esperando respuesta…",
    tooLong: "Tu mensaje es demasiado largo: acórtalo un poco.",
    unavailable: "El chat no está disponible ahora mismo.",
    // A message that did not get through: it stays in the field.
    errors: {
      offline: "Sin conexión: tu mensaje no se ha enviado. Sigue en el campo para cuando vuelva la red.",
      server:
        "El servidor no responde y puede que tu mensaje no haya llegado. Mira la charla y, si no está, envíalo otra vez.",
    },
    // The pet's reaction to what was said, in the sheet when the sheet covers the pet: an icon
    // for the eye and the emotion in words for a screen reader.
    feels: (petName: string, emotion: string) => `Reacción de ${petName}: ${emotion}`,
    emotions: {
      happy: { icon: "😊", words: "alegría" },
      sad: { icon: "😢", words: "tristeza" },
      angry: { icon: "😠", words: "enfado" },
      surprised: { icon: "😮", words: "sorpresa" },
      calm: { icon: "😌", words: "calma" },
      sleepy: { icon: "😴", words: "sueño" },
    },
    // Earlier messages of the history, read a page at a time.
    older: "Ver mensajes anteriores",
    olderLoading: "Cargando mensajes anteriores…",
    // What the pet asks of its caretaker, as buttons under its answer (GLOSSARY.md, «Acción
    // propuesta»). The item comes in lower case.
    proposals: {
      feed: (item: string) => `Darle ${item}`,
      play: (item: string) => `Jugar: ${item}`,
      pet: "Acariciarle",
      bathe: "Bañarle",
      sleep: "A dormir",
      wake: "Despertarle",
      // What a button says once tapped; the pet's own words come from Casa's bubble.
      done: (label: string) => `${label}: hecho`,
      refused: (label: string) => `${label}: ahora no puede ser`,
    },
    // «Eso no lo diría» and «me encanta» on the pet's answers.
    marks: {
      group: (petName: string) => `¿Cómo ha sonado ${petName}?`,
      verdicts: { not_me: "Eso no lo diría", love_it: "Me encanta" },
      note: "Nota (opcional)",
      save: "Guardar",
      cancel: "Cancelar",
    },
  },
  auth: {
    // Under the name, on the sign-in screen: what Twochi is, for whoever has not heard of it.
    tagline: "Una mascota virtual para dos: cada persona cuida de la mascota que es la caricatura de su pareja.",
    signInWithGoogle: "Entrar con Google",
    sessionExpired: "Tu sesión ha caducado, vuelve a entrar",
    enrollTitle: "Protege tu cuenta",
    enrollSteps:
      "Añade Twochi a tu aplicación de autenticación y escribe el código de 6 cifras que te muestre.",
    enrollOpenApp: "Abrir en la app de autenticación",
    enrollQrHint: "¿Entras desde otro dispositivo? Escanea este código QR con tu aplicación de autenticación.",
    enrollQrAlt: "Código QR para tu aplicación de autenticación",
    enrollSecret: "Si no se abre, copia esta clave y pégala en la aplicación:",
    enrollCopy: "Copiar clave",
    enrollCopied: "Clave copiada",
    enrollCopyFailed: "No se ha podido copiar. Mantén pulsada la clave para copiarla.",
    verifyTitle: "Verifica que eres tú",
    verifySteps: "Escribe el código de 6 cifras de tu aplicación de autenticación.",
    code: "Código de 6 cifras",
    submitCode: "Verificar",
    codeProblems: {
      malformed: "El código tiene 6 cifras.",
      wrong_code: "Ese código no es correcto. Mira el que muestra ahora tu aplicación y vuelve a intentarlo.",
    },
    signOut: "Cerrar sesión",
    signOutAsk: "¿Cerrar sesión?",
    signOutWarning: "Para volver a entrar necesitarás el código de tu aplicación de autenticación.",
    signOutConfirm: "Sí, cerrar sesión",
  },
  care: {
    caringFor: (petName: string) => `Cuidas a ${petName}`,
    petArrivesWithPartner: "Tu mascota llegará cuando tu pareja se una.",
    moods: { happy: "Feliz", normal: "Normal", sad: "Triste", sick: "Con malestar" },
    moodIs: (mood: string) => `Ánimo: ${mood}`,
    // The 3D figure, for screen readers; petting it has its own button.
    petFigure: (petName: string) => `${petName} en su casa`,
    // The couple's streak (GLOSSARY.md, «Racha»): the days in a row both have cared.
    streakDays: (days: number) => (days === 1 ? "1 día seguido" : `${String(days)} días seguidos`),
    streakStart: "Empezad vuestra racha",
    // After a streak that ended, with a record to beat.
    streakRestart: "A por otra racha",
    // The day after one broke: how long it was.
    streakEnded: (days: number) => `Se acabó la racha de ${days === 1 ? "1 día" : `${String(days)} días`} · ¡a por otra!`,
    // Told to a screen reader once, when today has just counted or the record was beaten,
    // with the streak's days.
    streakCountedNow: (streak: string) => `¡Hoy ya cuenta para la racha! ${streak}`,
    streakRecordNow: (streak: string) => `¡Récord de racha batido! ${streak}`,
    // The best the couple ever had, after the current one.
    streakBest: (days: number) => `· récord ${String(days)}`,
    // Today, from the side of the person looking.
    streakToday: {
      counted: "Hoy ya cuenta",
      you_missing: "Te falta cuidar hoy",
      partner_missing: "A tu pareja le falta cuidar hoy",
      both_missing: "Hoy os falta cuidar",
    },
    asleep: "Durmiendo",
    needsTitle: "Necesidades",
    needs: { hunger: "Hambre", energy: "Energía", hygiene: "Higiene", fun: "Diversión", affection: "Cariño" },
    // After a care action: what it raised, read out once (the «+N» over the stage are drawing).
    raisedNeed: (need: string, amount: number) => `${need} +${String(amount)}`,
    raisedNeeds: (list: string) => `Sube: ${list}`,
    // Over a need under 30: the pet asks for it. No article, so it reads the same for «Hambre» and «Cariño».
    asksFor: "pide",
    // Read out after the need's name when several ask and this is the one Casa highlights:
    // «Hambre es lo que más pide», «Cariño es lo que más pide». No article that has a gender.
    asksForMost: "es lo que más pide",
    roomsTitle: "Habitaciones",
    rooms: { kitchen: "Cocina", bathroom: "Baño", bedroom: "Dormitorio", living_room: "Salón" },
    actions: {
      feed: "Dar de comer",
      play: "Jugar",
      pet: "Acariciar",
      bathe: "Bañar",
      sleep: "Dormir",
      wake: "Despertar",
    },
    // The catalogue (GLOSSARY.md, «Catálogo»): the foods and the activities.
    items: {
      tortilla: "Tortilla",
      paella: "Paella",
      pizza: "Pizza",
      burger: "Hamburguesa",
      sushi: "Sushi",
      pasta: "Pasta",
      tacos: "Tacos",
      salad: "Ensalada",
      broccoli: "Brócoli",
      strawberries: "Fresas",
      ice_cream: "Helado",
      chocolate: "Chocolate",
      ball: "Pelota",
      video_games: "Videojuegos",
      dance: "Bailar",
      reading: "Leer",
      drawing: "Dibujar",
      puzzle: "Puzle",
    },
    trays: { feed: "¿Qué le das de comer?", play: "¿A qué jugáis?" },
    closeTray: "Cerrar",
    // On an item in its tray, the reaction seen the last time it was given
    // (GLOSSARY.md, «Gusto descubierto»): its face, and this for screen readers.
    seen: { "2": "le encanta", "1": "le gusta", "0": "le da igual", "-1": "no le gusta", "-2": "le da asco" },
    seenItem: (item: string, seen: string) => `${item}, ${seen}`,
    // On an item in its tray never given: shown as it is, and said after its name.
    untried: "sin probar",
  },
} as const;

// The development login. Its own export, so a production build drops it whole.
export const devTexts = {
  title: "Entrar con correo (solo en desarrollo)",
  email: "Correo",
  password: "Contraseña",
  submit: "Entrar con correo",
  wrongCredentials: "Correo o contraseña incorrectos.",
} as const;
