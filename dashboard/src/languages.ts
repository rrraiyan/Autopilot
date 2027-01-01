// The languages a show can be made in, from the same list the engine uses. Bangla and English stand first, as the usual ones.
import LIST from "../../src/autopilot/languages.json";
import { esc } from "./ui";

interface Language { key: string; name: string; native: string; code: string; script: string; full_voice_only?: boolean }
const ALL: Language[] = LIST.languages;

/** A language that can be made; Bangla for anything else. */
export const languageOf = (key: string): string => (ALL.some((x) => x.key === key) ? key : "bangla");
export const fullVoiceOnly = (key: string): boolean => Boolean(ALL.find((x) => x.key === key)?.full_voice_only);
export const languageName = (key: string): string => ALL.find((x) => x.key === key)?.name ?? key;
export const languageSelect = (current = "bangla"): string =>
  `<select name="language">${ALL.map((x) => `<option value="${x.key}"${x.key === current ? " selected" : ""}>${esc(x.name === x.native ? x.name : `${x.name} · ${x.native}`)}</option>`).join("")}</select>`;
