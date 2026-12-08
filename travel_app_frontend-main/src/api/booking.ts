import { env } from '@/config/env';
import {
  adaptAlertItem,
  adaptAlertsResponse,
  adaptBookingDetailResponse,
  adaptBookingsListResponse,
  adaptBookResponse,
} from './adapter';
import { apiRequest } from './client';
import type {
  AlertItem,
  AlertsResponse,
  BookRequest,
  BookResponse,
  BookingDetail,
  BookingsListResponse,
} from '@/types';

export async function createDemoBooking(request: BookRequest): Promise<BookResponse> {
  const raw = await apiRequest<any>('/v1/book', {
    method: 'POST',
    body: request,
  });
  return env.USE_MOCK ? (raw as BookResponse) : adaptBookResponse(raw);
}

export async function listBookings(): Promise<BookingsListResponse> {
  const raw = await apiRequest<any>('/v1/bookings');
  return env.USE_MOCK
    ? (raw as BookingsListResponse)
    : adaptBookingsListResponse(raw);
}

export async function getBooking(bookingId: string): Promise<BookingDetail> {
  const raw = await apiRequest<any>(`/v1/bookings/${encodeURIComponent(bookingId)}`);
  return env.USE_MOCK
    ? (raw as BookingDetail)
    : adaptBookingDetailResponse(raw);
}

export async function getBookingAlerts(bookingId: string): Promise<AlertsResponse> {
  const qs = new URLSearchParams({ booking_id: bookingId }).toString();
  const raw = await apiRequest<any>(`/v1/alerts?${qs}`);
  return env.USE_MOCK ? (raw as AlertsResponse) : adaptAlertsResponse(raw);
}

export async function markAlertRead(alertId: string): Promise<AlertItem> {
  const raw = await apiRequest<any>(`/v1/alerts/${encodeURIComponent(alertId)}/read`, {
    method: 'POST',
  });
  return env.USE_MOCK ? (raw as AlertItem) : adaptAlertItem(raw);
}

