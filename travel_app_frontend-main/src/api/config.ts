import { env } from '@/config/env';
import { adaptConfigResponse } from './adapter';
import { apiRequest } from './client';
import type { ConfigResponse } from '@/types';

export async function getConfig(): Promise<ConfigResponse> {
  const raw = await apiRequest<any>('/v1/config', { skipAuth: true });
  return env.USE_MOCK ? (raw as ConfigResponse) : adaptConfigResponse(raw);
}

