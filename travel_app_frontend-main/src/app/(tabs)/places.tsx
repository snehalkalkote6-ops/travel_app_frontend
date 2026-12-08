import { useQuery } from '@tanstack/react-query';
import { router, useLocalSearchParams } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { suggestPlaces } from '@/api';
import { EmptyOrErrorState } from '@/components/EmptyOrErrorState';
import { MapView, type MapCoordinate } from '@/components/MapView';
import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useAppTheme } from '@/theme';
import type { PlaceRef } from '@/types';
import {
  DEFAULT_CITY_LOCATION,
  getDefaultCenterForCoords,
  isInsideSupportedCities,
} from '@/utils/cities';
import { detectCurrentGps, haversineDistanceM } from '@/utils/location';

export default function PlacesScreen() {
  const { t } = useTranslation();
  const theme = useAppTheme();
  const { target } = useLocalSearchParams<{ target?: 'origin' | 'destination' }>();
  const selectionTarget = target === 'origin' ? 'origin' : 'destination';

  const language = usePrefsStore((s) => s.language);
  const recentPlaces = usePlanStore((s) => s.recentPlaces);
  const currentOrigin = usePlanStore((s) => s.origin);
  const setOrigin = usePlanStore((s) => s.setOrigin);
  const setDestination = usePlanStore((s) => s.setDestination);
  const addRecentPlace = usePlanStore((s) => s.addRecentPlace);
  const mapDefaultCenter = getDefaultCenterForCoords(currentOrigin?.lat, currentOrigin?.lon);

  const [queryText, setQueryText] = useState('');
  const [debouncedQuery, setDebouncedQuery] = useState('');
  const [showMapPicker, setShowMapPicker] = useState(false);
  const [locating, setLocating] = useState(false);
  const [locationNotice, setLocationNotice] = useState<string | null>(null);
  const searchCenter =
    currentOrigin && isInsideSupportedCities(currentOrigin.lat, currentOrigin.lon)
      ? { lat: currentOrigin.lat, lon: currentOrigin.lon }
      : DEFAULT_CITY_LOCATION;

  useEffect(() => {
    setQueryText('');
    setDebouncedQuery('');
    setShowMapPicker(false);
    setLocationNotice(null);
  }, [selectionTarget]);

  useEffect(() => {
    setLocationNotice(null);
    const timer = setTimeout(() => {
      setDebouncedQuery(queryText.trim());
    }, 300);
    return () => clearTimeout(timer);
  }, [queryText]);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['places', debouncedQuery, language, searchCenter.lat, searchCenter.lon],
    queryFn: () =>
      suggestPlaces({
        q: debouncedQuery,
        lang: language,
        lat: searchCenter.lat,
        lon: searchCenter.lon,
      }),
    retry: false,
  });

  const returnToPlan = () => {
    router.navigate('/plan');
  };

  const commitPlace = async (place: PlaceRef) => {
    if (selectionTarget === 'origin') {
      setOrigin(place);
    } else {
      setDestination(place);
    }
    await addRecentPlace(place);
    returnToPlan();
  };

  const handleUseMyLocation = async () => {
    setLocationNotice(null);
    setLocating(true);
    try {
      const gps = await detectCurrentGps(true);
      if (!gps.coords) {
        setLocationNotice(t('places.locationDenied'));
        return;
      }
      if (!isInsideSupportedCities(gps.coords.lat, gps.coords.lon)) {
        setLocationNotice(t('errors.outsideCities'));
        return;
      }
      await commitPlace({
        name: t('plan.myLocation'),
        lat: gps.coords.lat,
        lon: gps.coords.lon,
      });
    } finally {
      setLocating(false);
    }
  };

  const handleUseTypedAddress = async () => {
    const q = queryText.trim();
    if (!q) return;
    setLocationNotice(null);
    let suggestions = debouncedQuery === q && data?.suggestions ? data.suggestions : null;
    if (!suggestions) {
      setLocating(true);
      try {
        const res = await suggestPlaces({
          q,
          lang: language,
          lat: searchCenter.lat,
          lon: searchCenter.lon,
        });
        suggestions = res.suggestions;
      } catch {
        suggestions = [];
      } finally {
        setLocating(false);
      }
    }
    if (!suggestions || suggestions.length === 0) {
      setLocationNotice(t('places.addressNotFound', { address: q }));
      return;
    }
    if (suggestions.length >= 2) {
      const first = suggestions[0];
      const second = suggestions[1];
      const distM = haversineDistanceM(
        { lat: first.lat, lon: first.lon },
        { lat: second.lat, lon: second.lon }
      );
      const firstHead = first.name.split(',')[0].trim().toLowerCase();
      const secondHead = second.name.split(',')[0].trim().toLowerCase();
      if (distM > 3000 && firstHead !== secondHead) {
        setLocationNotice(t('places.ambiguousMatches'));
        return;
      }
    }
    const chosen = suggestions[0];
    await commitPlace({
      place_id: chosen.place_id,
      name: chosen.name,
      lat: chosen.lat,
      lon: chosen.lon,
    });
  };

  const handleMapSelect = (coord: MapCoordinate) => {
    void commitPlace({
      name: coord.label ?? `${coord.lat.toFixed(4)}, ${coord.lon.toFixed(4)}`,
      lat: coord.lat,
      lon: coord.lon,
    });
  };

  if (locating) {
    return <EmptyOrErrorState variant="loading" message={t('places.locating')} />;
  }

  const trimmedQuery = queryText.trim();

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <ScrollView contentContainerStyle={[styles.scroll, { padding: theme.spacing.lg }]}>
        <View style={styles.inner}>
          <View style={styles.headerRow}>
            <Text style={[theme.typography.title, { color: theme.colors.text }]}>
              {selectionTarget === 'origin' ? t('plan.originLabel') : t('plan.destinationLabel')} —{' '}
              {t('places.title')}
            </Text>
            <Pressable testID="places-back-button" accessibilityRole="button" onPress={returnToPlan}>
              <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                {t('common.back')}
              </Text>
            </Pressable>
          </View>

          <TextInput
            testID="places-search-input"
            value={queryText}
            onChangeText={setQueryText}
            placeholder={t('places.searchPlaceholder')}
            placeholderTextColor={theme.colors.textMuted}
            style={[
              styles.input,
              theme.typography.body,
              {
                color: theme.colors.text,
                backgroundColor: theme.colors.surface,
                borderColor: theme.colors.border,
                borderRadius: theme.radii.md,
                padding: theme.spacing.md,
              },
            ]}
          />

          {locationNotice ? (
            <View
              testID="places-location-error"
              style={[
                styles.actionRow,
                {
                  backgroundColor: theme.colors.warningBg,
                  borderColor: theme.colors.warningBorder,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.caption, { color: theme.colors.warningText }]}>
                {locationNotice}
              </Text>
            </View>
          ) : null}

          {trimmedQuery.length > 0 ? (
            <Pressable
              testID="places-use-typed-address"
              accessibilityRole="button"
              onPress={() => void handleUseTypedAddress()}
              style={[
                styles.actionRow,
                {
                  backgroundColor: theme.colors.surfaceElevated,
                  borderColor: theme.colors.primary,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                {t('places.useTypedAddress', { address: trimmedQuery })}
              </Text>
              <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                {t('places.useTypedAddressSub')}
              </Text>
            </Pressable>
          ) : null}

          <View style={{ gap: theme.spacing.sm }}>
            <Pressable
              testID="places-use-my-location"
              accessibilityRole="button"
              onPress={() => void handleUseMyLocation()}
              style={[
                styles.actionRow,
                {
                  backgroundColor: theme.colors.surface,
                  borderColor: theme.colors.border,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                {t('places.useMyLocation')}
              </Text>
              <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                {t('places.useMyLocationSub')}
              </Text>
            </Pressable>

            <Pressable
              testID="places-pick-on-map"
              accessibilityRole="button"
              onPress={() => setShowMapPicker((prev) => !prev)}
              style={[
                styles.actionRow,
                {
                  backgroundColor: theme.colors.surface,
                  borderColor: theme.colors.border,
                  borderRadius: theme.radii.md,
                  padding: theme.spacing.md,
                },
              ]}
            >
              <Text style={[theme.typography.label, { color: theme.colors.primary }]}>
                {t('places.pickOnMap')}
              </Text>
              <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                {t('places.pickOnMapSub')}
              </Text>
            </Pressable>
          </View>

          {showMapPicker ? (
            <MapView
              center={{
                lat: mapDefaultCenter.lat,
                lon: mapDefaultCenter.lon,
                label: mapDefaultCenter.label,
              }}
              onSelectLocation={handleMapSelect}
            />
          ) : null}

          <View style={{ gap: theme.spacing.sm }}>
            <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
              {t('places.suggestionsTitle')}
            </Text>

            {isLoading ? (
              <EmptyOrErrorState variant="loading" message={t('places.loading')} />
            ) : isError ? (
              <EmptyOrErrorState
                variant="error"
                title={t('places.errorTitle')}
                message={error instanceof Error ? error.message : t('errors.generic')}
                actionLabel={t('common.retry')}
                onAction={() => void refetch()}
              />
            ) : !data || data.suggestions.length === 0 ? (
              <EmptyOrErrorState variant="empty" message={t('places.empty')} />
            ) : (
              data.suggestions.map((place, idx) => (
                <Pressable
                  key={`${place.place_id}-${idx}`}
                  testID={`place-suggestion-${place.place_id}`}
                  accessibilityRole="button"
                  onPress={() =>
                    void commitPlace({
                      place_id: place.place_id,
                      name: place.name,
                      lat: place.lat,
                      lon: place.lon,
                    })
                  }
                  style={[
                    styles.placeRow,
                    {
                      backgroundColor: theme.colors.surface,
                      borderColor: theme.colors.border,
                      borderRadius: theme.radii.md,
                      padding: theme.spacing.md,
                    },
                  ]}
                >
                  <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                    {place.name}
                  </Text>
                  <Text style={[theme.typography.caption, { color: theme.colors.textMuted }]}>
                    {place.place_id}
                  </Text>
                </Pressable>
              ))
            )}
          </View>

          {recentPlaces.length > 0 ? (
            <View style={{ gap: theme.spacing.sm }}>
              <Text style={[theme.typography.heading, { color: theme.colors.text }]}>
                {t('places.recentTitle')}
              </Text>
              {recentPlaces.map((recent) => (
                <Pressable
                  key={`${recent.name}-${recent.lat}`}
                  accessibilityRole="button"
                  onPress={() => void commitPlace(recent)}
                  style={[
                    styles.placeRow,
                    {
                      backgroundColor: theme.colors.surfaceElevated,
                      borderColor: theme.colors.border,
                      borderRadius: theme.radii.md,
                      padding: theme.spacing.md,
                    },
                  ]}
                >
                  <Text style={[theme.typography.body, { color: theme.colors.text }]}>
                    {recent.name}
                  </Text>
                </Pressable>
              ))}
            </View>
          ) : null}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
  },
  scroll: {
    flexGrow: 1,
  },
  inner: {
    maxWidth: 540,
    width: '100%',
    alignSelf: 'center',
    gap: 16,
    paddingBottom: 24,
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 12,
  },
  input: {
    borderWidth: 1,
  },
  actionRow: {
    borderWidth: 1,
    gap: 2,
  },
  placeRow: {
    borderWidth: 1,
    gap: 2,
  },
});
