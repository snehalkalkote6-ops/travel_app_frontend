import * as Location from 'expo-location';
import { Platform } from 'react-native';
import type { LatLon } from '@/types';

export interface GpsResult {
  coords: LatLon | null;
  denied: boolean;
}

export async function detectCurrentGps(requestPermission: boolean): Promise<GpsResult> {
  if (Platform.OS === 'web' && typeof navigator !== 'undefined' && navigator.geolocation) {
    try {
      if (!requestPermission && navigator.permissions?.query) {
        const permStatus = await navigator.permissions.query({
          name: 'geolocation' as PermissionName,
        });
        if (permStatus.state !== 'granted') {
          return { coords: null, denied: permStatus.state === 'denied' };
        }
      }
      const coords = await new Promise<LatLon>((resolve, reject) => {
        navigator.geolocation.getCurrentPosition(
          (pos) =>
            resolve({
              lat: pos.coords.latitude,
              lon: pos.coords.longitude,
            }),
          (err) => reject(err),
          { enableHighAccuracy: true, timeout: 7000, maximumAge: 30000 }
        );
      });
      return { coords, denied: false };
    } catch (err: unknown) {
      const code = (err as { code?: number } | null)?.code;
      return { coords: null, denied: code === 1 };
    }
  }

  try {
    const perm = requestPermission
      ? await Location.requestForegroundPermissionsAsync()
      : await Location.getForegroundPermissionsAsync();
    if (perm.status !== 'granted') {
      return { coords: null, denied: perm.status === 'denied' };
    }
    const pos = await Location.getCurrentPositionAsync({});
    return {
      coords: { lat: pos.coords.latitude, lon: pos.coords.longitude },
      denied: false,
    };
  } catch {
    return { coords: null, denied: false };
  }
}

export function mentionsCurrentLocation(text: string): boolean {
  return (
    /\b(current\s+location|my\s+location|where\s+i\s+am|here)\b/i.test(text) ||
    /(माझ[े्या]\s*(लोकेशन|ठिकाण)|मेरा\s*(स्थान|लोकेशन)|मेरी\s*लोकेशन)/.test(text)
  );
}

export function haversineDistanceM(a: LatLon, b: LatLon): number {
  const rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad;
  const dLon = (b.lon - a.lon) * rad;
  const sinLat = Math.sin(dLat / 2);
  const sinLon = Math.sin(dLon / 2);
  const h =
    sinLat * sinLat + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * sinLon * sinLon;
  return 6371000 * 2 * Math.asin(Math.min(1, Math.sqrt(h)));
}
