import { lazy } from "react";

// The Ficha comes in its own chunk, when it is first opened: the app starts on Casa.
export const PersonaScreen = lazy(() =>
  import("./PersonaScreen").then((module) => ({ default: module.PersonaScreen })),
);
