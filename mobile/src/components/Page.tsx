import React from 'react';
import { ActivityIndicator, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Banner, Screen } from './ui';
import { colors, spacing } from '../theme/tokens';

/**
 * Standard scrolling page: safe-area-aware title, pull-to-refresh, and the
 * loading / error states every data screen needs. Pass `loading` only for the
 * first load — refreshes keep showing existing content.
 */
export default function Page({
  title,
  subtitle,
  loading,
  error,
  refreshing,
  onRefresh,
  children,
  underHeader,
  headerRight,
}: {
  title?: string;
  subtitle?: string;
  /** True when a native stack header already covers the status bar, so no top inset is added. */
  underHeader?: boolean;
  /** Pinned to the top-right of the title row (e.g. the account menu). */
  headerRight?: React.ReactNode;
  loading?: boolean;
  error?: string | null;
  refreshing?: boolean;
  onRefresh?: () => void;
  children?: React.ReactNode;
}) {
  const insets = useSafeAreaInsets();
  return (
    <Screen>
      <ScrollView
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
        contentContainerStyle={{ paddingTop: (underHeader ? 0 : insets.top) + spacing.lg, paddingHorizontal: spacing.lg, paddingBottom: spacing.xl * 2 }}
        refreshControl={onRefresh ? <RefreshControl refreshing={!!refreshing} onRefresh={onRefresh} tintColor={colors.accent} /> : undefined}
      >
        {title || headerRight ? (
          <View style={styles.titleRow}>
            <Text style={[styles.title, { flex: 1 }]}>{title}</Text>
            {headerRight}
          </View>
        ) : null}
        {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : title ? <View style={{ height: spacing.lg }} /> : null}
        {error ? <Banner tone="danger">{error}</Banner> : null}
        {loading ? <ActivityIndicator color={colors.accent} style={{ marginTop: spacing.xl }} /> : children}
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  title: { fontSize: 24, fontWeight: '700', color: colors.textPrimary },
  subtitle: { fontSize: 13.5, color: colors.textSecondary, marginTop: spacing.xs, marginBottom: spacing.lg, lineHeight: 19 },
});
