<script setup>
/**
 * src/components/shared/ArrivalsBanner.vue
 *
 * Chips arriving from another table (2026-12-12): the destination's Cashier accepts
 * them, or sends them back with a reason (both rows are voided and the player returns
 * to the other table). The game can't be closed while any arrival is waiting.
 */
import { ref } from 'vue'
import api from '@/api/axios'
import { useGameDayStore } from '@/stores/gameDay'
import { useToast } from '@/composables/useToast'
import { readApiError } from '@/utils/apiError'

const emit = defineEmits(['changed'])
const gameDay = useGameDayStore()
const toast = useToast()
const busy = ref(null)

const N = v => Number(v).toLocaleString()

async function accept(a) {
  busy.value = a.id
  try {
    await api.post(`/game-days/${gameDay.current.id}/accept-arrival/`, { transaction: a.id })
    await gameDay.fetchCurrent({ silent: true })
    emit('changed')
  } catch (err) {
    toast.error(readApiError(err, 'Could not accept the move.').message)
  } finally {
    busy.value = null
  }
}

async function sendBack(a) {
  const reason = window.prompt(`Why is ${a.player_name}'s move being sent back?`)
  if (!reason || !reason.trim()) return
  busy.value = a.id
  try {
    await api.post(`/game-days/${gameDay.current.id}/send-back/`, { transaction: a.id, reason })
    await gameDay.fetchCurrent({ silent: true })
    emit('changed')
  } catch (err) {
    toast.error(readApiError(err, 'Could not send the move back.').message)
  } finally {
    busy.value = null
  }
}
</script>

<template>
  <div v-if="gameDay.current?.pending_arrivals?.length" class="arrivals card">
    <div v-for="a in gameDay.current.pending_arrivals" :key="a.id" class="arrival">
      <span>
        <strong>{{ a.player_name }}</strong> arriving from {{ a.from_label }} with <strong>&#8358;{{ N(a.amount) }}</strong> in chips
      </span>
      <span class="arrival-actions">
        <button class="btn btn--primary" type="button" :disabled="busy === a.id" @click="accept(a)">Accept</button>
        <button class="btn btn--secondary" type="button" :disabled="busy === a.id" @click="sendBack(a)">Send back</button>
      </span>
    </div>
  </div>
</template>

<style scoped>
.arrivals { display: flex; flex-direction: column; gap: 8px; margin-bottom: 12px; border-left: 3px solid var(--accent); }
.arrival { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.arrival-actions { display: flex; gap: 8px; }
</style>
