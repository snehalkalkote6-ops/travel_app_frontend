import type { BookingDetail, BookResponse } from '@/types';
import { storage } from '@/utils/storage';

export const TICKETS_BY_ID_KEY = 'tickets.by_id';
export const TICKETS_LIST_KEY = 'tickets.list';
export const BOOKING_CLIENT_META_KEY = 'tickets.client_meta';

export type PassengerGender = 'male' | 'female' | 'other';

export interface PassengerInfo {
  name?: string;
  age?: number;
  gender: PassengerGender;
}

export interface BookingClientMeta {
  bookingId: string;
  passengers: number;
  passengerDetails: PassengerInfo[];
  unitCostInr?: number;
  totalCostInr?: number;
}

export interface SaveTicketMeta {
  routeSummary?: string;
  departTime?: string;
  passengers?: number;
  passengerDetails?: PassengerInfo[];
  unitCostInr?: number;
  totalCostInr?: number;
  legs?: BookingDetail['legs'];
}

const memoryClientMeta = new Map<string, BookingClientMeta>();

export async function saveBookingClientMeta(meta: BookingClientMeta): Promise<void> {
  memoryClientMeta.set(meta.bookingId, meta);
  const all = (await storage.getJson<Record<string, BookingClientMeta>>(BOOKING_CLIENT_META_KEY)) ?? {};
  all[meta.bookingId] = meta;
  await storage.setJson(BOOKING_CLIENT_META_KEY, all);
}

export async function getBookingClientMeta(bookingId: string): Promise<BookingClientMeta | null> {
  const fromMemory = memoryClientMeta.get(bookingId);
  if (fromMemory) {
    return fromMemory;
  }
  const all = await storage.getJson<Record<string, BookingClientMeta>>(BOOKING_CLIENT_META_KEY);
  const found = all?.[bookingId] ?? null;
  if (found) {
    memoryClientMeta.set(bookingId, found);
  }
  return found;
}

export function mergeBookingWithClientMeta(
  detail: BookingDetail,
  clientMeta: BookingClientMeta | null,
  fallbackPassengers?: number
): {
  detail: BookingDetail;
  passengerDetails: PassengerInfo[];
  unitCostInr?: number;
} {
  const passengers =
    clientMeta?.passengers ?? detail.passengers ?? fallbackPassengers ?? 1;
  const totalCostInr =
    clientMeta?.totalCostInr !== undefined
      ? clientMeta.totalCostInr
      : detail.total_cost_inr;

  return {
    detail: {
      ...detail,
      passengers,
      total_cost_inr: totalCostInr,
    },
    passengerDetails: clientMeta?.passengerDetails ?? [],
    unitCostInr: clientMeta?.unitCostInr,
  };
}

export async function saveBookingTicket(
  response: BookResponse,
  meta: SaveTicketMeta = {}
): Promise<BookingDetail> {
  const existing = await getCachedBooking(response.booking_id);
  const existingMeta = await getBookingClientMeta(response.booking_id);
  const resolvedPassengers =
    meta.passengers ?? existingMeta?.passengers ?? existing?.passengers ?? 1;
  const resolvedTotalCost = meta.totalCostInr ?? response.total_cost_inr;

  const detail: BookingDetail = {
    booking_id: response.booking_id,
    status: response.status,
    is_demo: response.is_demo,
    passengers: resolvedPassengers,
    route_summary: meta.routeSummary ?? existing?.route_summary ?? '',
    depart_time: meta.departTime ?? existing?.depart_time ?? response.ticket.valid_from,
    total_cost_inr: resolvedTotalCost,
    has_feedback: existing?.has_feedback ?? false,
    ticket: response.ticket,
    legs: meta.legs ?? existing?.legs,
  };

  if (
    meta.passengers !== undefined ||
    (meta.passengerDetails && meta.passengerDetails.length > 0) ||
    meta.unitCostInr !== undefined
  ) {
    await saveBookingClientMeta({
      bookingId: response.booking_id,
      passengers: resolvedPassengers,
      passengerDetails: meta.passengerDetails ?? existingMeta?.passengerDetails ?? [],
      unitCostInr: meta.unitCostInr ?? existingMeta?.unitCostInr,
      totalCostInr: meta.totalCostInr ?? existingMeta?.totalCostInr,
    });
  }

  await cacheBookingDetail(detail);
  return detail;
}

export async function cacheBookingDetail(detail: BookingDetail): Promise<void> {
  const byId = (await storage.getJson<Record<string, BookingDetail>>(TICKETS_BY_ID_KEY)) ?? {};
  const existing = byId[detail.booking_id];
  const clientMeta = await getBookingClientMeta(detail.booking_id);

  const merged: BookingDetail = {
    ...existing,
    ...detail,
    passengers: clientMeta?.passengers ?? detail.passengers ?? existing?.passengers,
    total_cost_inr: clientMeta?.totalCostInr ?? detail.total_cost_inr,
    legs: detail.legs ?? existing?.legs,
  };

  byId[detail.booking_id] = merged;
  await storage.setJson(TICKETS_BY_ID_KEY, byId);

  const list = (await storage.getJson<BookingDetail[]>(TICKETS_LIST_KEY)) ?? [];
  const nextList = [merged, ...list.filter((item) => item.booking_id !== detail.booking_id)];
  await storage.setJson(TICKETS_LIST_KEY, nextList);
}

export async function cacheBookingsList(bookings: BookingDetail[]): Promise<void> {
  await storage.setJson(TICKETS_LIST_KEY, bookings);
  const byId = (await storage.getJson<Record<string, BookingDetail>>(TICKETS_BY_ID_KEY)) ?? {};
  for (const item of bookings) {
    const existing = byId[item.booking_id];
    const clientMeta = await getBookingClientMeta(item.booking_id);
    byId[item.booking_id] = {
      ...existing,
      ...item,
      passengers: clientMeta?.passengers ?? item.passengers ?? existing?.passengers,
      total_cost_inr: clientMeta?.totalCostInr ?? item.total_cost_inr,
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
  memoryClientMeta.clear();
  await Promise.all([
    storage.removeItem(TICKETS_BY_ID_KEY),
    storage.removeItem(TICKETS_LIST_KEY),
    storage.removeItem(BOOKING_CLIENT_META_KEY),
  ]);
}
