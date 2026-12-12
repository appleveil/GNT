<script setup>
/**
 * src/components/shared/MoveTableModal.vue
 *
 * "Move to another table" (2026-12-12): a player takes their chips from the game
 * they're at to another open game. Only games that use the same chips are offered.
 * The Cashier at the source records it; the destination's Cashier then accepts it
 * (or sends it back) — see gaming.services.move_between_tables.
 */
import { ref, computed } from 'vue'
import api from '@/api/axios'
import { useGameDayStore } from '@/stores/gameDay'
import { formatAmountForDisplay, parseAmountInput } from '@/utils/amountInput'
import { useToast } from '@/composables/useToast'
import { readApiError } from '@/utils/apiError'

const props = defineProps({
  player: { type: Object, required: true }, // { id, display_name }
  defaultAmount: { type: [Number, String], default: '' },
})
const emit = defineEmits(['close', 'moved'])
const gameDay = useGameDayStore()
const toast = useToast()

// Same chips only: chip_set must match the game being left.
const destinations = computed(() =>
  gameDay.openGames.filter(g => g.id !== gameDay.current?.id && g.chip_set === gameDay.current?.chip_set),
)
const destinationId = ref(destinations.value[0]?.id ?? null)
const amountInput = ref(props.defaultAmount ? String(props.defaultAmount) : '')
const displayAmount = computed(() => formatAmountForDisplay(amountInput.value))
const submitting = ref(false)
const error = ref('')

async function onSubmit() {
  error.value = ''
  if (!destinationId.value) { error.value = 'Pick the game to move to.'; return }
  if (!amountInput.value) { error.value = 'Enter the chips counted.'; return }
  submitting.value = true
  try {
    await api.post(`/game-days/${gameDay.current.id}/move/`, {
      player: props.player.id, destination: destinationId.value, amount: amountInput.value,
    })
    toast.success(`${props.player.display_name} moved — the other table needs to accept.`)
    emit('moved')
  } catch (err) {
    error.value = readApiError(err, 'Could not move the chips.').message
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="overlay" @click.self="submitting || emit('close')">
    <div class="dialog card">
      <div class="head">
        <div class="eyebrow">{{ player.display_name }} &mdash; move to another table</div>
        <button class="close-btn" type="button" @click="emit('close')">&times;</button>
      </div>
      <p v-if="!destinations.length" class="muted">
        No other open game uses the same chips. To change to a different kind of game, cash out here and buy in there.
      </p>
      <form v-else class="form" @submit.prevent="onSubmit">
        <label class="field">
          <span class="field-label">Move to</span>
          <select v-model="destinationId" class="ff">
            <option v-for="g in destinations" :key="g.id" :value="g.id">{{ gameDay.gameLabel(g) }}</option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">Chips counted</span>
          <input
            :value="displayAmount" type="text" inputmode="numeric" class="ff"
            @input="e => (amountInput = parseAmountInput(e.target.value))"
          />
          <span class="field-hint">The player's seat here is closed and they're seated at the other table.</span>
        </label>
        <p v-if="error" class="form-error">{{ error }}</p>
        <div class="actions">
          <button class="btn btn--secondary" type="button" :disabled="submitting" @click="emit('close')">Cancel</button>
          <button class="btn btn--primary" type="submit" :disabled="submitting">{{ submitting ? 'Moving…' : 'Move' }}</button>
        </div>
      </form>
    </div>
  </div>
</template>

<style scoped>
.overlay { position: fixed; inset: 0; background: rgba(20, 25, 32, 0.5); display: flex; align-items: center; justify-content: center; z-index: 100; }
.dialog { width: 400px; max-width: 92vw; box-shadow: var(--shadow-md); padding: 24px; }
.head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 16px; }
.eyebrow { font-size: 11px; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase; color: var(--text-tertiary); }
.close-btn { border: none; background: none; font-size: 22px; line-height: 1; color: var(--text-tertiary); cursor: pointer; flex-shrink: 0; }
.form { display: flex; flex-direction: column; gap: 14px; }
.field { display: flex; flex-direction: column; gap: 6px; }
.field-label { font-size: 12px; font-weight: 600; color: var(--text-secondary); }
.field-hint { font-size: 11.5px; color: var(--text-tertiary); line-height: 1.4; }
.ff { height: var(--control-row-min); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); padding: 0 12px; font-size: 14px; color: var(--text-primary); background: var(--surface); }
.ff:focus { outline: none; border-color: var(--accent); }
.actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 4px; }
</style>
