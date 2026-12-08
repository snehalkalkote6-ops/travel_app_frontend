/* eslint-disable */
/**
 * Generated from contracts/agents/booking.json via `npm run gen:types`. Do not edit manually.
 */

export interface BookingContract {
  book_request?: BookRequest;
  book_response?: BookResponse;
  bookings_list_response?: BookingsListResponse;
  booking_detail_response?: BookingDetail;
  alerts_response?: AlertsResponse;
}
export interface BookRequest {
  journey_id: string;
  request_id: string;
  passengers: number;
  payment_mode: "demo";
}
export interface BookResponse {
  booking_id: string;
  status: string;
  is_demo: true;
  ticket: Ticket;
  total_cost_inr: number;
}
export interface Ticket {
  qr_payload: string;
  valid_from: string;
  valid_to: string;
}
export interface BookingsListResponse {
  bookings: BookingDetail[];
}
export interface BookingDetail {
  booking_id: string;
  status: string;
  is_demo: true;
  passengers?: number;
  route_summary: string;
  depart_time: string;
  total_cost_inr: number;
  has_feedback: boolean;
  ticket: Ticket;
  legs?: {
    mode: string;
    route_id?: string;
    route_short_name?: string;
    stop_id?: string;
    stop_name?: string;
    depart_time: string;
    arrive_time: string;
  }[];
}
export interface AlertsResponse {
  booking_id: string;
  alerts: AlertItem[];
}
export interface AlertItem {
  alert_id: string;
  type: string;
  message: string;
  suggested_action: string;
  created_at: string;
}
