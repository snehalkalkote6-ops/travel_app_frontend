import { useColorScheme } from 'react-native';
import { usePrefsStore } from '@/store/prefs';
import { darkColors, lightColors, type ColorPalette } from './colors';
import { radii, spacing } from './spacing';
import { createTypography, fontFamilies, scaledFont } from './typography';

export type ThemeMode = 'light' | 'dark';

export interface AppTheme {
  mode: ThemeMode;
  colors: ColorPalette;
  spacing: typeof spacing;
  radii: typeof radii;
  typography: ReturnType<typeof createTypography>;
}

export function getTheme(mode: ThemeMode): AppTheme {
  return {
    mode,
    colors: mode === 'dark' ? darkColors : lightColors,
    spacing,
    radii,
    typography: createTypography(true),
  };
}

export function useAppTheme(): AppTheme {
  const systemScheme = useColorScheme();
  const nightMode = usePrefsStore((s) => s.nightMode);
  const resolvedMode: ThemeMode =
    nightMode === 'on' ? 'dark' : nightMode === 'off' ? 'light' : systemScheme === 'dark' ? 'dark' : 'light';
  return getTheme(resolvedMode);
}

export { darkColors, lightColors, radii, spacing, createTypography, fontFamilies, scaledFont };
