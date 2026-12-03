import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { OutlineDangerButton, Screen } from '../components/ui';
import { colors, spacing } from '../theme/tokens';

/** Temporary stand-in while a tab's real screens are being built. */
export default function PlaceholderScreen({
  title,
  subtitle,
  onLogout,
}: {
  title: string;
  subtitle?: string;
  onLogout?: () => void;
}) {
  const insets = useSafeAreaInsets();
  return (
    <Screen>
      <View style={[styles.body, { paddingTop: insets.top + spacing.xl }]}>
        <Text style={styles.title}>{title}</Text>
        <Text style={styles.subtitle}>{subtitle ?? 'Coming soon.'}</Text>
        {onLogout ? <OutlineDangerButton title="Log out" onPress={onLogout} /> : null}
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { paddingHorizontal: spacing.xl },
  title: { fontSize: 22, fontWeight: '700', color: colors.textPrimary },
  subtitle: { fontSize: 14, color: colors.textSecondary, marginTop: spacing.sm, marginBottom: spacing.lg },
});
