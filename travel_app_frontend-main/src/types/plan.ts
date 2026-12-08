/* eslint-disable */
/**
 * Generated from contracts/agents/plan.json via `npm run gen:types`. Do not edit manually.
 */

export type Language = "en" | "hi" | "mr";
export type CrowdLevel = "Low" | "Medium" | "High";

export interface PlanContract {
  plan_request?: PlanRequest;
  plan_response?: PlanResponse;
}
export interface PlanRequest {
  request_id: string;
  input_type: "text" | "voice" | "form";
  text?: string | null;
  audio_url?: string | null;
  language_hint: Language;
  user_location: LatLon;
  now: string;
  ui_overrides?: {
    weights?: Weights;
    night_mode?: "auto" | "on" | "off";
  };
  form?: {
    origin: PlaceRef;
    destination: PlaceRef;
    depart_after?: string | null;
    constraints?: {
      max_cost_inr?: number;
      arrive_by?: string;
      max_walk_m?: number;
      min_p_on_time?: number;
      modes_allowed?: string[];
    };
  };
}
export interface LatLon {
  lat: number;
  lon: number;
}
export interface Weights {
  time: number;
  cost: number;
  safety: number;
  crowd: number;
  walk: number;
  on_time: number;
}
export interface PlaceRef {
  place_id?: string;
  name: string;
  lat: number;
  lon: number;
}
export interface PlanResponse {
  request_id: string;
  language: Language;
  status: "ok" | "clarify" | "error";
  recommendations: Recommendation[];
  removed: RemovedJourney[];
  next_bus_advice: NextBusAdvice | null;
  what_if: WhatIfOption[];
  latest_safe_departure: string | null;
  explanation_text: string;
  audio_url: string | null;
  transcript?: string | null;
  warnings: string[];
  latency_ms: number;
  clarification_question?: string | null;
  error_message?: string | null;
  parsed_constraints?: {
    max_cost_inr?: number;
    arrive_by?: string;
    max_walk_m?: number;
    depart_after?: string;
  } | null;
}
export interface Recommendation {
  rank: number;
  score: number;
  journey: Journey;
  metrics: JourneyMetrics;
  reasons: string[];
}
export interface Journey {
  journey_id: string;
  legs: Leg[];
  first_mile?: LastMileSegment | null;
  last_mile?: LastMileSegment | null;
}
export interface Leg {
  mode: "walk" | "bus" | "metro" | "train" | "auto" | "cab";
  duration_min: number;
  distance_m?: number;
  depart_time: string;
  arrive_time: string;
  stop_id?: string;
  stop_name?: string;
  from_stop_id?: string;
  from_stop_name?: string;
  to_stop_id?: string;
  to_stop_name?: string;
  lat?: number;
  lon?: number;
  to_lat?: number;
  to_lon?: number;
  route_id?: string;
  route_short_name?: string;
  stops_count?: number;
  polyline?: string;
  cost_inr?: number;
  crowd_level?: CrowdLevel;
}
export interface LastMileSegment {
  mode: "walk" | "auto";
  distance_m: number;
  wait_min: number;
  auto_availability_prob?: number;
  cost_inr?: number;
  is_estimate: boolean;
}
export interface JourneyMetrics {
  time_min_p50: number;
  time_min_p90: number;
  total_cost_inr: number;
  cost_is_estimate: boolean;
  cost_breakdown?: {
    transit_inr?: number;
    first_mile_inr?: number;
    last_mile_inr?: number;
  };
  crowd_level: CrowdLevel;
  crowd_score: number;
  seat_chance: number;
  walk_m: number;
  safety_score: number;
  safety_factors?: string[];
  p_on_time: number;
  accessibility: string;
  model_versions: {
    [k: string]: string | undefined;
  };
}
export interface RemovedJourney {
  journey_id: string;
  summary?: string;
  reason: string;
}
export interface NextBusAdvice {
  decision: "wait" | "take_now";
  wait_min?: number;
  reason_code: string;
  p_on_time_if_wait?: number;
  buses: NextBusOption[];
}
export interface NextBusOption {
  route_id: string;
  route_short_name: string;
  stop_id: string;
  stop_name?: string;
  arrives_in_min: number;
  crowd_level: CrowdLevel;
  seat_chance: number;
}
export interface WhatIfOption {
  scenario: "leave_minus_20" | "leave_now" | "leave_plus_20" | "peak" | "after_peak";
  depart_time: string;
  time_min: number;
  cost_inr: number;
  crowd_level: CrowdLevel;
  p_on_time: number;
}
