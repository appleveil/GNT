<script setup>
import { ref, watch } from 'vue'
import api from '@/api/axios'
import { readApiError } from '@/utils/apiError'
import { useToast } from '@/composables/useToast'

// Any logged-in role changes their OWN password (added 2026-12-12) — a
// Cashier mid-game-day no longer waits on the Owner. POST /auth/change-password/.
const props = defineProps({ open: Boolean })
const emit = defineEmits(['close'])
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
    toast.success('Password changed.')
    emit('close')
  } catch (err) {
    error.value = readApiError(err).message
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div v-if="open" class="overlay" @click.self="submitting || emit('close')">
    <form class="sheet" @submit.prevent="submit">
      <div class="grip" />
      <div class="sheet-title">Change password</div>
      <label class="lbl">Current password</label>
      <input v-model="current" type="password" autocomplete="current-password" />
      <label class="lbl">New password</label>
      <input v-model="next" type="password" autocomplete="new-password" />
      <label class="lbl">Confirm new password</label>
      <input v-model="confirm" type="password" autocomplete="new-password" />
      <p v-if="error" class="pin-error">{{ error }}</p>
      <div class="spacer" />
      <div class="actions">
        <button class="btn btn--secondary" type="button" :disabled="submitting" @click="emit('close')">Cancel</button>
        <button class="btn btn--primary" type="submit" :disabled="submitting">
          {{ submitting ? 'Saving…' : 'Change password' }}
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
.lbl { font-size: 12px; color: var(--text-secondary); margin: 12px 0 4px; }
.pin-error { text-align: center; font-size: 12.5px; color: var(--danger); margin-top: 12px; }
.spacer { flex-grow: 1; min-height: 20px; }
.actions { display: flex; gap: 14px; margin-top: 8px; }
.actions .btn { flex: 1; }
</style>
