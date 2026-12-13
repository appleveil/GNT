import type { ExpoConfig } from 'expo/config';

// The API address is injected per build (see eas.json's build profiles) via
// EXPO_PUBLIC_API_URL — one build serves one club, because the backend
// (django-tenants) picks the club from the request's Host header.
// APP_VARIANT (set per build profile in eas.json) gives each club its own app name
// and bundle id, so several clubs' apps can be installed on one phone. Unset = the
// original app. The slug stays the same: it ties every variant to one EAS project.
const VARIANTS: Record<string, { name: string; id: string }> = {
  elucid: { name: 'Elucid Owner', id: 'elucid' },
  ocean7: { name: 'Ocean 7 Owner', id: 'ocean7' },
};
const variant = VARIANTS[process.env.APP_VARIANT ?? ''];
const idSuffix = variant ? `.${variant.id}` : '';

const config: ExpoConfig = {
  name: variant?.name ?? 'LPC Owner',
  slug: 'lpc-owner',
  version: '1.0.0',
  owner: 'appleveil',
  extra: { eas: { projectId: '2d735b13-4be3-4850-a17e-683e6dfe5ede' } },
  orientation: 'portrait',
  icon: './assets/icon.png',
  userInterfaceStyle: 'light',
  ios: {
    supportsTablet: true,
    bundleIdentifier: `com.lpc.owner${idSuffix}`,
    // Apple Development team used to sign local device builds (appleveil@gmail.com).
    appleTeamId: '9MLFNBAVKL',
  },
  android: {
    package: `com.lpc.owner${idSuffix}`,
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
  plugins: [
    'expo-secure-store',
    '@react-native-community/datetimepicker',
    // iOS 27 (Xcode 27 SDK) kills apps that don't use the UIKit scene lifecycle at launch.
    // Expo SDK 58+ does this by default, so this can be removed after upgrading.
    ['expo-build-properties', { ios: { enableSceneSupport: true } }],
  ],
};

export default config;
