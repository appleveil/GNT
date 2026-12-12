/**
 * src/composables/useNetworkActivity.js
 *
 * Tracks whether the app is waiting on the network (added 2026-12-12) so the
 * UI can show a visible "something is happening" bar, and a "slow connection"
 * note if it drags. Fed by the axios interceptors (in-flight request count)
 * and the router (page chunk loading). Background polls pass `silent: true`
 * so the bar doesn't flicker every few seconds.
 */
import { ref, computed } from 'vue'

const SLOW_AFTER_MS = 8000

const pending = ref(0)
const navigating = ref(false)
const slow = ref(false)
let slowTimer = null

const busy = computed(() => pending.value > 0 || navigating.value)

function sync() {
  if (busy.value) {
    if (!slowTimer && !slow.value) slowTimer = setTimeout(() => { slow.value = true }, SLOW_AFTER_MS)
  } else {
    clearTimeout(slowTimer)
    slowTimer = null
    slow.value = false
  }
}

export function beginRequest() { pending.value++; sync() }
export function endRequest() { pending.value = Math.max(0, pending.value - 1); sync() }
export function setNavigating(v) { navigating.value = v; sync() }

export function useNetworkActivity() {
  return { busy, slow }
}
