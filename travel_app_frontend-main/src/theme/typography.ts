import { PixelRatio } from 'react-native';

export const fontFamilies = {
  regular: 'NotoSansDevanagari_400Regular',
  medium: 'NotoSansDevanagari_500Medium',
  bold: 'NotoSansDevanagari_700Bold',
} as const;

/**
 * Scales font sizes gently while respecting system fontScale for accessibility
 * (large font sizes on Android/iOS).
 */
export function scaledFont(baseSize: number, maxMultiplier = 1.6): number {
  const scale = Math.min(PixelRatio.getFontScale(), maxMultiplier);
  return Math.round(baseSize * scale);
}

export function createTypography(allowFontScaling = true) {
  const scale = allowFontScaling ? (n: number) => scaledFont(n) : (n: number) => n;

  return {
    title: {
      fontFamily: fontFamilies.bold,
      fontSize: scale(24),
      lineHeight: scale(32),
    },
    heading: {
      fontFamily: fontFamilies.bold,
      fontSize: scale(18),
      lineHeight: scale(25),
    },
    body: {
      fontFamily: fontFamilies.regular,
      fontSize: scale(16),
      lineHeight: scale(24),
    },
    label: {
      fontFamily: fontFamilies.medium,
      fontSize: scale(14),
      lineHeight: scale(20),
    },
    caption: {
      fontFamily: fontFamilies.regular,
      fontSize: scale(13),
      lineHeight: scale(18),
    },
  } as const;
}
