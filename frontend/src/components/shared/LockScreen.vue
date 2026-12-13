<script setup>
/**
 * src/components/shared/LockScreen.vue
 *
 * The idle lock (2026-12-13): covers the whole app, asks the signed-in Cashier
 * for their PIN, and unlocks with the game and session untouched. "Sign out"
 * is the way out for someone else taking the till. Wrong tries count toward the
 * same lockout as a login (POST /auth/unlock/).
 */
import { nextTick, onMounted, ref } from 'vue'
import api from '@/api/axios'
import { readApiError } from '@/utils/apiError'

const emit = defineEmits(['unlocked', 'sign-out'])
const secret = ref('')
const error = ref('')
const busy = ref(false)
const input = ref(null)

onMounted(() => nextTick(() => input.value?.focus()))

async function onSubmit() {
  if (!secret.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await api.post('/auth/unlock/', { secret: secret.value })
    secret.value = ''
    emit('unlocked')
  } catch (err) {
    secret.value = ''
    error.value = readApiError(err, 'Could not unlock.').message
    if (err.response?.data?.locked) emit('sign-out') // too many wrong tries
    nextTick(() => input.value?.focus())
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="lock" role="dialog" aria-modal="true" aria-label="Screen locked">
    <form class="lock-card card" @submit.prevent="onSubmit">
      <div class="eyebrow">Screen locked</div>
      <p class="muted">Enter your PIN to carry on. Your game is kept.</p>
      <input
        ref="input" v-model="secret" type="password" inputmode="numeric" autocomplete="off"
        class="ff lock-input" placeholder="PIN" :disabled="busy"
      >
      <p v-if="error" class="form-error">{{ error }}</p>
      <div class="lock-actions">
        <button class="btn btn--secondary" type="button" @click="emit('sign-out')">Sign out</button>
        <button class="btn btn--primary" type="submit" :disabled="busy || !secret">{{ busy ? 'Checking…' : 'Unlock' }}</button>
      </div>
    </form>
  </div>
</template>

<style scoped>
.lock {
  position: fixed; inset: 0; z-index: 9999; display: flex; align-items: center; justify-content: center;
  background: var(--bg, #f4f4f2); padding: 16px;
}
.lock-card { width: 100%; max-width: 340px; display: flex; flex-direction: column; gap: 12px; }
.lock-input { text-align: center; font-size: 22px; letter-spacing: 6px; }
.lock-actions { display: flex; gap: 8px; justify-content: flex-end; }
</style>
