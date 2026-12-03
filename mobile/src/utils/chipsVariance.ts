/**
 * Port of frontend/src/utils/chipsVariance.js. GameDaySummary.chips_variance is signed:
 * chips out − chips in − rake − tips. Positive = a deficit (chips still off-site), negative =
 * excess (chips from an earlier day coming back), zero = balanced.
 */
export function describeChipsVariance(variance: string | number): { label: 'Deficit' | 'Excess' | 'Balanced'; amount: number; tone: 'warn' | 'info' | 'neutral' } {
  const v = Number(variance);
  if (v > 0) return { label: 'Deficit', amount: v, tone: 'warn' };
  if (v < 0) return { label: 'Excess', amount: -v, tone: 'info' };
  return { label: 'Balanced', amount: 0, tone: 'neutral' };
}
