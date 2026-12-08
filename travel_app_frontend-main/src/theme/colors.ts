export interface ColorPalette {
  primary: string;
  primaryText: string;
  primarySubtle: string;
  accent: string;
  background: string;
  surface: string;
  surfaceElevated: string;
  text: string;
  textSecondary: string;
  textMuted: string;
  border: string;
  success: string;
  successBg: string;
  successText: string;
  onSuccess: string;
  warning: string;
  warningBg: string;
  warningBorder: string;
  warningText: string;
  danger: string;
  dangerBg: string;
  dangerText: string;
  onDanger: string;
  crowdLow: string;
  crowdMedium: string;
  crowdHigh: string;
  demoBanner: string;
  backdrop: string;
  qrBackground: string;
  shadow: string;
  skeletonBase: string;
  skeletonHighlight: string;
}

export const lightColors: ColorPalette = {
  primary: '#0E7C7B',
  primaryText: '#FFFFFF',
  primarySubtle: '#F0FDFA',
  accent: '#F59E0B',
  background: '#F6F8FA',
  surface: '#FFFFFF',
  surfaceElevated: '#EEF2F6',
  text: '#0F172A',
  textSecondary: '#64748B',
  textMuted: '#64748B',
  border: '#E2E8F0',
  success: '#16A34A',
  successBg: '#DCFCE7',
  successText: '#166534',
  onSuccess: '#0F172A',
  warning: '#F59E0B',
  warningBg: '#FEF3C7',
  warningBorder: '#F59E0B',
  warningText: '#92400E',
  danger: '#DC2626',
  dangerBg: '#FEE2E2',
  dangerText: '#991B1B',
  onDanger: '#FFFFFF',
  crowdLow: '#166534',
  crowdMedium: '#92400E',
  crowdHigh: '#991B1B',
  demoBanner: '#DC2626',
  backdrop: 'rgba(15, 23, 42, 0.45)',
  qrBackground: '#FFFFFF',
  shadow: '#0F172A',
  skeletonBase: '#E2E8F0',
  skeletonHighlight: '#F1F5F9',
};

export const darkColors: ColorPalette = {
  primary: '#14B8A6',
  primaryText: '#0F172A',
  primarySubtle: '#134E4A',
  accent: '#FBBF24',
  background: '#0B0F17',
  surface: '#151C28',
  surfaceElevated: '#1E293B',
  text: '#F8FAFC',
  textSecondary: '#94A3B8',
  textMuted: '#94A3B8',
  border: '#334155',
  success: '#22C55E',
  successBg: '#052E16',
  successText: '#86EFAC',
  onSuccess: '#0F172A',
  warning: '#FBBF24',
  warningBg: '#422006',
  warningBorder: '#D97706',
  warningText: '#FDE68A',
  danger: '#F87171',
  dangerBg: '#450A0A',
  dangerText: '#FCA5A5',
  onDanger: '#0F172A',
  crowdLow: '#86EFAC',
  crowdMedium: '#FDE68A',
  crowdHigh: '#FCA5A5',
  demoBanner: '#EF4444',
  backdrop: 'rgba(0, 0, 0, 0.65)',
  qrBackground: '#FFFFFF',
  shadow: '#000000',
  skeletonBase: '#1E293B',
  skeletonHighlight: '#334155',
};
