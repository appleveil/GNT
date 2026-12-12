<script setup>
import { computed, ref, watch } from 'vue'
import { useAuthStore } from '@/stores/auth'
import api from '@/api/axios'
import { readApiError } from '@/utils/apiError'
import { useToast } from '@/composables/useToast'

// Any logged-in role changes their OWN password (added 2026-12-12) — a
// Cashier mid-game-day no longer waits on the Owner. POST /auth/change-password/.
// `forced` = a cashier switching their old password to a PIN (no cancel).
const props = defineProps({ open: Boolean, forced: Boolean })
const auth = useAuthStore()
// A forced change is a PIN for a Cashier, a new password for anyone else (a new Owner's temporary password).
const pinMode = computed(() => props.forced && auth.user?.role === 'CASHIER')
const emit = defineEmits(['close', 'changed'])
const toast = useToast()

const current = ref('')
const next = ref('')
const confirm = ref('')
const submitting = ref(false)
const error = ref('')

watch(() => props.open, isOpen => {
  if (isOpen) { current.value = ''; next.value = ''; confirm.value = ''; error.value = '' }
})

async function submit() {
  error.value = ''
  if (!current.value || !next.value) { error.value = 'Fill in every field.'; return }
  if (next.value !== confirm.value) { error.value = 'The new passwords do not match.'; return }
  submitting.value = true
  try {
    await api.post('/auth/change-password/', {
      current_password: current.value,
      new_password: next.value,
      refresh: localStorage.getItem('refresh_token') || undefined,
    })
    toast.success(pinMode ? 'PIN set.' : 'Password changed.')
    emit('changed')
    emit('close')
  } catch (err) {
    error.value = readApiError(err).message
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div v-if="open" class="overlay" @click.self="submitting || forced || emit('close')">
    <form class="sheet" @submit.prevent="submit">
      <div class="grip" />
      <div class="sheet-title">{{ pinMode ? 'Set your PIN' : forced ? 'Set a new password' : 'Change password' }}</div>
      <p v-if="pinMode" class="hint">Cashiers now sign in with a 4-6 digit PIN. Enter your current password, then choose a PIN.</p>
      <p v-else-if="forced" class="hint">Your password was set for you. Enter it, then choose your own new password.</p>
      <label class="lbl">Current password</label>
      <input v-model="current" type="password" autocomplete="current-password" />
      <label class="lbl">New password</label>
      <input v-model="next" type="password" autocomplete="new-password" :inputmode="pinMode ? 'numeric' : 'text'" />
      <label class="lbl">Confirm new password</label>
      <input v-model="confirm" type="password" autocomplete="new-password" :inputmode="pinMode ? 'numeric' : 'text'" />
      <p v-if="error" class="pin-error">{{ error }}</p>
      <div class="spacer" />
      <div class="actions">
        <button v-if="!forced" class="btn btn--secondary" type="button" :disabled="submitting" @click="emit('close')">Cancel</button>
        <button class="btn btn--primary" type="submit" :disabled="submitting">
          {{ submitting ? 'Saving…' : pinMode ? 'Set PIN' : 'Change password' }}
        </button>
      </div>
    </form>
  </div>
</template>

<style scoped>
.overlay {
  position: fixed; inset: 0; background: rgba(20, 25, 32, 0.5);
  display: flex; align-items: flex-end; justify-content: center; z-index: 100;
}
.sheet {
  width: 100%; max-width: 480px; background: var(--surface); border-radius: 20px 20px 0 0;
  box-shadow: 0 -6px 28px rgba(20, 25, 32, 0.25); padding: 16px 28px 28px;
  display: flex; flex-direction: column; max-height: 90vh; overflow-y: auto;
}
.grip { width: 44px; height: 5px; border-radius: 3px; background: var(--border); align-self: center; margin-bottom: 18px; }
.sheet-title { font-size: 18px; font-weight: 700; color: var(--text-primary); text-align: center; margin-bottom: 8px; }
.hint { font-size: 12.5px; color: var(--text-secondary); text-align: center; margin-bottom: 4px; }
.lbl { font-size: 12px; color: var(--text-secondary); margin: 12px 0 4px; }
.pin-error { text-align: center; font-size: 12.5px; color: var(--danger); margin-top: 12px; }
.spacer { flex-grow: 1; min-height: 20px; }
.actions { display: flex; gap: 14px; margin-top: 8px; }
.actions .btn { flex: 1; }
</style>
