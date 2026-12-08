import { PixelRatio, useColorScheme, type ViewStyle } from 'react-native';
import { usePrefsStore } from '@/store/prefs';
import { darkColors, lightColors, type ColorPalette } from './colors';
import { MIN_TAP_TARGET, radii, spacing } from './spacing';
import { createTypography, fontFamilies, scaledFont } from './typography';

export type ThemeMode = 'light' | 'dark';

export interface ThemeShadows {
  card: ViewStyle;
}

export interface AppTheme {
  mode: ThemeMode;
  colors: ColorPalette;
  spacing: typeof spacing;
  radii: typeof radii;
  minTapTarget: number;
  shadows: ThemeShadows;
  typography: ReturnType<typeof createTypography>;
}

export function getShadows(colors: ColorPalette, mode: ThemeMode): ThemeShadows {
  return {
    card: {
      shadowColor: colors.shadow,
      shadowOffset: { width: 0, height: 2 },
      shadowOpacity: mode === 'dark' ? 0.25 : 0.06,
      shadowRadius: 8,
      elevation: 2,
    },
  };
}

const themeCache = new Map<string, AppTheme>();

export function getTheme(mode: ThemeMode): AppTheme {
  const fontScale = PixelRatio.getFontScale();
  const cacheKey = `${mode}:${fontScale}`;
  const cached = themeCache.get(cacheKey);
  if (cached) return cached;

  const colors = mode === 'dark' ? darkColors : lightColors;
  const theme: AppTheme = {
    mode,
    colors,
    spacing,
    radii,
    minTapTarget: MIN_TAP_TARGET,
    shadows: getShadows(colors, mode),
    typography: createTypography(true),
  };
  themeCache.set(cacheKey, theme);
  return theme;
}

export function useAppTheme(): AppTheme {
  const systemScheme = useColorScheme();
  const nightMode = usePrefsStore((s) => s.nightMode);
  const resolvedMode: ThemeMode =
    nightMode === 'on' ? 'dark' : nightMode === 'off' ? 'light' : systemScheme === 'dark' ? 'dark' : 'light';
  return getTheme(resolvedMode);
}

export {
  darkColors,
  lightColors,
  MIN_TAP_TARGET,
  radii,
  spacing,
  createTypography,
  fontFamilies,
  scaledFont,
};
