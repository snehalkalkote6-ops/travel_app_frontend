import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Platform, Pressable, StyleSheet, Text, View, type ViewStyle } from 'react-native';
import { env } from '@/config/env';
import { useAppTheme } from '@/theme';
import { CITY_MAP_CENTERS, type SupportedCity } from '@/utils/cities';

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

/**
 * Native / Expo Go fallback for MapView (src/components/MapView.web.tsx serves
 * the live maplibre-gl map on web).
 *
 * TODO(MAPLIBRE-NATIVE): When switching from Expo Go to a custom EAS development build:
 * 1. Install `@maplibre/maplibre-react-native` and rebuild native dev client (`npx expo prebuild` / `eas build`).
 * 2. Replace this fallback component's body with `<MapLibreGL.MapView>`, `<MapLibreGL.ShapeSource>`
 *    for `polyline`, and `<MapLibreGL.PointAnnotation>` for `markers` keeping `MapViewProps` unchanged.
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
  const [pin, setPin] = useState<MapCoordinate>(center);

  useEffect(() => {
    setPin(center);
  }, [center.lat, center.lon, center.label]);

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
      <Text style={[theme.typography.label, { color: theme.colors.text }]}>
        MapView ({Platform.OS === 'web' ? t('map.webFallback') : t('map.expoGoFallback')})
      </Text>
      <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
        {t('map.pinSummary', {
          lat: pin.lat.toFixed(4),
          lon: pin.lon.toFixed(4),
          label: pin.label ? ` (${pin.label})` : '',
        })}
      </Text>
      <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
        {t('map.metaSummary', {
          markers: markers.length,
          polyline: polyline ? t('common.yes') : t('common.no'),
        })}
      </Text>

      <View style={styles.cityRow}>
        {CITY_KEYS.map((cityKey) => {
          const cityCenter = CITY_MAP_CENTERS[cityKey];
          const active =
            Math.abs(pin.lat - cityCenter.lat) < 0.01 && Math.abs(pin.lon - cityCenter.lon) < 0.01;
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

      <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]} numberOfLines={1}>
        Style: {env.MAP_STYLE_URL}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    minHeight: 168,
    borderRadius: 12,
    borderWidth: 1,
    padding: 16,
    justifyContent: 'center',
    alignItems: 'center',
    gap: 6,
  },
  cityRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 8,
    justifyContent: 'center',
    marginTop: 2,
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
    marginTop: 6,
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
