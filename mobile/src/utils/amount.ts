/**
 * Whole-Naira amount fields keep a plain digits-only string as state (what the
 * API wants) and show it comma-grouped. Port of frontend/src/utils/amountInput.js.
 */
export function formatAmountForDisplay(raw: string): string {
  return raw.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

export function parseAmountInput(typed: string): string {
  return typed.replace(/\D/g, '');
}
