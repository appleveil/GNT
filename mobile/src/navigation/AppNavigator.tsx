import React from 'react';
import { ActivityIndicator, View } from 'react-native';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { useAuth } from '../auth/AuthContext';
import LoginScreen from '../screens/LoginScreen';
import PlaceholderScreen from '../screens/PlaceholderScreen';
import HomeStack from './HomeStack';
import PayoutsScreen from '../screens/PayoutsScreen';
import PlayersStack from './PlayersStack';
import DealsStack from './DealsStack';
import { PayoutBadgeProvider, usePayoutBadge } from '../state/PayoutBadge';
import { DealsTabIcon, HomeTabIcon, LedgersTabIcon, PayoutsTabIcon, PlayersTabIcon } from '../components/icons';
import { colors } from '../theme/tokens';

const Tab = createBottomTabNavigator();
const Stack = createNativeStackNavigator();

const tabBarStyle = { backgroundColor: colors.surface, borderTopColor: colors.border };

// Each tab will own a native stack (drill-down screens) as its feature lands;
// for now each is a single placeholder screen.
function tabScreen(title: string) {
  const Component = () => <PlaceholderScreen title={title} />;
  Component.displayName = `${title}Screen`;
  return Component;
}

const LedgersScreen = tabScreen('Ledgers');

function Tabs() {
  const { count } = usePayoutBadge();
  return (
    <Tab.Navigator
      screenOptions={{
        headerShown: false,
        // Leaving a tab resets its stack to the root, so coming back never resumes a deep screen.
        popToTopOnBlur: true,
        tabBarActiveTintColor: colors.accentText,
        tabBarInactiveTintColor: colors.textTertiary,
        tabBarStyle,
        tabBarLabelStyle: { fontSize: 10.5, fontWeight: '600' },
      }}
    >
      <Tab.Screen name="HomeTab" component={HomeStack} options={{ title: 'Home', tabBarIcon: ({ color }) => <HomeTabIcon color={color} /> }} />
      <Tab.Screen
        name="PayoutsTab"
        component={PayoutsScreen}
        options={{
          title: 'Payouts',
          tabBarBadge: count > 0 ? count : undefined,
          tabBarBadgeStyle: { backgroundColor: colors.danger, fontSize: 10 },
          tabBarIcon: ({ color }) => <PayoutsTabIcon color={color} />,
        }}
      />
      <Tab.Screen name="PlayersTab" component={PlayersStack} options={{ title: 'Players', tabBarIcon: ({ color }) => <PlayersTabIcon color={color} /> }} />
      <Tab.Screen name="LedgersTab" component={LedgersScreen} options={{ title: 'Ledgers', tabBarIcon: ({ color }) => <LedgersTabIcon color={color} /> }} />
      <Tab.Screen name="DealsTab" component={DealsStack} options={{ title: 'Deals', tabBarIcon: ({ color }) => <DealsTabIcon color={color} /> }} />
    </Tab.Navigator>
  );
}

function MainWithBadge() {
  return (
    <PayoutBadgeProvider>
      <Tabs />
    </PayoutBadgeProvider>
  );
}

/** Auth gate: Login while signed out, the tab shell once an Owner is signed in. */
export default function AppNavigator() {
  const { user, booting } = useAuth();

  if (booting) {
    return (
      <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.bg }}>
        <ActivityIndicator color={colors.accent} />
      </View>
    );
  }

  return (
    <Stack.Navigator screenOptions={{ headerShown: false }}>
      {user ? <Stack.Screen name="Main" component={MainWithBadge} /> : <Stack.Screen name="Login" component={LoginScreen} />}
    </Stack.Navigator>
  );
}
