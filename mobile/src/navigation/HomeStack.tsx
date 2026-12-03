import React from 'react';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import DashboardScreen from '../screens/DashboardScreen';
import SettingsScreen from '../screens/SettingsScreen';
import ActivityLogScreen from '../screens/ActivityLogScreen';
import type { HomeStackParamList } from './types';
import { stackHeader } from './stackHeader';

const Stack = createNativeStackNavigator<HomeStackParamList>();

/** Home tab: the dashboard, with Settings and the Activity log (from the account menu) pushed on top. */
export default function HomeStack() {
  return (
    <Stack.Navigator screenOptions={{ ...stackHeader, headerBackTitle: 'Home' }}>
      <Stack.Screen name="Dashboard" component={DashboardScreen} options={{ headerShown: false }} />
      <Stack.Screen name="Settings" component={SettingsScreen} options={{ title: 'Settings' }} />
      <Stack.Screen name="ActivityLog" component={ActivityLogScreen} options={{ title: 'Activity log' }} />
    </Stack.Navigator>
  );
}
