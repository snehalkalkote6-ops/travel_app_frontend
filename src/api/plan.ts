import { apiRequest } from './client';
import type { PlanRequest, PlanResponse } from '@/types';

export function planTrip(request: PlanRequest): Promise<PlanResponse> {
  return apiRequest<PlanResponse>('/v1/plan', {
    method: 'POST',
    body: request,
    timeoutMs: 6000,
  });
}

