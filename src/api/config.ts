import { apiRequest } from './client';
import type { ConfigResponse } from '@/types';

export function getConfig(): Promise<ConfigResponse> {
  return apiRequest<ConfigResponse>('/v1/config', { skipAuth: true });
}

