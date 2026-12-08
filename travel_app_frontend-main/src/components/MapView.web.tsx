import 'maplibre-gl/dist/maplibre-gl.css';
import * as maplibregl from 'maplibre-gl';
import type { MapMouseEvent, StyleSpecification } from 'maplibre-gl';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Pressable, StyleSheet, Text, View, type ViewStyle } from 'react-native';
import { env } from '@/config/env';
import { useAppTheme } from '@/theme';
import { CITY_MAP_CENTERS, type SupportedCity } from '@/utils/cities';
import { decodePolylineToLonLat } from '@/utils/polyline';

export interface MapCoordinate {
  lat: number;
  lon: number;
  label?: string;
}

export interface MapViewProps {
  center?: MapCoordinate;
  markers?: MapCoordinate[];
  polyline?: string;
  style?: ViewStyle;
  onSelectLocation?: (coord: MapCoordinate) => void;
}

const DEFAULT_CENTER: MapCoordinate = {
  lat: CITY_MAP_CENTERS.pune.lat,
  lon: CITY_MAP_CENTERS.pune.lon,
  label: CITY_MAP_CENTERS.pune.label,
};

const QUICK_PINS: MapCoordinate[] = [
  { lat: 18.5165, lon: 73.8561, label: 'दगडूशेठ (Dagdusheth, Pune)' },
  { lat: 18.5293, lon: 73.8565, label: 'COEP Pune' },
  { lat: 19.0178, lon: 72.8478, label: 'दादर (Dadar, Mumbai)' },
  { lat: 20.0063, lon: 73.7924, label: 'पंचवटी (Panchavati, Nashik)' },
];

const CITY_KEYS: SupportedCity[] = ['pune', 'mumbai', 'nashik'];

const OSM_RASTER_STYLE: StyleSpecification = {
  version: 8,
  sources: {
    osm: {
      type: 'raster',
      tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
      tileSize: 256,
      attribution: '© OpenStreetMap contributors',
    },
  },
  layers: [
    {
      id: 'osm-tiles',
      type: 'raster',
      source: 'osm',
      minzoom: 0,
      maxzoom: 19,
    },
  ],
};

function resolveMapStyle(): string | StyleSpecification {
  const configured = env.MAP_STYLE_URL?.trim();
  return configured ? configured : OSM_RASTER_STYLE;
}

if (typeof window !== 'undefined' && typeof maplibregl.setWorkerUrl === 'function') {
  maplibregl.setWorkerUrl('/maplibre-gl-worker.mjs');
}

/**
 * Web implementation of MapView powered by maplibre-gl.
 * Keeps the exact same exported interface as src/components/MapView.tsx (native Expo Go fallback).
 */
export function MapView({
  center = DEFAULT_CENTER,
  markers = [],
  polyline,
  style,
  onSelectLocation,
}: MapViewProps) {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const isDark = theme.mode === 'dark';

  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const markerObjsRef = useRef<maplibregl.Marker[]>([]);
  const fellBackRef = useRef(false);

  const [pin, setPin] = useState<MapCoordinate>(center);
  const [mapReady, setMapReady] = useState(false);

  useEffect(() => {
    setPin(center);
  }, [center.lat, center.lon, center.label]);

  const decodedCoords = useMemo(
    () => (polyline ? decodePolylineToLonLat(polyline) : []),
    [polyline]
  );

  // Initialize MapLibre GL map once on mount
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let map: maplibregl.Map;
    try {
      map = new maplibregl.Map({
        container,
        style: resolveMapStyle(),
        center: [center.lon, center.lat],
        zoom: 13,
        attributionControl: { compact: false },
      });
    } catch {
      return;
    }

    mapRef.current = map;

    map.on('load', () => {
      setMapReady(true);
    });

    map.on('error', () => {
      if (!fellBackRef.current) {
        fellBackRef.current = true;
        try {
          map.setStyle(OSM_RASTER_STYLE);
        } catch {
          // Ignore fallback errors in headless/offline environments
        }
      }
    });

    map.on('click', (e: MapMouseEvent) => {
      if (!onSelectLocation) return;
      setPin({
        lat: e.lngLat.lat,
        lon: e.lngLat.lng,
      });
    });

    return () => {
      markerObjsRef.current.forEach((m) => m.remove());
      markerObjsRef.current = [];
      map.remove();
      mapRef.current = null;
      setMapReady(false);
    };
  }, []);

  // Update center when pin changes
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    try {
      map.easeTo({ center: [pin.lon, pin.lat], duration: 300 });
    } catch {
      // Ignore if map already unmounted
    }
  }, [pin.lat, pin.lon]);

  // Render route polyline & stop markers when map is loaded or inputs change
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    markerObjsRef.current.forEach((m) => m.remove());
    markerObjsRef.current = [];

    const sourceId = 'route-polyline-src';
    const layerId = 'route-polyline-layer';

    try {
      if (map.getLayer(layerId)) map.removeLayer(layerId);
      if (map.getSource(sourceId)) map.removeSource(sourceId);

      const lineCoords: Array<[number, number]> =
        decodedCoords.length >= 2
          ? decodedCoords
          : markers.length >= 2
            ? markers.map((m) => [m.lon, m.lat] as [number, number])
            : [];

      if (lineCoords.length >= 2) {
        map.addSource(sourceId, {
          type: 'geojson',
          data: {
            type: 'Feature',
            properties: {},
            geometry: {
              type: 'LineString',
              coordinates: lineCoords,
            },
          },
        });
        map.addLayer({
          id: layerId,
          type: 'line',
          source: sourceId,
          layout: {
            'line-join': 'round',
            'line-cap': 'round',
          },
          paint: {
            'line-color': isDark ? '#4589FF' : '#0F62FE',
            'line-width': 4,
          },
        });
      }

      const bounds = new maplibregl.LngLatBounds();
      let hasBounds = false;

      for (const coord of lineCoords) {
        bounds.extend(coord);
        hasBounds = true;
      }

      const displayMarkers =
        markers.length > 0 ? markers : onSelectLocation ? [pin] : [];

      for (const markerCoord of displayMarkers) {
        const marker = new maplibregl.Marker({
          color: isDark ? '#4589FF' : '#0F62FE',
        }).setLngLat([markerCoord.lon, markerCoord.lat]);

        if (markerCoord.label) {
          marker.setPopup(new maplibregl.Popup({ offset: 18 }).setText(markerCoord.label));
        }

        marker.addTo(map);
        markerObjsRef.current.push(marker);
        bounds.extend([markerCoord.lon, markerCoord.lat]);
        hasBounds = true;
      }

      if (hasBounds && (lineCoords.length >= 2 || markers.length >= 2)) {
        map.fitBounds(bounds, { padding: 36, maxZoom: 15, duration: 300 });
      }
    } catch {
      // Safe no-op if style is still reloading
    }
  }, [mapReady, decodedCoords, markers, pin, onSelectLocation, isDark]);

  return (
    <View
      style={[
        styles.container,
        {
          backgroundColor: theme.colors.surfaceElevated,
          borderColor: theme.colors.border,
        },
        style,
      ]}
      accessibilityLabel={t('map.previewLabel')}
    >
      <div
        ref={containerRef}
        data-testid="maplibre-web-canvas"
        style={{
          width: '100%',
          height: 220,
          borderRadius: 8,
          overflow: 'hidden',
          backgroundColor: isDark ? '#0B0F17' : '#E2E8F0',
          filter: isDark ? 'invert(90%) hue-rotate(180deg) brightness(0.92)' : undefined,
        }}
      />

      <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
        {t('map.pinSummary', {
          lat: pin.lat.toFixed(4),
          lon: pin.lon.toFixed(4),
          label: pin.label ? ` (${pin.label})` : '',
        })}
      </Text>

      <View style={styles.cityRow}>
        {CITY_KEYS.map((cityKey) => {
          const cityCenter = CITY_MAP_CENTERS[cityKey];
          const active =
            Math.abs(pin.lat - cityCenter.lat) < 0.01 &&
            Math.abs(pin.lon - cityCenter.lon) < 0.01;
          return (
            <Pressable
              key={cityKey}
              testID={`map-city-center-${cityKey}`}
              accessibilityRole="button"
              accessibilityLabel={t('map.centerCityLabel', { city: cityCenter.label })}
              onPress={() =>
                setPin({
                  lat: cityCenter.lat,
                  lon: cityCenter.lon,
                  label: cityCenter.label,
                })
              }
              style={[
                styles.cityBtn,
                {
                  backgroundColor: active ? theme.colors.primary : theme.colors.surface,
                  borderColor: active ? theme.colors.primary : theme.colors.border,
                  borderRadius: theme.radii.pill,
                },
              ]}
            >
              <Text
                style={[
                  theme.typography.caption,
                  { color: active ? theme.colors.primaryText : theme.colors.text },
                ]}
              >
                {cityCenter.label}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {onSelectLocation ? (
        <View style={styles.pickerArea}>
          <View style={styles.quickPinsRow}>
            {QUICK_PINS.map((q) => (
              <Pressable
                key={q.label}
                accessibilityRole="button"
                accessibilityLabel={q.label}
                onPress={() => setPin(q)}
                style={[
                  styles.quickPinBtn,
                  {
                    backgroundColor: theme.colors.surface,
                    borderColor: theme.colors.border,
                    borderRadius: theme.radii.pill,
                  },
                ]}
              >
                <Text style={[theme.typography.caption, { color: theme.colors.text }]}>
                  {q.label}
                </Text>
              </Pressable>
            ))}
          </View>
          <Pressable
            testID="mapview-confirm-pin"
            accessibilityRole="button"
            accessibilityLabel={t('map.confirmPin')}
            onPress={() => onSelectLocation(pin)}
            style={[
              styles.confirmBtn,
              { backgroundColor: theme.colors.primary, borderRadius: theme.radii.md },
            ]}
          >
            <Text style={[theme.typography.label, { color: theme.colors.primaryText }]}>
              {t('map.confirmPin')}
            </Text>
          </Pressable>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    borderRadius: 12,
    borderWidth: 1,
    padding: 12,
    alignItems: 'center',
    gap: 8,
  },
  cityRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
    justifyContent: 'center',
  },
  cityBtn: {
    borderWidth: 1,
    paddingHorizontal: 12,
    minHeight: 44,
    justifyContent: 'center',
  },
  pickerArea: {
    width: '100%',
    gap: 8,
  },
  quickPinsRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
    justifyContent: 'center',
  },
  quickPinBtn: {
    borderWidth: 1,
    paddingHorizontal: 12,
    minHeight: 44,
    justifyContent: 'center',
  },
  confirmBtn: {
    minHeight: 48,
    paddingVertical: 10,
    paddingHorizontal: 14,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
