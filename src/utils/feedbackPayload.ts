import type { FeedbackRequest } from '@/types';
import { nowIstIso } from './time';

export type FeedbackCrowdChoice = 'Empty' | 'Seats' | 'Standing' | 'Packed';

export interface BuildFeedbackInput {
  routeId: string;
  stopId: string;
  time?: string;
  crowd: FeedbackCrowdChoice;
  couldBoard: boolean;
  bookingId?: string;
  stars?: number;
}

/**
 * Builds POST /v1/feedback payload strictly matching Section 7:
 * feedback {route_id, stop_id, time, crowd (Empty, Seats, Standing or Packed), could_board}
 * plus optional rating {booking_id, stars}.
 * Never includes user name or phone number.
 */
export function buildFeedbackPayload(input: BuildFeedbackInput): FeedbackRequest {
  const payload: FeedbackRequest = {
    feedback: {
      route_id: input.routeId,
      stop_id: input.stopId,
      time: input.time ?? nowIstIso(),
      crowd: input.crowd,
      could_board: input.couldBoard,
    },
  };

  if (
    input.bookingId &&
    typeof input.stars === 'number' &&
    Number.isInteger(input.stars) &&
    input.stars >= 1 &&
    input.stars <= 5
  ) {
    payload.rating = {
      booking_id: input.bookingId,
      stars: input.stars,
    };
  }

  return payload;
}

