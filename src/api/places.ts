import { apiRequest } from './client';
import type { Language, PlacesSuggestResponse } from '@/types';

export interface PlacesSuggestParams {
  q: string;
  lang: Language;
  lat: number;
  lon: number;
}

export function suggestPlaces(params: PlacesSuggestParams): Promise<PlacesSuggestResponse> {
  const qs = new URLSearchParams({
    q: params.q,
    lang: params.lang,
    lat: String(params.lat),
    lon: String(params.lon),
  }).toString();

  return apiRequest<PlacesSuggestResponse>(`/v1/places/suggest?${qs}`);
}

