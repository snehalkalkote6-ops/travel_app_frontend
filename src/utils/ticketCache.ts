import type { BookingDetail, BookResponse } from '@/types';
import { storage } from '@/utils/storage';

export const TICKETS_BY_ID_KEY = 'tickets.by_id';
export const TICKETS_LIST_KEY = 'tickets.list';

export interface SaveTicketMeta {
  routeSummary?: string;
  departTime?: string;
  passengers?: number;
  legs?: BookingDetail['legs'];
}

export async function saveBookingTicket(
  response: BookResponse,
  meta: SaveTicketMeta = {}
): Promise<BookingDetail> {
  const existing = await getCachedBooking(response.booking_id);
  const detail: BookingDetail = {
    booking_id: response.booking_id,
    status: response.status,
    is_demo: response.is_demo,
    passengers: meta.passengers ?? existing?.passengers ?? 1,
    route_summary: meta.routeSummary ?? existing?.route_summary ?? '',
    depart_time: meta.departTime ?? existing?.depart_time ?? response.ticket.valid_from,
    total_cost_inr: response.total_cost_inr,
    has_feedback: existing?.has_feedback ?? false,
    ticket: response.ticket,
    legs: meta.legs ?? existing?.legs,
  };

  await cacheBookingDetail(detail);
  return detail;
}

export async function cacheBookingDetail(detail: BookingDetail): Promise<void> {
  const byId = (await storage.getJson<Record<string, BookingDetail>>(TICKETS_BY_ID_KEY)) ?? {};
  byId[detail.booking_id] = detail;
  await storage.setJson(TICKETS_BY_ID_KEY, byId);

  const list = (await storage.getJson<BookingDetail[]>(TICKETS_LIST_KEY)) ?? [];
  const nextList = [detail, ...list.filter((item) => item.booking_id !== detail.booking_id)];
  await storage.setJson(TICKETS_LIST_KEY, nextList);
}

export async function cacheBookingsList(bookings: BookingDetail[]): Promise<void> {
  await storage.setJson(TICKETS_LIST_KEY, bookings);
  const byId = (await storage.getJson<Record<string, BookingDetail>>(TICKETS_BY_ID_KEY)) ?? {};
  for (const item of bookings) {
    const existing = byId[item.booking_id];
    byId[item.booking_id] = {
      ...existing,
      ...item,
      legs: item.legs ?? existing?.legs,
    };
  }
  await storage.setJson(TICKETS_BY_ID_KEY, byId);
}

export async function getCachedBooking(bookingId: string): Promise<BookingDetail | null> {
  const byId = await storage.getJson<Record<string, BookingDetail>>(TICKETS_BY_ID_KEY);
  if (byId && byId[bookingId]) {
    return byId[bookingId];
  }
  const list = await storage.getJson<BookingDetail[]>(TICKETS_LIST_KEY);
  return list?.find((item) => item.booking_id === bookingId) ?? null;
}

export async function getCachedBookingsList(): Promise<BookingDetail[]> {
  return (await storage.getJson<BookingDetail[]>(TICKETS_LIST_KEY)) ?? [];
}

export async function clearTicketCache(): Promise<void> {
  await Promise.all([
    storage.removeItem(TICKETS_BY_ID_KEY),
    storage.removeItem(TICKETS_LIST_KEY),
  ]);
}
