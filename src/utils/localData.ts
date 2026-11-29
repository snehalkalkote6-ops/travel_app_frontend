import { usePlanStore } from '@/store/plan';
import { usePrefsStore } from '@/store/prefs';
import { useSessionStore } from '@/store/session';
import { clearTicketCache } from '@/utils/ticketCache';

/**
 * Deletes all locally stored user data (preferences, cached tickets, plan history,
 * recent places, and auth tokens) for Profile -> Delete my data.
 */
export async function deleteAllLocalData(): Promise<void> {
  await Promise.all([
    clearTicketCache(),
    usePlanStore.getState().resetPlanState(),
    usePrefsStore.getState().resetPrefs(),
    useSessionStore.getState().clearSession(),
  ]);
}
