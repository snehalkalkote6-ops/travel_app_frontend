/* eslint-disable */
/**
 * Generated from contracts/agents/feedback.json via `npm run gen:types`. Do not edit manually.
 */

export interface FeedbackContract {
  feedback_request?: FeedbackRequest;
  feedback_response?: FeedbackResponse;
}
/**
 * Single-leg POST /v1/feedback body per Section 7. Multi-leg trips send one request per bus leg.
 */
export interface FeedbackRequest {
  feedback: {
    route_id: string;
    stop_id: string;
    /**
     * ISO 8601 timestamp with +05:30 offset
     */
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
