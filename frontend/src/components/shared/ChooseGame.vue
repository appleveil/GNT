<script setup>
/**
 * src/components/shared/ChooseGame.vue
 *
 * "Choose your game" (2026-12-12): several games can be open on one night, but a
 * Cashier works exactly one at a time. Lists every open game-day; picking one
 * tells the server (POST /game-days/<id>/work-here/) and loads that game. Also
 * used as the "Switch game" picker for everyone else, where it only changes
 * which game they're looking at.
 */
import { computed, ref } from 'vue'
import api from '@/api/axios'
import { useGameDayStore } from '@/stores/gameDay'
import { useAuthStore } from '@/stores/auth'
import { useClubSettingsStore } from '@/stores/clubSettings'
import { useToast } from '@/composables/useToast'
import { readApiError } from '@/utils/apiError'

defineProps({
  title: { type: String, default: 'Choose your game' },
  canOpen: { type: Boolean, default: false }, // offer "Open a new game" (multi_table clubs)
  opening: { type: Boolean, default: false },
})
const emit = defineEmits(['picked', 'open-new'])
const gameDay = useGameDayStore()
const auth = useAuthStore()
const clubSettings = useClubSettingsStore()
const toast = useToast()
const busyId = ref(null)

const KIND_LABEL = { POKER: 'Live poker', TABLE_GAME: 'Table game', SLOTS: 'Slots', OTHER: 'Game' }

// Another Cashier's live session on this game (the server enforces it; this just says so up front).
function takenBy(g) {
  if (!gameDay.isCashier || !clubSettings.current?.one_cashier_per_game) return null
  const other = (g.working_cashiers || []).find(w => w.id !== auth.user?.id)
  return other ? other.name : null
}

const canRelease = computed(() => auth.isOwner || auth.isFloorManager)
async function release(g, w) {
  if (!window.confirm(`Release ${w.name} from this game? They will have to choose a game again.`)) return
  try {
    await api.post(`/game-days/${g.id}/release-cashier/`, { cashier: w.id })
    toast.success(`${w.name} released.`)
    await gameDay.fetchOpenGames({ silent: true })
  } catch (err) {
    toast.error(readApiError(err, 'Could not release that Cashier.').message)
  }
}

async function pick(g) {
  busyId.value = g.id
  try {
    await gameDay.chooseGame(g.id)
    emit('picked', g)
  } catch (err) {
    toast.error(readApiError(err, 'Could not switch to that game.').message)
  } finally {
    busyId.value = null
  }
}
</script>

<template>
  <div class="card choose-game">
    <div class="eyebrow">{{ title }}</div>
    <p class="muted">
      Pick the game you are working{{ gameDay.isCashier ? ' — you can only work one at a time.' : '.' }}
      <template v-if="canOpen"> Or open a new game.</template>
    </p>
    <div class="game-list">
      <div v-for="g in gameDay.openGames" :key="g.id" class="game-item">
      <button
        type="button" class="game-row"
        :class="{ 'game-row--current': g.id === gameDay.current?.id }" :disabled="busyId !== null || !!takenBy(g)" @click="pick(g)"
      >
        <span class="game-name">{{ g.table_name || g.game_name || 'Game' }}</span>
        <span class="game-meta">{{ KIND_LABEL[g.game_kind] || 'Game' }} &middot; Game-Day #{{ g.number }}</span>
        <span v-if="g.id === gameDay.current?.id" class="game-tag">current</span>
        <span v-else-if="busyId === g.id" class="game-tag">…</span>
        <span v-else-if="takenBy(g)" class="game-tag">{{ takenBy(g) }} is working this</span>
      </button>
      <div v-if="canRelease && g.working_cashiers?.length" class="working">
        <span v-for="w in g.working_cashiers" :key="w.id" class="working-chip">
          {{ w.name }} <button type="button" class="link-btn" @click="release(g, w)">Release</button>
        </span>
      </div>
      </div>
    </div>
    <button v-if="canOpen" class="btn btn--secondary" type="button" :disabled="opening || busyId !== null" @click="emit('open-new')">
      {{ opening ? 'Loading…' : 'Open a new game' }}
    </button>
  </div>
</template>

<style scoped>
.choose-game { display: flex; flex-direction: column; gap: 12px; }
.game-list { display: flex; flex-direction: column; gap: 8px; }
.game-row {
  display: grid; grid-template-columns: 1fr auto; gap: 2px 12px; text-align: left; padding: 12px 14px;
  border: 1px solid var(--border, #d8d8d8); border-radius: 10px; background: var(--surface, #fff); cursor: pointer;
}
.game-item { display: flex; flex-direction: column; gap: 4px; }
.working { display: flex; flex-wrap: wrap; gap: 8px; font-size: 13px; color: var(--muted, #6b6b6b); padding: 0 4px; }
.link-btn { background: none; border: 0; padding: 0 2px; color: var(--accent, #2f6f4e); cursor: pointer; text-decoration: underline; font-size: 13px; }
.game-row:disabled { opacity: 0.6; cursor: default; }
.game-row--current { border-color: var(--accent, #2f6f4e); }
.game-name { font-weight: 600; }
.game-meta { grid-column: 1; color: var(--muted, #6b6b6b); font-size: 13px; }
.game-tag { grid-row: 1 / span 2; grid-column: 2; align-self: center; font-size: 12px; color: var(--muted, #6b6b6b); }
</style>
