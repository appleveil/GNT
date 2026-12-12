<script setup>
import { ref, computed } from 'vue'
import api from '@/api/axios'
import { formatAmountForDisplay, parseAmountInput } from '@/utils/amountInput'
import { useToast } from '@/composables/useToast'
import { readApiError } from '@/utils/apiError'

// Owner-only "Payment received" (added 2026-12-12), reached from the Players
// page's ⋮ menu — records a payment that arrived OUTSIDE any game-day (e.g.
// settling a balance after a game-day closed). Posts game_day: null, so it
// lands in the Off-table ledger; the backend skips the Floor Manager PIN for
// an Owner's off-day cash (services.record_transaction) and rejects anyone
// else. The receiving-bank picker is added with the club bank accounts work.
const props = defineProps({
  player: { type: Object, required: true }, // { id, display_name }
})
const emit = defineEmits(['close', 'saved'])
const toast = useToast()

const METHODS = [
  { value: 'PAYMENT_CASH', label: 'Cash' },
  { value: 'PAYMENT_TRANSFER', label: 'Transfer' },
  { value: 'PAYMENT_POS', label: 'POS' },
]
const method = ref('PAYMENT_TRANSFER')
const amountInput = ref('')
const displayAmount = computed(() => formatAmountForDisplay(amountInput.value))
const notes = ref('')
const submitting = ref(false)
const error = ref('')
const canSubmit = computed(() => Number(amountInput.value) > 0 && !submitting.value)

async function onSubmit() {
  if (!canSubmit.value) return
  error.value = ''
  submitting.value = true
  try {
    await api.post('/transactions/', {
      game_day: null,
      player: props.player.id,
      type: method.value,
      amount: String(Math.round(Number(amountInput.value))),
      notes: notes.value,
    })
    toast.success('Payment recorded.')
    emit('saved')
  } catch (err) {
    error.value = readApiError(err, 'Could not record this payment.').message
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="overlay" @click.self="submitting || emit('close')">
    <div class="dialog card">
      <div class="head">
        <div class="eyebrow">{{ player.display_name }} &mdash; payment received</div>
        <button class="close-btn" type="button" @click="emit('close')">&times;</button>
      </div>

      <form class="form" @submit.prevent="onSubmit">
        <div class="field">
          <span class="field-label">Method</span>
          <div class="methods">
            <label v-for="m in METHODS" :key="m.value" class="method">
              <input v-model="method" type="radio" :value="m.value" /> {{ m.label }}
            </label>
          </div>
        </div>
        <label class="field">
          <span class="field-label">Amount (₦)</span>
          <input
            :value="displayAmount" type="text" inputmode="numeric" class="ff"
            @input="e => (amountInput = parseAmountInput(e.target.value))"
          />
        </label>
        <label class="field">
          <span class="field-label">Note <span class="opt">(optional)</span></span>
          <input v-model="notes" type="text" class="ff ff--text" />
        </label>
        <span class="field-hint">Recorded outside a game-day — it appears in the Off-table ledger.</span>
        <p v-if="error" class="form-error">{{ error }}</p>
        <div class="actions">
          <button class="btn btn--secondary" type="button" :disabled="submitting" @click="emit('close')">Cancel</button>
          <button class="btn btn--primary" type="submit" :disabled="!canSubmit">{{ submitting ? 'Saving…' : 'Record payment' }}</button>
        </div>
      </form>
    </div>
  </div>
</template>

<style scoped>
.overlay {
  position: fixed; inset: 0; background: rgba(20, 25, 32, 0.5);
  display: flex; align-items: center; justify-content: center; z-index: 100;
}
.dialog { width: 400px; max-width: 92vw; box-shadow: var(--shadow-md); padding: 24px; }
.head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 16px; }
.eyebrow { font-size: 11px; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase; color: var(--text-tertiary); }
.close-btn { border: none; background: none; font-size: 22px; line-height: 1; color: var(--text-tertiary); cursor: pointer; flex-shrink: 0; }
.form { display: flex; flex-direction: column; gap: 14px; }
.field { display: flex; flex-direction: column; gap: 6px; }
.field-label { font-size: 12px; font-weight: 600; color: var(--text-secondary); }
.opt { font-weight: 400; color: var(--text-tertiary); }
.field-hint { font-size: 11.5px; color: var(--text-tertiary); line-height: 1.4; }
.methods { display: flex; gap: 16px; }
.method { display: flex; align-items: center; gap: 6px; font-size: 13.5px; color: var(--text-primary); }
.ff {
  height: var(--control-row-min); border: 1px solid var(--border-strong); border-radius: var(--radius-sm);
  padding: 0 12px; font-family: var(--font-mono); font-size: 14px; color: var(--text-primary); background: var(--surface);
}
.ff--text { font-family: var(--font-sans); }
.ff:focus { outline: none; border-color: var(--accent); }
.form-error { font-size: 12.5px; color: var(--danger); }
.actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 4px; }
</style>
