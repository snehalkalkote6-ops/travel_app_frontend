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

export interface CityMapCenter {
  city: SupportedCity;
  label: string;
  lat: number;
  lon: number;
}

export const CITY_MAP_CENTERS: Record<SupportedCity, CityMapCenter> = {
  pune: { city: 'pune', label: 'Pune', lat: 18.5204, lon: 73.8567 },
  mumbai: { city: 'mumbai', label: 'Mumbai', lat: 19.076, lon: 72.8777 },
  nashik: { city: 'nashik', label: 'Nashik', lat: 19.9975, lon: 73.7898 },
};

export function getCityCenter(city: SupportedCity = 'pune'): CityMapCenter {
  return CITY_MAP_CENTERS[city];
}

export function getDefaultCenterForCoords(lat?: number, lon?: number): CityMapCenter {
  if (typeof lat === 'number' && typeof lon === 'number') {
    const detected = detectSupportedCity(lat, lon);
    if (detected) return CITY_MAP_CENTERS[detected];
  }
  return CITY_MAP_CENTERS.pune;
}

export function detectSupportedCity(lat: number, lon: number): SupportedCity | null {
  const match = CITY_BOUNDS.find(
    (b) => lat >= b.minLat && lat <= b.maxLat && lon >= b.minLon && lon <= b.maxLon
  );
  return match ? match.city : null;
}

export function isInsideSupportedCities(lat: number, lon: number): boolean {
  return detectSupportedCity(lat, lon) !== null;
}

