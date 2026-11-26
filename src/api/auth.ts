import { apiRequest } from './client';
import type { AuthContract, Preferences } from '@/types';

export function requestOtp(phone: string): Promise<AuthContract['otp_request_response']> {
  return apiRequest<AuthContract['otp_request_response']>('/v1/auth/otp/request', {
    method: 'POST',
    body: { phone },
    skipAuth: true,
  });
}

export function verifyOtp(
  phone: string,
  otp: string
): Promise<AuthContract['otp_verify_response']> {
  return apiRequest<AuthContract['otp_verify_response']>('/v1/auth/otp/verify', {
    method: 'POST',
    body: { phone, otp },
    skipAuth: true,
  });
}

export function refreshTokens(
  refreshToken: string
): Promise<AuthContract['otp_verify_response']> {
  return apiRequest<AuthContract['otp_verify_response']>('/v1/auth/refresh', {
    method: 'POST',
    body: { refresh_token: refreshToken },
    skipAuth: true,
  });
}

export function getPreferences(): Promise<Preferences> {
  return apiRequest<Preferences>('/v1/me/preferences');
}

export function updatePreferences(prefs: Preferences): Promise<Preferences> {
  return apiRequest<Preferences>('/v1/me/preferences', {
    method: 'PUT',
    body: prefs,
  });
}

