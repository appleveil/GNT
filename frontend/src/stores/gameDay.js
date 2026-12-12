/**
 * src/stores/gameDay.js
 *
 * The currently open game-day (or null). Almost every Cashier screen is
 * scoped to this — the Players list, chip/payment entry, payouts — so it's
 * fetched once here and shared, not re-fetched by every view that needs it.
 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import api from '@/api/axios'
import { useToast } from '@/composables/useToast'
import { useAuthStore } from '@/stores/auth'

export const useGameDayStore = defineStore('gameDay', () => {
  const current = ref(null) // GameDay object, or null if none is open
  const loading = ref(false)
  const toast = useToast()
  const auth = useAuthStore()

  // Several games can be open at once (2026-12-12). A Cashier works exactly one of them —
  // the server remembers the pick; everyone else just switches which one they're looking at.
  const openGames = ref([]) // every open game-day
  const assignedId = ref(null) // the Cashier's picked game-day, if any
  const selectedId = ref(Number(localStorage.getItem('gameDay.selected')) || null) // non-Cashier view choice

  const isOpen = computed(() => !!current.value)
  const isCashier = computed(() => auth.user?.role === 'CASHIER')
  // A Cashier with several open games and none picked yet must choose before anything else.
  const needsPick = computed(() => isCashier.value && !current.value && openGames.value.length > 1)
  const hasSeveralOpen = computed(() => openGames.value.length > 1)
  const isPoker = computed(() => current.value?.is_poker !== false)

  function gameLabel(g) {
    if (!g) return ''
    return [g.table_name || g.game_name, `Game-Day #${g.number}`].filter(Boolean).join(' · ')
  }

  async function fetchOpenGames({ silent = false } = {}) {
    try {
      const { data } = await api.get('/game-days/open-games/', { silent })
      openGames.value = data.results
      assignedId.value = data.assigned
    } catch (err) {
      if (!silent) throw err
    }
  }

  // Cashier: tell the server which game this cashier is working. Others: remember the choice locally.
  async function chooseGame(id) {
    if (isCashier.value) {
      const { data } = await api.post(`/game-days/${id}/work-here/`)
      current.value = data
      assignedId.value = id
    } else {
      selectedId.value = id
      localStorage.setItem('gameDay.selected', String(id))
      current.value = openGames.value.find(g => g.id === id) || current.value
    }
  }

  // `silent` (background poll, 2026-12-12): no loading flag, no activity bar, no error toast —
  // the last known game-day stays on screen if a poll fails on a bad connection.
  async function fetchCurrent({ silent = false } = {}) {
    if (!silent) loading.value = true
    try {
      const { data } = await api.get('/game-days/current/', { silent })
      current.value = data
      await fetchOpenGames({ silent: true })
      // Owner/Accountant/Floor Manager: keep looking at the game they last chose, if it's still open.
      if (!isCashier.value && selectedId.value) {
        const chosen = openGames.value.find(g => g.id === selectedId.value)
        if (chosen) current.value = chosen
      }
    } catch (err) {
      if (silent) return
      // Found live 2026-09-14: this had no catch at all, so a failed call
      // here silently left `current` as null — indistinguishable from "no
      // game-day is actually open" to whoever's looking at the screen. A
      // toast here covers every caller uniformly, including AppShell's
      // fire-and-forget onMounted call and any view that doesn't wrap this
      // in its own try/catch; callers that DO have their own handling still
      // get the rethrow to act on.
      toast.error('Could not check whether a game-day is open — try refreshing.')
      throw err
    } finally {
      if (!silent) loading.value = false
    }
  }

  return {
    current, loading, isOpen, fetchCurrent,
    openGames, assignedId, needsPick, hasSeveralOpen, isPoker, isCashier,
    fetchOpenGames, chooseGame, gameLabel,
  }
})
