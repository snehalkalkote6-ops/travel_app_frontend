import '@/i18n';
import i18n from '@/i18n';
import {
  formatDistance,
  formatInr,
  formatProbabilityPct,
  generateRequestId,
  mapReasonCode,
  mapRemovedReasonCode,
} from '@/utils/format';

describe('format utility', () => {
  it('formats INR with and without estimate tilde', () => {
    expect(formatInr(35, false, 'en')).toBe('Rs 35');
    expect(formatInr(35, true, 'en')).toBe('~Rs 35');
  });

  it('formats distances in m and km', () => {
    expect(formatDistance(420)).toBe('420 m');
    expect(formatDistance(1300)).toBe('1.3 km');
  });

  it('formats probabilities as integer percentages', () => {
    expect(formatProbabilityPct(0.88)).toBe('88%');
  });

  it('maps known and unknown reason codes per Section 6', async () => {
    await i18n.changeLanguage('en');
    const t = i18n.t.bind(i18n);
    expect(mapReasonCode('cheapest', t)).toBe('Cheapest');
    expect(mapReasonCode('88pct_on_time', t)).toBe('88% on time');
    expect(mapReasonCode('mystery_reason', t)).toBe('');
  });

  it('maps known and unknown removed reason codes per Section 6', async () => {
    await i18n.changeLanguage('en');
    const t = i18n.t.bind(i18n);
    expect(mapRemovedReasonCode('over_budget', t)).toBe('Over budget');
    expect(mapRemovedReasonCode('too_late', t)).toBe('Too late');
    expect(mapRemovedReasonCode('something_else', t)).toBe('Not suitable');
  });

  it('generates request IDs prefixed with r_ and 8 alphanumeric characters', () => {
    const id = generateRequestId();
    expect(id).toMatch(/^r_[a-z0-9]{8}$/);
  });
});

