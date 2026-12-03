import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import Badge from './Badge';
import { OutlineDangerButton } from './ui';
import { colors, radii, spacing } from '../theme/tokens';
import { N, formatDate } from '../utils/format';
import type { ProfitSplitStatus } from '../types/api';

/** Port of frontend/src/components/shared/ProfitSplitSummary.vue. */
const BASIS = { BEFORE_BUYIN: 'Before buy-in', AFTER_BUYIN: 'After buy-in' } as const;
const METHOD = {
  STAKE_RATIO: 'Ratio: according to stake',
  CUSTOM_RATIO: 'Ratio: house percentage',
  FIXED: 'Fixed amount',
} as const;

export default function ProfitSplitSummary({ status, onEnd }: { status: ProfitSplitStatus; onEnd?: () => void }) {
  const a = status.arrangement;
  const net = Number(status.net_result);
  return (
    <View style={styles.card}>
      <View style={styles.head}>
        <Badge label={a.is_active ? 'ACTIVE' : 'ENDED'} tone={a.is_active ? 'success' : 'neutral'} />
        <Text style={styles.since}>since {formatDate(a.created_at)}</Text>
      </View>

      <View style={styles.grid}>
        <Box label="Covered this period" value={N(status.covered_this_period)} />
        <Box label="Cumulative covered" value={N(status.cumulative_covered)} />
        <Box label="Available this period" value={N(status.available_stake_this_period)} />
      </View>
      <View style={styles.grid}>
        <Box label="Payout cuts taken" value={N(status.cumulative_returned)} />
        <Box
          label="Result"
          value={`${net > 0 ? '+' : ''}${N(net)}`}
          color={net > 0 ? colors.successText : net < 0 ? colors.dangerText : undefined}
        />
        {a.reset_cadence === 'INDEFINITE' ? <Box label="At risk" value={N(status.at_risk)} /> : null}
      </View>

      {status.is_exhausted ? <Text style={styles.exhausted}>Exhausted — {status.exhausted_reason}</Text> : null}

      <View style={styles.config}>
        <View style={styles.line}>
          <Text style={styles.key}>Stake</Text>
          <Text style={styles.val}>
            {a.house_stake_pct}% of buy-in, capped at {N(a.cap_amount)} {a.reset_cadence === 'ONE_OFF' ? 'total' : 'per game'}
            {a.reset_cadence === 'INDEFINITE' ? `, ${N(a.max_cumulative_value)} max at risk` : ''}
          </Text>
        </View>
        {a.reset_cadence === 'PER_GAME' && (a.max_cumulative_value || a.ends_at || a.max_resets) ? (
          <View style={styles.line}>
            <Text style={styles.key}>Limits</Text>
            <Text style={styles.val}>
              {[
                a.max_cumulative_value ? `${N(a.max_cumulative_value)} max total` : null,
                a.ends_at ? `last game-day ${formatDate(a.ends_at)}` : null,
                a.max_resets ? `${a.max_resets} game${a.max_resets === 1 ? '' : 's'}` : null,
              ]
                .filter(Boolean)
                .join(' · ')}
            </Text>
          </View>
        ) : null}
        <View style={styles.line}>
          <Text style={styles.key}>Payout</Text>
          <Text style={styles.val}>
            {BASIS[a.payout_basis]}, {METHOD[a.payout_split_method]}
            {a.payout_split_method === 'CUSTOM_RATIO' ? ` (${a.custom_ratio_pct}%)` : ''}
            {a.payout_split_method === 'FIXED' ? ` (${N(a.fixed_amount)})` : ''}
          </Text>
        </View>
      </View>

      {onEnd ? <OutlineDangerButton title="End arrangement" onPress={onEnd} /> : null}
    </View>
  );
}

function Box({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <View style={styles.box}>
      <Text style={styles.boxLabel}>{label}</Text>
      <Text style={[styles.boxValue, color ? { color } : null]}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.lg,
    marginBottom: spacing.lg,
  },
  head: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, marginBottom: spacing.md },
  since: { fontSize: 11.5, color: colors.textSecondary },
  grid: { flexDirection: 'row', gap: spacing.sm, marginBottom: spacing.md },
  box: { flex: 1, borderWidth: 1, borderColor: colors.border, borderRadius: radii.sm, padding: spacing.sm },
  boxLabel: { fontSize: 9.5, fontWeight: '700', letterSpacing: 0.4, textTransform: 'uppercase', color: colors.textSecondary, marginBottom: 4 },
  boxValue: { fontSize: 14, fontWeight: '700', color: colors.textPrimary, fontVariant: ['tabular-nums'] },
  exhausted: {
    fontSize: 12,
    color: colors.warningText,
    backgroundColor: colors.warningBg,
    borderRadius: radii.sm,
    padding: spacing.sm,
    marginBottom: spacing.md,
  },
  config: { borderTopWidth: 1, borderTopColor: colors.border, paddingTop: spacing.md, marginBottom: spacing.md },
  line: { flexDirection: 'row', gap: spacing.sm, paddingVertical: 3 },
  key: { width: 52, fontSize: 12.5, fontWeight: '700', color: colors.textSecondary },
  val: { flex: 1, fontSize: 12.5, color: colors.textSecondary, lineHeight: 18 },
});
