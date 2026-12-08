import type { TFunction } from 'i18next';
import { ApiError } from '@/api';

const UNREACHABLE_PATTERN =
  /network|failed to fetch|fetch|econnrefused|enotfound|etimedout|timeout|aborted|socket|unreachable|load failed|connection refused|offline/i;

const TECHNICAL_PATTERN =
  /syntaxerror|unexpected token|cannot read|undefined is not|json|http\s+\d{3}|internal server error|bad gateway|service unavailable/i;

/**
 * Converts raw technical or network errors into calm, plain-language messages.
 */
export function getFriendlyErrorMessage(err: unknown, t: TFunction): string {
  if (err instanceof ApiError) {
    if (err.status === 429) {
      return t('errors.rateLimited');
    }
    if (err.status === 0 || err.status === 502 || err.status === 503 || err.status === 504) {
      return t('errors.serverUnreachable');
    }
    if (err.status >= 500) {
      return t('errors.serverUnreachable');
    }
    if (err.message && !TECHNICAL_PATTERN.test(err.message) && !UNREACHABLE_PATTERN.test(err.message)) {
      return err.message;
    }
    return t('errors.generic');
  }

  if (err instanceof Error) {
    const msg = err.message ?? '';
    if (UNREACHABLE_PATTERN.test(msg)) {
      return t('errors.serverUnreachable');
    }
    if (!msg.trim() || TECHNICAL_PATTERN.test(msg)) {
      return t('errors.generic');
    }
    return msg;
  }

  if (typeof err === 'string' && err.trim()) {
    if (UNREACHABLE_PATTERN.test(err)) {
      return t('errors.serverUnreachable');
    }
    if (TECHNICAL_PATTERN.test(err)) {
      return t('errors.generic');
    }
    return err;
  }

  return t('errors.generic');
}
