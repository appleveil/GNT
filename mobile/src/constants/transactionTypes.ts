/**
 * Labels and amount tones for Transaction.type — ported from
 * frontend/src/constants/transactionTypes.js (keep in sync with it and with
 * backend/gaming/models.py's Transaction.Type). 'debit' reads red (chips out,
 * money leaving the player's favour), 'credit' green (money coming back in).
 */
export type AmountTone = 'debit' | 'credit';

export const TRANSACTION_TYPES: Record<string, { label: string; tone?: AmountTone }> = {
  CHIPS_OUT: { label: 'Chips Out', tone: 'debit' },
  CHIPS_IN: { label: 'Return Chips' },
  PAYMENT_CASH: { label: 'Cash Payment', tone: 'credit' },
  PAYMENT_TRANSFER: { label: 'Transfer', tone: 'credit' },
  PAYMENT_POS: { label: 'POS Payment', tone: 'credit' },
  PAYMENT_DEAL: { label: 'Deal', tone: 'credit' },
  PAYOUT: { label: 'Payout' },
  WRITE_OFF: { label: 'Write-off' },
  RAKE: { label: 'Rake' },
  TIP: { label: 'Tip' },
  DEAL_TRANSFER_OUT: { label: 'Deal Transfer (out)', tone: 'debit' },
  DEAL_TRANSFER_IN: { label: 'Deal Transfer (in)', tone: 'credit' },
  PROFIT_SPLIT_STAKE: { label: 'SPA Out', tone: 'credit' },
  PROFIT_SPLIT_RETURN: { label: 'SPA In', tone: 'debit' },
  PLAYER_BALANCE_IN: { label: 'Player balance', tone: 'credit' },
  PLAYER_BALANCE_OUT: { label: 'Player balance (carried forward)', tone: 'debit' },
};

export const typeLabel = (type: string) => TRANSACTION_TYPES[type]?.label ?? type;
