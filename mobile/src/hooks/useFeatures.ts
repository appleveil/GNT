import { useApi } from './useApi';
import type { ClubSettings } from '../types/api';

/**
 * Platform plan features for this club (2026-12-12), from GET /club-settings/.
 * A missing key or a not-yet-loaded response counts as ON — the server is the
 * real gate, this only hides the buttons.
 */
export function useFeatures() {
  const settings = useApi<ClubSettings>('/club-settings/');
  const features = settings.data?.features ?? {};
  return { featureOn: (key: string) => features[key] !== false };
}
