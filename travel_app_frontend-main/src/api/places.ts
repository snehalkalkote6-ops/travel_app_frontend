import { env } from '@/config/env';
import { adaptPlacesSuggestResponse } from './adapter';
import { apiRequest } from './client';
import type { Language, PlacesSuggestResponse } from '@/types';

export interface PlacesSuggestParams {
  q: string;
  lang: Language;
  lat: number;
  lon: number;
}

export async function suggestPlaces(
  params: PlacesSuggestParams
): Promise<PlacesSuggestResponse> {
  const trimmed = params.q.trim();
  if (!env.USE_MOCK && trimmed.length === 1) {
    return { suggestions: [] };
  }
  const effectiveQ = !env.USE_MOCK && trimmed.length === 0 ? 'Station' : params.q;
  const qs = new URLSearchParams({
    q: effectiveQ,
    lang: params.lang,
    lat: String(params.lat),
    lon: String(params.lon),
  }).toString();

  const raw = await apiRequest<any>(`/v1/places/suggest?${qs}`);
  return env.USE_MOCK
    ? (raw as PlacesSuggestResponse)
    : adaptPlacesSuggestResponse(raw);
}

