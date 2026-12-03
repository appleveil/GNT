import { colors } from '../theme/tokens';

/** Native-stack header look shared by every tab's drill-down screens. */
export const stackHeader = {
  headerShadowVisible: false,
  headerStyle: { backgroundColor: colors.bg },
  headerTintColor: colors.accentText,
  headerTitleStyle: { color: colors.textPrimary, fontWeight: '700' as const },
};
