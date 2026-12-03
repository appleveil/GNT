import React from 'react';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import PlayersScreen from '../screens/PlayersScreen';
import PlayerLedgerScreen from '../screens/PlayerLedgerScreen';
import PlayerPayoutScreen from '../screens/PlayerPayoutScreen';
import type { PlayersStackParamList } from './types';
import { stackHeader } from './stackHeader';

const Stack = createNativeStackNavigator<PlayersStackParamList>();

const header = { ...stackHeader, headerBackTitle: 'Players' };

/** Players tab: the roster, with the ledger and payout screens pushed on top. */
export default function PlayersStack() {
  return (
    <Stack.Navigator screenOptions={header}>
      <Stack.Screen name="PlayersList" component={PlayersScreen} options={{ headerShown: false }} />
      <Stack.Screen name="PlayerLedger" component={PlayerLedgerScreen} options={{ title: 'Ledger' }} />
      <Stack.Screen name="PlayerPayout" component={PlayerPayoutScreen} options={{ title: 'Payout' }} />
    </Stack.Navigator>
  );
}
