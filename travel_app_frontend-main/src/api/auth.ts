import { env } from '@/config/env';
import {
  adaptOtpRequestResponse,
  adaptOtpVerifyResponse,
  adaptPreferences,
  toBackendPreferencesPayload,
} from './adapter';
import { apiRequest } from './client';
import type { AuthContract, Preferences } from '@/types';

export async function requestOtp(phone: string): Promise<AuthContract['otp_request_response']> {
  const raw = await apiRequest<any>('/v1/auth/otp/request', {
    method: 'POST',
    body: { phone },
    skipAuth: true,
  });
  return env.USE_MOCK
    ? (raw as AuthContract['otp_request_response'])
    : adaptOtpRequestResponse(raw);
}

export async function verifyOtp(
  phone: string,
  otp: string
): Promise<AuthContract['otp_verify_response']> {
  const raw = await apiRequest<any>('/v1/auth/otp/verify', {
    method: 'POST',
    body: { phone, otp },
    skipAuth: true,
  });
  return env.USE_MOCK
    ? (raw as AuthContract['otp_verify_response'])
    : adaptOtpVerifyResponse(raw);
}

export async function refreshTokens(
  refreshToken: string
): Promise<AuthContract['otp_verify_response']> {
  const raw = await apiRequest<any>('/v1/auth/refresh', {
    method: 'POST',
    body: { refresh_token: refreshToken },
    skipAuth: true,
  });
  return env.USE_MOCK
    ? (raw as AuthContract['otp_verify_response'])
    : adaptOtpVerifyResponse(raw);
}

export async function getPreferences(): Promise<Preferences> {
  const raw = await apiRequest<any>('/v1/me/preferences');
  return env.USE_MOCK ? (raw as Preferences) : adaptPreferences(raw);
}

export async function updatePreferences(prefs: Preferences): Promise<Preferences> {
  const raw = await apiRequest<any>('/v1/me/preferences', {
    method: 'PUT',
    body: env.USE_MOCK ? prefs : toBackendPreferencesPayload(prefs),
  });
  return env.USE_MOCK ? (raw as Preferences) : adaptPreferences(raw);
}

export async function registerDeviceToken(token: string): Promise<void> {
  const cleaned = token.trim();
  if (env.USE_MOCK || cleaned.length < 10) return;
  await apiRequest('/v1/me/device-token', {
    method: 'PUT',
    body: { token: cleaned },
  });
}

export async function deleteAccount(): Promise<void> {
  if (env.USE_MOCK) return;
  await apiRequest('/v1/me', {
    method: 'DELETE',
  });
}

