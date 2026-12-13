/**
 * src/composables/useIdleLock.js
 *
 * Idle screen lock for a Cashier (2026-12-13). After `minutes` with no touch,
 * key or pointer activity the screen locks; the PIN unlocks it with the session
 * and game kept. The locked flag lives in sessionStorage so a reload can't be
 * used to skip it. `minutes` of 0 (or null) turns it off.
 */
import { onBeforeUnmount, ref, watch } from 'vue'

const KEY = 'screen.locked'
const EVENTS = ['pointerdown', 'keydown', 'touchstart', 'wheel']

export function useIdleLock(minutes, enabled) {
  const locked = ref(sessionStorage.getItem(KEY) === '1')
  let timer = null

  function lock() {
    locked.value = true
    sessionStorage.setItem(KEY, '1')
  }
  function unlock() {
    locked.value = false
    sessionStorage.removeItem(KEY)
    arm()
  }
  function arm() {
    clearTimeout(timer)
    const m = Number(minutes.value)
    if (!enabled.value || !m || locked.value) return
    timer = setTimeout(lock, m * 60 * 1000)
  }
  function onActivity() {
    if (!locked.value) arm()
  }

  EVENTS.forEach(e => window.addEventListener(e, onActivity, { passive: true }))
  watch([minutes, enabled, locked], arm, { immediate: true })
  onBeforeUnmount(() => {
    clearTimeout(timer)
    EVENTS.forEach(e => window.removeEventListener(e, onActivity))
  })
  return { locked, lock, unlock }
}
