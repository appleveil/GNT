import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { ChevronRightIcon } from '../../components/icons';
import Page from '../../components/Page';
import type { LedgersStackParamList } from '../../navigation/types';
import { colors, radii, spacing } from '../../theme/tokens';

const LEDGERS: { route: 'GameDays' | 'OffTable' | 'DealsLedger' | 'MainAccount'; title: string; description: string }[] = [
  { route: 'GameDays', title: 'Game Days', description: "Every game-day's chips, payments and rake — open a night for the player-by-player detail." },
  { route: 'OffTable', title: 'Off-table', description: 'Activity recorded outside any game-day — deals, write-offs and direct payments.' },
  { route: 'DealsLedger', title: 'Deals', description: 'Profit-split performance — SPA Out, SPA In and ROI for every game-day with an active deal.' },
  { route: 'MainAccount', title: 'Main Account', description: "The club's own bank account — deposits in, payouts out, no chip activity." },
];

/** Ledgers home: one card per ledger, each opening its own screen. */
export default function LedgersHomeScreen() {
  const nav = useNavigation<NativeStackNavigationProp<LedgersStackParamList>>();
  return (
    <Page title="Ledgers">
      {LEDGERS.map((l) => (
        <Pressable key={l.route} onPress={() => nav.navigate(l.route)} accessibilityRole="button" style={styles.card}>
          <View style={{ flex: 1 }}>
            <Text style={styles.title}>{l.title}</Text>
            <Text style={styles.desc}>{l.description}</Text>
          </View>
          <ChevronRightIcon color={colors.textTertiary} />
        </Pressable>
      ))}
    </Page>
  );
}

const styles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.lg,
    marginBottom: spacing.sm,
  },
  title: { fontSize: 15, fontWeight: '700', color: colors.textPrimary },
  desc: { fontSize: 12.5, color: colors.textSecondary, marginTop: 3, lineHeight: 18 },
});
