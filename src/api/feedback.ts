import { apiRequest } from './client';
import type { FeedbackRequest, FeedbackResponse } from '@/types';

const ALLOWED_CROWD = new Set(['Empty', 'Seats', 'Standing', 'Packed']);

function normalizeFeedbackRequest(request: FeedbackRequest): FeedbackRequest {
  const { feedback, rating } = request;
  if (!ALLOWED_CROWD.has(feedback.crowd)) {
    throw new Error(`Invalid crowd level: ${String(feedback.crowd)}`);
  }

  const sanitized: FeedbackRequest = {
    feedback: {
      route_id: feedback.route_id,
      stop_id: feedback.stop_id,
      time: feedback.time,
      crowd: feedback.crowd,
      could_board: feedback.could_board,
    },
  };

  if (rating) {
    sanitized.rating = {
      booking_id: rating.booking_id,
      stars: rating.stars,
    };
  }

  return sanitized;
}

/**
 * Sends a single-leg feedback payload to POST /v1/feedback:
 * { feedback: { route_id, stop_id, time, crowd, could_board }, rating?: { booking_id, stars } }.
 */
export function submitFeedback(request: FeedbackRequest): Promise<FeedbackResponse> {
  return apiRequest<FeedbackResponse>('/v1/feedback', {
    method: 'POST',
    body: normalizeFeedbackRequest(request),
  });
}

/**
 * For trips with multiple bus legs, sends one POST /v1/feedback request per leg.
 */
export async function submitFeedbackForLegs(
  requests: FeedbackRequest[]
): Promise<FeedbackResponse[]> {
  const responses: FeedbackResponse[] = [];
  for (const request of requests) {
    responses.push(await submitFeedback(request));
  }
  return responses;
}
