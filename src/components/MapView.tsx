import React, { useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, View, type ViewStyle } from 'react-native';
import { env } from '@/config/env';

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
  lat: 18.5204,
  lon: 73.8567,
  label: 'Pune',
};

const QUICK_PINS: MapCoordinate[] = [
  { lat: 18.5165, lon: 73.8561, label: 'दगडूशेठ (Dagdusheth, Pune)' },
  { lat: 18.5293, lon: 73.8565, label: 'COEP Pune' },
  { lat: 19.0178, lon: 72.8478, label: 'दादर (Dadar, Mumbai)' },
  { lat: 20.0063, lon: 73.7924, label: 'पंचवटी (Panchavati, Nashik)' },
];

/**
 * MapView adapter placeholder for Expo Go and Web.
 * Exported interface matches what @maplibre/maplibre-react-native will consume
 * once switched to a custom dev build in Phase 6.
 */
export function MapView({
  center = DEFAULT_CENTER,
  markers = [],
  polyline,
  style,
  onSelectLocation,
}: MapViewProps) {
  const [pin, setPin] = useState<MapCoordinate>(center);

  return (
    <View style={[styles.container, style]} accessibilityLabel="Map preview">
      <Text style={styles.title}>
        MapView ({Platform.OS === 'web' ? 'Web Fallback' : 'Expo Go Placeholder'})
      </Text>
      <Text style={styles.meta}>
        Pin: {pin.lat.toFixed(4)}, {pin.lon.toFixed(4)}
        {pin.label ? ` (${pin.label})` : ''}
      </Text>
      <Text style={styles.meta}>
        Markers: {markers.length} | Polyline: {polyline ? 'present' : 'none'}
      </Text>

      {onSelectLocation ? (
        <View style={styles.pickerArea}>
          <View style={styles.quickPinsRow}>
            {QUICK_PINS.map((q) => (
              <Pressable
                key={q.label}
                accessibilityRole="button"
                onPress={() => setPin(q)}
                style={styles.quickPinBtn}
              >
                <Text style={styles.quickPinText}>{q.label}</Text>
              </Pressable>
            ))}
          </View>
          <Pressable
            testID="mapview-confirm-pin"
            accessibilityRole="button"
            onPress={() => onSelectLocation(pin)}
            style={styles.confirmBtn}
          >
            <Text style={styles.confirmBtnText}>Confirm map pin</Text>
          </Pressable>
        </View>
      ) : null}

      <Text style={styles.styleUrl} numberOfLines={1}>
        Style: {env.MAP_STYLE_URL}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    minHeight: 160,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#CBD5E1',
    backgroundColor: '#E2E8F0',
    padding: 16,
    justifyContent: 'center',
    alignItems: 'center',
    gap: 6,
  },
  title: {
    fontSize: 15,
    fontWeight: '700',
    color: '#0F172A',
  },
  meta: {
    fontSize: 13,
    color: '#334155',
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
    backgroundColor: '#FFFFFF',
    borderColor: '#94A3B8',
    borderWidth: 1,
    borderRadius: 999,
    paddingHorizontal: 10,
    paddingVertical: 5,
  },
  quickPinText: {
    fontSize: 12,
    color: '#0F172A',
  },
  confirmBtn: {
    backgroundColor: '#0F62FE',
    borderRadius: 8,
    paddingVertical: 10,
    paddingHorizontal: 14,
    alignItems: 'center',
  },
  confirmBtnText: {
    color: '#FFFFFF',
    fontWeight: '600',
    fontSize: 13,
  },
  styleUrl: {
    fontSize: 11,
    color: '#64748B',
    maxWidth: '100%',
  },
});
