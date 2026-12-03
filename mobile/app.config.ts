import type { ExpoConfig } from 'expo/config';

// The API address is injected per build (see eas.json's build profiles) via
// EXPO_PUBLIC_API_URL — one build serves one club, because the backend
// (django-tenants) picks the club from the request's Host header.
const config: ExpoConfig = {
  name: 'LPC Owner',
  slug: 'lpc-owner',
  version: '1.0.0',
  orientation: 'portrait',
  icon: './assets/icon.png',
  userInterfaceStyle: 'light',
  ios: {
    supportsTablet: true,
    bundleIdentifier: 'com.lpc.owner',
  },
  android: {
    package: 'com.lpc.owner',
    adaptiveIcon: {
      backgroundColor: '#E6F4FE',
      foregroundImage: './assets/android-icon-foreground.png',
      backgroundImage: './assets/android-icon-background.png',
      monochromeImage: './assets/android-icon-monochrome.png',
    },
    predictiveBackGestureEnabled: false,
  },
  web: {
    favicon: './assets/favicon.png',
  },
  plugins: ['expo-secure-store', '@react-native-community/datetimepicker'],
};

export default config;
