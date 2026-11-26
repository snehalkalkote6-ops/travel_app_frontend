import { apiRequest } from './client';
import type {
  AlertsResponse,
  BookRequest,
  BookResponse,
  BookingDetail,
  BookingsListResponse,
} from '@/types';

export function createDemoBooking(request: BookRequest): Promise<BookResponse> {
  return apiRequest<BookResponse>('/v1/book', {
    method: 'POST',
    body: request,
  });
}

export function listBookings(): Promise<BookingsListResponse> {
  return apiRequest<BookingsListResponse>('/v1/bookings');
}

export function getBooking(bookingId: string): Promise<BookingDetail> {
  return apiRequest<BookingDetail>(`/v1/bookings/${encodeURIComponent(bookingId)}`);
}

export function getBookingAlerts(bookingId: string): Promise<AlertsResponse> {
  const qs = new URLSearchParams({ booking_id: bookingId }).toString();
  return apiRequest<AlertsResponse>(`/v1/alerts?${qs}`);
}

