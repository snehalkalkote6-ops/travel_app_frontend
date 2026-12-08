import React from 'react';
import { ScrollView, StyleSheet } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { NextBusPanel } from '@/components/NextBusSheet';
import { useAppTheme } from '@/theme';

export default function NextBusScreen() {
  const theme = useAppTheme();

  return (
    <SafeAreaView style={[styles.safe, { backgroundColor: theme.colors.background }]}>
      <ScrollView contentContainerStyle={[styles.scroll, { padding: theme.spacing.lg }]}>
        <NextBusPanel />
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
    maxWidth: 560,
    width: '100%',
    alignSelf: 'center',
  },
});
