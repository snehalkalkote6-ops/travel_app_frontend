import { env } from '@/config/env';
import { adaptPlanResponse, toBackendPlanRequest } from './adapter';
import { apiRequest } from './client';
import type { PlanRequest, PlanResponse } from '@/types';

export async function planTrip(request: PlanRequest): Promise<PlanResponse> {
  const raw = await apiRequest<any>('/v1/plan', {
    method: 'POST',
    body: env.USE_MOCK ? request : toBackendPlanRequest(request),
    timeoutMs: 12000,
  });
  return env.USE_MOCK ? (raw as PlanResponse) : adaptPlanResponse(raw);
}

