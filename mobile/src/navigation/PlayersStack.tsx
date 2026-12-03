import React from 'react';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import PlayersScreen from '../screens/PlayersScreen';
import PlayerLedgerScreen from '../screens/PlayerLedgerScreen';
import PlayerPayoutScreen from '../screens/PlayerPayoutScreen';
import DealPickerScreen from '../screens/DealPickerScreen';
import DealFixedScreen from '../screens/DealFixedScreen';
import DealTransferScreen from '../screens/DealTransferScreen';
import DealProfitSplitScreen from '../screens/DealProfitSplitScreen';
import type { PlayersStackParamList } from './types';
import { stackHeader } from './stackHeader';

const Stack = createNativeStackNavigator<PlayersStackParamList>();

const header = { ...stackHeader, headerBackTitle: 'Players' };

/**
 * Players tab: the roster, with the ledger, payout and deal screens pushed on top.
 * The deal screens are the same components the Deals tab uses, registered here so
 * a deal opened from a player has its own back stack and returns to the roster.
 */
export default function PlayersStack() {
  return (
    <Stack.Navigator screenOptions={header}>
      <Stack.Screen name="PlayersList" component={PlayersScreen} options={{ headerShown: false }} />
      <Stack.Screen name="PlayerLedger" component={PlayerLedgerScreen} options={{ title: 'Ledger' }} />
      <Stack.Screen name="PlayerPayout" component={PlayerPayoutScreen} options={{ title: 'Payout' }} />
      <Stack.Screen name="DealPicker" component={DealPickerScreen} options={{ headerShown: false }} />
      <Stack.Screen name="DealFixed" component={DealFixedScreen} options={{ title: 'Fixed', headerBackTitle: 'Back' }} />
      <Stack.Screen name="DealTransfer" component={DealTransferScreen} options={{ title: 'Transfer', headerBackTitle: 'Back' }} />
      <Stack.Screen
        name="DealProfitSplit"
        component={DealProfitSplitScreen}
        options={{ title: 'Stake and Profit Split', headerBackTitle: 'Back' }}
      />
    </Stack.Navigator>
  );
}
