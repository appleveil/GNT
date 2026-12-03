import React from 'react';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import LedgersHomeScreen from '../screens/ledgers/LedgersHomeScreen';
import GameDaysScreen from '../screens/ledgers/GameDaysScreen';
import GameDayDetailScreen from '../screens/ledgers/GameDayDetailScreen';
import GameDayPlayerScreen from '../screens/ledgers/GameDayPlayerScreen';
import OffTableScreen from '../screens/ledgers/OffTableScreen';
import DealsLedgerScreen from '../screens/ledgers/DealsLedgerScreen';
import DealsLedgerDayScreen from '../screens/ledgers/DealsLedgerDayScreen';
import MainAccountScreen from '../screens/ledgers/MainAccountScreen';
import type { LedgersStackParamList } from './types';
import { stackHeader } from './stackHeader';

const Stack = createNativeStackNavigator<LedgersStackParamList>();

const header = { ...stackHeader, headerBackTitle: 'Back' };

/** Ledgers tab: the four ledgers (Game Days, Off-table, Deals, Main Account) and their drill-downs. */
export default function LedgersStack() {
  return (
    <Stack.Navigator screenOptions={header}>
      <Stack.Screen name="LedgersHome" component={LedgersHomeScreen} options={{ headerShown: false }} />
      <Stack.Screen name="GameDays" component={GameDaysScreen} options={{ title: 'Game Days' }} />
      <Stack.Screen name="GameDayDetail" component={GameDayDetailScreen} options={({ route }) => ({ title: `Game-Day #${route.params.number}` })} />
      <Stack.Screen name="GameDayPlayer" component={GameDayPlayerScreen} options={{ title: 'Player activity' }} />
      <Stack.Screen name="OffTable" component={OffTableScreen} options={{ title: 'Off-table' }} />
      <Stack.Screen name="DealsLedger" component={DealsLedgerScreen} options={{ title: 'Deals' }} />
      <Stack.Screen name="DealsLedgerDay" component={DealsLedgerDayScreen} options={({ route }) => ({ title: `Game-Day #${route.params.number}` })} />
      <Stack.Screen name="MainAccount" component={MainAccountScreen} options={{ title: 'Main Account' }} />
    </Stack.Navigator>
  );
}
