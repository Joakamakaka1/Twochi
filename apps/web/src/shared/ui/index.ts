// The style base loads with the shared folder, before any component's CSS Module.
import "./tokens.css";
import "./base.css";

export { phrases } from "./phrases";
export { ITEM_ICONS } from "./itemIcons";
export { AFFINITY_FACES } from "./affinityFaces";
export { ACTIVITIES, FOODS } from "./catalogue";
export { failureText } from "./failureText";
export { devTexts, texts } from "./texts";
export { ConfirmAction } from "./ConfirmAction";
export { NoticeProvider, useNotice } from "./Notice";
