/* eslint-disable */
/**
 * Generated from contracts/agents/config.json via `npm run gen:types`. Do not edit manually.
 */

export interface ConfigResponse {
  feature_flags: {
    show_p_on_time: boolean;
    voice_enabled: boolean;
  };
  default_weights: {
    time: number;
    cost: number;
    safety: number;
    crowd: number;
    walk: number;
    on_time: number;
  };
  supported_cities: ("pune" | "mumbai" | "nashik")[];
}
