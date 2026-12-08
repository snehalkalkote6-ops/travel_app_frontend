import { formatDurationMin, formatIstTime, toIstIsoString } from '@/utils/time';

describe('time utility', () => {
  it('formats a Date as ISO 8601 with +05:30', () => {
    const utcDate = new Date('2026-11-26T02:45:00.000Z'); // 08:15:00 IST
    expect(toIstIsoString(utcDate)).toBe('2026-11-26T08:15:00+05:30');
  });

  it('formats duration in minutes', () => {
    expect(formatDurationMin(46.2)).toBe('46 min');
    expect(formatDurationMin(-3)).toBe('0 min');
  });

  it('formats IST time string cleanly', () => {
    const formatted = formatIstTime('2026-11-26T08:15:00+05:30', 'en');
    expect(formatted).toMatch(/8:15/i);
  });
});

