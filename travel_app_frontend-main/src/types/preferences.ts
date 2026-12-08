/* eslint-disable */
/**
 * Generated from contracts/agents/preferences.json via `npm run gen:types`. Do not edit manually.
 */

export interface Preferences {
  weights: {
    time: number;
    cost: number;
    safety: number;
    crowd: number;
    walk: number;
    on_time: number;
  };
  max_walk_m: number;
  language: "en" | "hi" | "mr";
  night_mode: "auto" | "on" | "off";
  voice_replies?: boolean;
}
