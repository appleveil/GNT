import React from 'react';
import { Text } from 'react-native';
import Page from '../components/Page';
import { Card } from '../components/ui';
import { colors } from '../theme/tokens';

/** Placeholder until the club settings screens land (approval toggles, payout threshold, tables, FX rates). */
export default function SettingsScreen() {
  return (
    <Page underHeader>
      <Card>
        <Text style={{ fontSize: 14, fontWeight: '700', color: colors.textPrimary }}>Club settings</Text>
        <Text style={{ fontSize: 13, color: colors.textSecondary, marginTop: 6, lineHeight: 19 }}>
          Coming soon. Approval rules, the payout threshold, tables and exchange rates will be managed here.
        </Text>
      </Card>
    </Page>
  );
}
