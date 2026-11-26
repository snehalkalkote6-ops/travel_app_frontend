/* eslint-disable */
/**
 * Generated from contracts/agents/places.json via `npm run gen:types`. Do not edit manually.
 */

export interface PlacesSuggestResponse {
  suggestions: {
    place_id: string;
    name: string;
    city?: "pune" | "mumbai" | "nashik";
    lat: number;
    lon: number;
  }[];
}
