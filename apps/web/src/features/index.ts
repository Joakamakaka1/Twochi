// Features (auth, care, chat, couple, shop) are exported from here.
export { AuthGate, createSupabaseAuth, SignOutButton } from "./auth";
export type { AuthPort, SupabaseAuthConfig } from "./auth";
export { careActionMutation, HomeScreen } from "./care";
export type { ChatSlot } from "./care";
export { ChatSheet, mirrorPetName } from "./chat";
export { MemoriesScreen } from "./memories";
export { PersonaScreen } from "./persona";
export type { MirrorSlot } from "./persona";
export { TastesSection } from "./tastes";
