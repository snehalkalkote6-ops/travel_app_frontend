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
      fontSize: scale(22),
      lineHeight: scale(30),
    },
    heading: {
      fontFamily: fontFamilies.bold,
      fontSize: scale(18),
      lineHeight: scale(25),
    },
    body: {
      fontFamily: fontFamilies.regular,
      fontSize: scale(15),
      lineHeight: scale(22),
    },
    label: {
      fontFamily: fontFamilies.medium,
      fontSize: scale(13),
      lineHeight: scale(19),
    },
    caption: {
      fontFamily: fontFamilies.regular,
      fontSize: scale(12),
      lineHeight: scale(17),
    },
  } as const;
}

