export type SupportedCity = 'pune' | 'mumbai' | 'nashik';

interface CityBounds {
  city: SupportedCity;
  minLat: number;
  maxLat: number;
  minLon: number;
  maxLon: number;
}

const CITY_BOUNDS: CityBounds[] = [
  { city: 'pune', minLat: 18.30, maxLat: 18.75, minLon: 73.60, maxLon: 74.10 },
  { city: 'mumbai', minLat: 18.85, maxLat: 19.40, minLon: 72.70, maxLon: 73.20 },
  { city: 'nashik', minLat: 19.80, maxLat: 20.15, minLon: 73.60, maxLon: 73.95 },
];

export const DEFAULT_CITY_LOCATION = {
  lat: 18.5204,
  lon: 73.8567,
} as const;

export function detectSupportedCity(lat: number, lon: number): SupportedCity | null {
  const match = CITY_BOUNDS.find(
    (b) => lat >= b.minLat && lat <= b.maxLat && lon >= b.minLon && lon <= b.maxLon
  );
  return match ? match.city : null;
}

export function isInsideSupportedCities(lat: number, lon: number): boolean {
  return detectSupportedCity(lat, lon) !== null;
}

