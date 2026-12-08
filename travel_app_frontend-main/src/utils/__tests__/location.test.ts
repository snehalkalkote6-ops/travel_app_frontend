import { Platform } from 'react-native';
import {
  detectCurrentGps,
  haversineDistanceM,
  mentionsCurrentLocation,
} from '@/utils/location';

describe('location utilities', () => {
  it('detects explicit current location phrases', () => {
    expect(mentionsCurrentLocation('use my current location to go to tathawade')).toBe(true);
    expect(mentionsCurrentLocation('from here to jspm college')).toBe(true);
    expect(mentionsCurrentLocation('from swargate to coep')).toBe(false);
  });

  it('computes distance between Narhe and Tathawade (> 3 km)', () => {
    const narhe = { lat: 18.4445, lon: 73.8329 };
    const tathawade = { lat: 18.6196, lon: 73.7447 };
    expect(haversineDistanceM(narhe, tathawade)).toBeGreaterThan(3000);
  });

  it('uses browser navigator.geolocation on web when requesting permission', async () => {
    const origOs = Platform.OS;
    const origGeo = navigator.geolocation;
    Object.defineProperty(Platform, 'OS', { value: 'web', configurable: true });
    Object.defineProperty(navigator, 'geolocation', {
      configurable: true,
      value: {
        getCurrentPosition: jest.fn((success: PositionCallback) =>
          success({
            coords: {
              latitude: 18.6205,
              longitude: 73.7466,
              accuracy: 15,
              altitude: null,
              altitudeAccuracy: null,
              heading: null,
              speed: null,
            },
            timestamp: Date.now(),
          } as GeolocationPosition)
        ),
      },
    });

    try {
      const gps = await detectCurrentGps(true);
      expect(gps.denied).toBe(false);
      expect(gps.coords).toEqual({ lat: 18.6205, lon: 73.7466 });
    } finally {
      Object.defineProperty(Platform, 'OS', { value: origOs, configurable: true });
      Object.defineProperty(navigator, 'geolocation', { value: origGeo, configurable: true });
    }
  });
});
