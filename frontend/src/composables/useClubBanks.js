import { ref, computed } from 'vue'
import api from '@/api/axios'

// The club's receiving bank accounts (Transfer / POS). Shared across modals and
// cached for the session; call `load(true)` after the Owner edits them in Settings.
const banks = ref([])
let loaded = false

export function useClubBanks() {
  async function load(force = false) {
    if (loaded && !force) return
    try {
      const { data } = await api.get('/club-bank-accounts/')
      banks.value = (Array.isArray(data) ? data : data.results || []).filter(b => b.is_active)
      loaded = true
    } catch {
      /* a failed load just means no picker; the server still enforces the rule */
    }
  }

  // Accounts usable for a payment type (PAYMENT_TRANSFER / PAYMENT_POS), else [].
  function optionsFor(type) {
    const flag = { PAYMENT_TRANSFER: 'for_transfer', PAYMENT_POS: 'for_pos' }[type]
    return flag ? banks.value.filter(b => b[flag]) : []
  }

  return { banks, load, optionsFor, bankLabel: b => `${b.bank_name} · ${b.account_number}${b.account_name ? ' · ' + b.account_name : ''}` }
}
