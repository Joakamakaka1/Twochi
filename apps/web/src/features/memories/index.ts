import { lazy } from "react";

// Recuerdos comes in its own chunk, when it is first opened: the app starts on Casa.
export const MemoriesScreen = lazy(() =>
  import("./MemoriesScreen").then((module) => ({ default: module.MemoriesScreen })),
);
