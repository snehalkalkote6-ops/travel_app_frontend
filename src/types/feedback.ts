/* eslint-disable */
/**
 * Generated from contracts/agents/feedback.json via `npm run gen:types`. Do not edit manually.
 */

export interface FeedbackContract {
  feedback_request?: FeedbackRequest;
  feedback_response?: FeedbackResponse;
}
export interface FeedbackRequest {
  feedback: {
    route_id: string;
    stop_id: string;
    time: string;
    crowd: "Empty" | "Seats" | "Standing" | "Packed";
    could_board: boolean;
  };
  rating?: {
    booking_id: string;
    stars: number;
  };
}
export interface FeedbackResponse {
  status: "ok";
  feedback_id: string;
  message: string;
}
