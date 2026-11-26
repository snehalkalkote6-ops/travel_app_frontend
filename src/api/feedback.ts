import { apiRequest } from './client';
import type { FeedbackRequest, FeedbackResponse } from '@/types';

export function submitFeedback(request: FeedbackRequest): Promise<FeedbackResponse> {
  return apiRequest<FeedbackResponse>('/v1/feedback', {
    method: 'POST',
    body: request,
  });
}

