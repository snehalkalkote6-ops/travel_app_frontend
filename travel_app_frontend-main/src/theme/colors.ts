export interface ColorPalette {
  background: string;
  surface: string;
  surfaceElevated: string;
  text: string;
  textMuted: string;
  border: string;
  primary: string;
  primaryText: string;
  warningBg: string;
  warningBorder: string;
  warningText: string;
  danger: string;
  success: string;
  crowdLow: string;
  crowdMedium: string;
  crowdHigh: string;
  demoBanner: string;
}

export const lightColors: ColorPalette = {
  background: '#F7F8FA',
  surface: '#FFFFFF',
  surfaceElevated: '#EEF2F6',
  text: '#111827',
  textMuted: '#4B5563',
  border: '#D1D5DB',
  primary: '#0F62FE',
  primaryText: '#FFFFFF',
  warningBg: '#FEF3C7',
  warningBorder: '#F59E0B',
  warningText: '#92400E',
  danger: '#DC2626',
  success: '#15803D',
  crowdLow: '#15803D',
  crowdMedium: '#B45309',
  crowdHigh: '#B91C1C',
  demoBanner: '#DC2626',
};

export const darkColors: ColorPalette = {
  background: '#0B0F17',
  surface: '#151C28',
  surfaceElevated: '#1E293B',
  text: '#F9FAFB',
  textMuted: '#9CA3AF',
  border: '#334155',
  primary: '#4589FF',
  primaryText: '#0B0F17',
  warningBg: '#422006',
  warningBorder: '#D97706',
  warningText: '#FDE68A',
  danger: '#F87171',
  success: '#4ADE80',
  crowdLow: '#4ADE80',
  crowdMedium: '#FBBF24',
  crowdHigh: '#F87171',
  demoBanner: '#EF4444',
};

