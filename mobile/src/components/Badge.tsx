import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { colors } from '../theme/tokens';

type Tone = 'warn' | 'danger' | 'success' | 'info' | 'neutral';

const TONES: Record<Tone, { bg: string; fg: string }> = {
  warn: { bg: colors.warningBg, fg: colors.warningText },
  danger: { bg: colors.dangerBg, fg: colors.dangerText },
  success: { bg: colors.successBg, fg: colors.successText },
  info: { bg: colors.accentBg, fg: colors.accentText },
  neutral: { bg: colors.disabledBorder, fg: colors.textSecondary },
};

export default function Badge({ label, tone = 'neutral' }: { label: string; tone?: Tone }) {
  const t = TONES[tone];
  return (
    <View style={[styles.badge, { backgroundColor: t.bg }]}>
      <Text style={[styles.text, { color: t.fg }]}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  badge: { borderRadius: 6, paddingHorizontal: 7, paddingVertical: 2, alignSelf: 'flex-start' },
  text: { fontSize: 10.5, fontWeight: '700', letterSpacing: 0.3 },
});
