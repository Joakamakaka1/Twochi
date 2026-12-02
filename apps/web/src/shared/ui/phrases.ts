import type { Need } from "../api";

// What the pet says in its bubble (GLOSSARY.md, «Bocadillo»): generic phrases, several
// per situation, in the pet's own voice. Next to the texts, so changing or translating
// them is editing this file. Never an adjective with gender: the pet is whoever it
// caricatures.

type Phrases = readonly [string, string, ...string[]];
// What it says while nothing happens changes on its own every few seconds (the bubble's
// rounds), so each situation has at least six phrases: the compiler checks it.
type Resting = readonly [string, string, string, string, string, string, ...string[]];
// A phrase of each part of the day (bubble.ts, dayPart).
type ByDayPart<T> = { morning: T; afternoon: T; night: T };
// A phrase about the food or activity it was given, with its name.
type ItemPhrases = readonly [(item: string) => string, (item: string) => string, ...((item: string) => string)[]];

export const phrases = {
  // After the action that healed it: a celebration.
  healed: [
    "¡Me encuentro genial otra vez!",
    "¡Ya estoy bien! ¡Gracias por cuidarme!",
    "¡Adiós, catarro! ¡Qué bien me siento!",
  ],
  // After the action that left it sick.
  fellSick: ["Uy… no me encuentro nada bien.", "Me duele todo…", "Ay… me siento fatal…"],
  // How it took a food or an activity, by its affinity (GLOSSARY.md, «Afinidad»).
  reactions: {
    food: {
      2: [
        (item) => `¡${item}! ¡Es mi comida favorita!`,
        (item) => `¡Ñam, ñam! ${item}, ¡me encanta!`,
        (item) => `¡${item}! ¡Qué rico, qué rico!`,
      ],
      1: [(item) => `${item}… ¡qué rico!`, () => "¡Ñam! Esto me gusta.", (item) => `${item}, ¡muy bien!`],
      0: [(item) => `${item}… bueno, vale.`, () => "Ni fu ni fa.", () => "Pues… se deja comer."],
      [-1]: [
        (item) => `${item}… no es lo mío.`,
        () => "Mmm… no mucho, la verdad.",
        () => "Me lo como, pero no me encanta.",
      ],
      [-2]: [
        (item) => `¡Puaj! ¿${item}? ¡Qué asco!`,
        () => "¡Bleh! Me lo como, pero ¡qué asco!",
        (item) => `¡Agh! ${item}… ¡nunca más!`,
      ],
    } satisfies Record<number, ItemPhrases>,
    activity: {
      2: [
        (item) => `¡${item}! ¡Es lo que más me gusta!`,
        () => "¡Sí, sí, sí! ¡Otra vez!",
        (item) => `¡${item}! ¡Me encanta!`,
      ],
      1: [(item) => `¡${item}! ¡Qué bien!`, () => "¡Me lo paso bien!", () => "¡Esto mola!"],
      0: [(item) => `${item}… vale, está bien.`, () => "Bueno, no está mal.", () => "Ni fu ni fa."],
      [-1]: [
        (item) => `${item}… no es lo mío.`,
        () => "Mmm… ¿podemos hacer otra cosa?",
        () => "Bueno… si insistes.",
      ],
      [-2]: [
        (item) => `¿${item}? ¡Puaj, qué rollo!`,
        () => "¡Bleh! Lo hago, pero ¡qué asco!",
        (item) => `¡Agh! ${item}… ¡nunca más!`,
      ],
    } satisfies Record<number, ItemPhrases>,
  },
  // Why it did not do it, said with charm (GLOSSARY.md, «Rechazo»).
  rejections: {
    not_caretaker: ["Tú no me cuidas: me cuida tu pareja.", "¡Eh! Que tú no eres quien me cuida."],
    asleep: ["Zzz… déjame dormir… despiértame antes.", "Mmm… cinco minutitos más…", "Zzz… estoy durmiendo…"],
    already_asleep: ["Zzz… si ya estoy durmiendo…", "Ya duermo, ya… zzz."],
    already_awake: ["¡Pero si ya tengo los ojos abiertos!", "¡Ya estoy en pie, de verdad!"],
    too_tired: ["No tengo fuerzas para jugar…", "Uf… estoy sin energía para jugar.", "Necesito dormir antes de jugar…"],
  } satisfies Record<string, Phrases>,
  // Touched or petted while asleep: it grumbles and goes on sleeping.
  grumble: ["Mmm… ¿quién me toca? Zzz…", "Grrr… déjame dormir… zzz.", "Zzz… ahora no… zzz."],
  // The couple's streak (GLOSSARY.md, «Racha»): when today has just counted, when the record
  // has just been beaten (both with the days as the badge writes them, «8 días seguidos»,
  // inside the sentence: «Ya llevamos 8 días seguidos») and,
  // when Casa opens the day after a streak broke, something loving that does not repeat the
  // badge.
  streak: {
    counted: [
      (days: string) => `¡Hoy contamos! Ya llevamos ${days}.`,
      (days: string) => `¡Lo hemos conseguido hoy! Llevamos ${days}.`,
      (days: string) => `¡Qué bien me cuidáis! Ya llevamos ${days}.`,
    ],
    record: [
      (days: string) => `¡Récord! Llevamos ${days}: nunca habíamos llegado tan lejos.`,
      (days: string) => `¡Nuevo récord! Ya llevamos ${days} y lo que nos queda.`,
      (days: string) => `¡Lo hemos superado! Llevamos ${days}, ¡qué orgullo!`,
    ],
    ended: [
      "Ayer no pudo ser, pero no pasa nada. ¡Hoy empezamos de nuevo!",
      "A veces se pasa un día… Hoy volvemos a empezar, ¿vale?",
      "No importa lo de ayer: estoy aquí y me tienes. ¡Vamos otra vez!",
    ],
  } satisfies { counted: ItemPhrases; record: ItemPhrases; ended: Phrases },
  // Many touches in a row (GLOSSARY.md, «Cosquillas»).
  tickles: ["¡Jajaja! ¡Cosquillas no!", "¡Ji, ji, ji! ¡Para, para!", "¡Jajaja! ¡Que me haces cosquillas!"],
  // A petting that raised no affection: enough for now.
  enough: ["Ya vale, ¡que me despeinas!", "Vale, vale, ya está bien de mimos.", "¡Ya vale! Luego más."],
  // A petting that raised no affection while it still lacks it: the hour's limit, and it
  // wants more later.
  petLater: [
    "Mmm… qué gusto. Luego más mimos, ¿vale?",
    "¡Gracias por los mimos! Dame un ratito y luego más.",
    "Ya me has mimado un montón… ¡luego más!",
  ],
  // An action applied that raised nothing, as the need was already full.
  full: {
    feed: ["¡No me cabe nada más!", "¡Mi tripa no da más de sí!", "¡Gracias, pero ya he comido de sobra!"],
    play: ["¡Ya me lo he pasado genial! Luego más.", "¡Uf, por ahora ya he jugado de sobra!", "¡Ya me he divertido un montón!"],
    bathe: ["¡Si ya me he bañado!", "¡Ya huelo de maravilla! Luego más burbujas.", "¡Que ya me he bañado, de verdad!"],
  } satisfies Record<string, Phrases>,
  // The same, when what it was given has a taste that is not neutral: it says what it thinks
  // of it as well, so the taste is not found out in silence (the hated one, comically).
  fullTaste: {
    food: {
      2: [
        (item) => `¡${item}! ¡Me encanta! Pero ya no me cabe nada más.`,
        (item) => `${item}, ¡qué ricura! Qué pena que mi tripa no dé más de sí.`,
      ],
      1: [
        (item) => `${item}, ¡qué rico! Pero ya he comido de sobra.`,
        (item) => `${item}… ¡ñam! Luego más, que ahora no me cabe.`,
      ],
      [-1]: [
        (item) => `${item}… no es lo mío. Y encima ya he comido de sobra.`,
        (item) => `${item}… mmm, ni con hambre, y encima no me cabe.`,
      ],
      [-2]: [
        (item) => `¿${item}? ¡Puaj! Y encima ya he comido de sobra.`,
        (item) => `¡${item}! ¡Agh, qué asco, y encima no me cabe nada!`,
      ],
    } satisfies Record<number, ItemPhrases>,
    activity: {
      2: [
        (item) => `¡${item}! ¡Me encanta! Pero ya he jugado de sobra.`,
        (item) => `¡${item}, qué ganas! Luego más, que ahora ya me he divertido un montón.`,
      ],
      1: [
        (item) => `${item}, ¡qué bien! Pero ya he jugado de sobra.`,
        (item) => `¡${item}! Luego más, que ya me he divertido un montón.`,
      ],
      [-1]: [
        (item) => `${item}… no es lo mío. Y encima ya he jugado de sobra.`,
        (item) => `${item}… mejor luego, que ya he jugado un montón.`,
      ],
      [-2]: [
        (item) => `¿${item}? ¡Puaj! Y encima ya he jugado de sobra.`,
        (item) => `¡${item}! ¡Agh, qué rollo, y encima ya me he divertido de sobra!`,
      ],
    } satisfies Record<number, ItemPhrases>,
  },
  // After an action applied without an item.
  applied: {
    feed: ["¡Ñam!", "¡Qué rico!"],
    play: ["¡Qué divertido!", "¡Otra vez!"],
    pet: ["¡Mmm, qué gustito!", "¡Más mimos!", "¡Me encantan las caricias!"],
    bathe: ["¡Qué fresquito! Huelo de maravilla.", "¡Burbujas, burbujas!", "¡Qué gusto, un baño!"],
  } satisfies Record<string, Phrases>,
  // After waking it, by the time of day.
  woke: {
    morning: ["¡Buenos días!", "¡Uaaah! ¿Ya es de día?", "¡Ya estoy en pie!"],
    afternoon: ["¡Uaaah! ¡Menuda siesta!", "¡Buenas tardes! ¿Cuánto he dormido?", "¡Hola de nuevo! Qué siesta más rica."],
    night: ["¿Ya me despiertas? Si es de noche…", "Mmm… es de noche, pero aquí estoy.", "¡Buenas noches! Ya estoy por aquí."],
  } satisfies ByDayPart<Phrases>,
  // After putting it to sleep, by the time of day.
  slept: {
    morning: ["¿A dormir ahora? Vale… un ratito.", "Un sueñecito de mañana… zzz.", "Mmm… cierro los ojos un momento… zzz."],
    afternoon: ["¡Hora de la siesta! Zzz…", "Una siestecita… zzz.", "A echar una cabezadita… zzz."],
    night: ["Buenas noches… zzz.", "A dormir… hasta luego.", "Qué sueño… zzz."],
  } satisfies ByDayPart<Phrases>,
  // Asleep, whatever else it lacks, by the time of day.
  asleep: {
    morning: [
      "Zzz… ¿ya es de día? Cinco minutitos…",
      "Mmm… zzz… un poquito más de cama…",
      "Zzz… me quedo remoloneando…",
      "Zzz… el sol entra y yo sigo… zzz…",
      "Mmm… zzz… ¿hay prisa?",
      "Zzz… mañanita de sueño… zzz…",
    ],
    afternoon: [
      "Zzz… siestecita…",
      "Zzz… mmm… la mejor siesta…",
      "Zzz… sueño con meriendas… zzz…",
      "Mmm… zzz… cinco minutitos más de siesta…",
      "Zzz… a la sombra… zzz…",
      "Zzz… qué siesta más rica…",
    ],
    night: [
      "Zzz…",
      "Zzz… mmm… zzz…",
      "Zzz… qué sueño más bonito…",
      "Zzz… estrellitas… zzz…",
      "Mmm… zzz… la luna y yo…",
      "Zzz… a gusto… zzz…",
    ],
  } satisfies ByDayPart<Resting>,
  // Asleep and with malestar (sick): it does not dream of snacks. Once every need is 30 or
  // more it says it feels better and that waking it up will be a celebration (waking it
  // heals it); otherwise it says it is not well yet.
  asleepSick: {
    better: [
      "Zzz… ya me encuentro mejor… despiértame y lo celebramos.",
      "Mmm… zzz… creo que ya estoy bien… despiértame y lo celebramos.",
      "Zzz… ya se me pasó… cuando despierte lo celebramos.",
      "Zzz… mmm… me noto mucho mejor… zzz…",
      "Zzz… dormir me ha sentado de maravilla… despiértame, anda.",
      "Mmm… zzz… ya casi me siento otra vez yo… zzz…",
    ],
    unwell: [
      "Zzz… mmm… no me encuentro bien…",
      "Zzz… ay… me duele todo un poquito… zzz…",
      "Mmm… zzz… necesito descansar para ponerme bien…",
      "Zzz… no me encuentro nada bien… zzz…",
      "Zzz… mmm… quédate cerquita, que no me siento bien…",
      "Mmm… zzz… dormir me ayudará a ponerme mejor…",
    ],
  } satisfies Record<"better" | "unwell", Resting>,
  // The first visit of each person, before any care of theirs: it presents the house in its
  // own voice, what is done in each room, what «sin probar» is and what the streak is. It
  // goes in this order, one phrase per round. It never says what it likes (ADR 0015).
  intro: [
    "¡Hola! Esta es mi casa. Fíjate en las habitaciones de abajo.",
    "En la cocina me das de comer, y en el salón, ¡a jugar!",
    "En el baño me das un baño, y en el dormitorio me acuestas cuando tengo sueño.",
    "Lo que pone «sin probar» aún no lo conozco: ¡dámelo y descubrimos qué tal me sienta!",
    "Cuando me falte algo, te lo pediré aquí y se marcará su anillo.",
    "Si tú y tu pareja me cuidáis cada día, ¡empezamos una racha de días seguidos!",
  ],
  // Awake late at night with nothing urgent: it sometimes asks, softly, to go to bed.
  bedtime: [
    "Mmm… ya es tarde, ¿nos vamos a la cama?",
    "Creo que ya es hora de dormir…",
    "Uaaah… ¿y si mañana seguimos?",
    "¿Me acuestas? Se hace tarde…",
  ],
  // Nothing urgent and something in the trays not given yet: it sometimes invites to try
  // it. It never says what it will like (ADR 0015).
  tryNew: [
    "¿Y si pruebo algo nuevo?",
    "Hay cosas que aún no he probado… ¿les damos una oportunidad?",
    "Me da curiosidad lo que todavía no conozco.",
    "¿Y si descubrimos algo nuevo? Me hace ilusión.",
  ],
  // While a care action has failed (the error is on screen): nothing cheerful.
  careTrouble: ["Mmm… no ha salido. ¿Lo probamos otra vez?", "Vaya… eso no ha funcionado.", "Algo no ha ido bien… ¿otra vez?"],
  // Sick: a hint of what it lacks most.
  sick: {
    hunger: [
      "No me encuentro bien… creo que necesito comer.",
      "Me siento fatal… y tengo mucha hambre.",
      "Me duele la tripa… y creo que es de hambre.",
      "Tengo mal cuerpo… ¿algo de comer?",
      "No estoy bien… me sentaría bien comer algo.",
      "Ay… la tripa me suena y me siento fatal.",
    ],
    energy: [
      "No me encuentro bien… necesito dormir.",
      "Me siento fatal… estoy sin fuerzas.",
      "Ay… me pesan los ojos y me duele todo.",
      "Necesito descansar para ponerme bien…",
      "No me encuentro bien… ¿me acuestas?",
      "Uf… sin fuerzas y con mal cuerpo.",
    ],
    hygiene: [
      "No me encuentro bien… necesito un baño.",
      "Me siento fatal… y huelo raro.",
      "Ay… un baño me haría sentir mejor.",
      "No me encuentro bien… necesito agua y jabón.",
      "Me siento fatal… ¿me limpias un poco?",
      "Mal cuerpo… y mejor me baño.",
    ],
    fun: [
      "No me encuentro bien… me aburro muchísimo.",
      "Me siento fatal… ¿jugamos a algo?",
      "Me siento fatal… y para colmo, me aburro.",
      "Ay… ¿me haces compañía? Me aburro.",
      "No me encuentro bien… algo para distraerme ayudaría.",
      "Mal cuerpo… ¿jugamos suavecito?",
    ],
    affection: [
      "No me encuentro bien… necesito mimos.",
      "Me siento fatal… ¿me das un abrazo?",
      "Ay… un mimo me haría sentir mejor.",
      "No me encuentro bien… ¿te quedas conmigo?",
      "Me siento fatal… ¿me acaricias?",
      "Mal cuerpo… necesito cariño.",
    ],
    // Affection is what it lacks most but the hour's pettings are spent: something it loves
    // would cheer it up. It never says what it loves (ADR 0015).
    loved: [
      "No me encuentro bien… algo que me encante me animaría.",
      "Me siento fatal… algo que me guste mucho me vendría bien.",
      "Ay… algo que me chifle me haría sentir mejor.",
      "No estoy bien… ¿y si probamos algo que me encante?",
      "Mal cuerpo… me levantaría el ánimo algo que me guste.",
      "Me siento fatal… una sorpresa que me encante ayudaría.",
    ],
  } satisfies Record<string, Resting>,
  // Nothing under 30 and not happy: a soft request for the need it lacks most, under 70, the
  // line of a happy pet. It is the first phrase on opening Casa and after each care. It does
  // not light the ring (GLOSSARY.md, «Petición»): only the bubble says it.
  soft: {
    hunger: [
      "Mmm… creo que un piquito no me vendría mal.",
      "Se me antoja algo de comer, ¿y a ti?",
      "Pronto me entrará hambre…",
      "¿Picamos algo?",
    ],
    energy: [
      "Me está entrando algo de sueño…",
      "Un descansito no estaría mal.",
      "Mmm… creo que pronto necesitaré una cama.",
      "¿Y si echamos una cabezadita luego?",
    ],
    hygiene: [
      "Creo que un bañito me vendría bien.",
      "Unas burbujitas pronto, ¿no?",
      "¿Y si me doy un remojón luego?",
      "Huelo un poquito a mí… ¿un baño?",
    ],
    fun: [
      "Mmm… ¿y si jugamos un ratito?",
      "Me apetece hacer algo divertido.",
      "Creo que un juego me animaría.",
      "¿Qué tal si nos entretenemos un poco?",
    ],
    affection: [
      "Un mimito no me vendría mal.",
      "Me apetece un poco de cariño.",
      "Mmm… ¿una caricia, cuando puedas?",
      "Un mimo me vendría bien, creo.",
    ],
  } satisfies Record<Need, Phrases>,
  // A need under 30: what it asks for (GLOSSARY.md, «Petición»).
  asks: {
    hunger: [
      "¡Tengo hambre!",
      "Mi tripa hace ruidos…",
      "¿Hay algo de comer?",
      "Mmm… ¿huele a comida por ahí?",
      "¡Me comería cualquier cosa!",
      "Mi tripa pide algo rico…",
    ],
    energy: [
      "Tengo sueño…",
      "Uaaah… necesito dormir.",
      "Se me cierran los ojos…",
      "Qué ganas de una cama…",
      "Me caigo de sueño…",
      "¿Y si descansamos un ratito?",
    ],
    hygiene: [
      "Necesito un baño…",
      "¡Huelo un poco raro!",
      "¿Me bañas?",
      "Unas burbujitas me vendrían genial.",
      "Creo que me hace falta una ducha…",
      "Uf, necesito agua y jabón.",
    ],
    fun: [
      "¡Me aburro!",
      "¿Jugamos a algo?",
      "Qué aburrimiento…",
      "¡Quiero hacer algo divertido!",
      "Se me ocurre un juego… ¿jugamos?",
      "Mmm… no sé qué hacer. ¿Jugamos?",
    ],
    affection: [
      "¿Me das un mimo?",
      "Necesito cariño…",
      "¿Me acaricias?",
      "Un abracito no me vendría mal…",
      "¿Te acercas un poquito?",
      "Me apetece un mimo…",
    ],
    // Affection is what it lacks but the hour's pettings are spent and nothing else is
    // under 30: something it loves would cheer it up, which it never names (ADR 0015).
    loved: [
      "Algo que me encante me animaría…",
      "Me vendría bien algo que me guste mucho.",
      "¿Y si probamos algo que me chifle?",
      "Con algo que me encante se me pasaría el bajón.",
      "Mmm… una sorpresa que me encante me alegraría.",
      "Creo que algo que me guste mucho me levantaría el ánimo.",
    ],
  } satisfies Record<string, Resting>,
  // Nothing urgent: something of its mood.
  moods: {
    happy: [
      "¡Qué bien se está aquí!",
      "¡Hoy es un gran día!",
      "¡Te quiero mucho!",
      "¡Hoy me siento genial!",
      "¡Estar contigo es lo mejor!",
      "¡Ji, ji! ¡Qué felicidad!",
    ],
    normal: [
      "Aquí estoy.",
      "¿Qué hacemos?",
      "Hola, hola.",
      "Tranquilidad total por aquí.",
      "¿Todo bien por ahí?",
      "Mmm… aquí, mirando.",
    ],
    sad: [
      "Hoy no tengo un buen día…",
      "Me siento un poco de bajón…",
      "Estoy un poco triste…",
      "No sé, hoy todo me pesa un poco…",
      "Mmm… hoy me apetece algo de calma.",
      "Mmm… ¿te quedas un ratito conmigo?",
    ],
  } satisfies Record<string, Resting>,
} as const;
