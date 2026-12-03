import React from 'react';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import DealsScreen from '../screens/DealsScreen';
import DealPickerScreen from '../screens/DealPickerScreen';
import DealFixedScreen from '../screens/DealFixedScreen';
import DealTransferScreen from '../screens/DealTransferScreen';
import DealProfitSplitScreen from '../screens/DealProfitSplitScreen';
import type { DealsStackParamList } from './types';
import { stackHeader } from './stackHeader';

const Stack = createNativeStackNavigator<DealsStackParamList>();

const header = { ...stackHeader, headerBackTitle: 'Back' };

/** Deals tab: player list → deal-type picker → Fixed / Transfer / Stake & Profit Split. */
export default function DealsStack() {
  return (
    <Stack.Navigator screenOptions={header}>
      <Stack.Screen name="DealsHome" component={DealsScreen} options={{ headerShown: false }} />
      <Stack.Screen name="DealPicker" component={DealPickerScreen} options={{ title: 'Deal', headerBackTitle: 'Deals' }} />
      <Stack.Screen name="DealFixed" component={DealFixedScreen} options={{ title: 'Fixed' }} />
      <Stack.Screen name="DealTransfer" component={DealTransferScreen} options={{ title: 'Transfer' }} />
      <Stack.Screen name="DealProfitSplit" component={DealProfitSplitScreen} options={{ title: 'Stake and Profit Split' }} />
    </Stack.Navigator>
  );
}
