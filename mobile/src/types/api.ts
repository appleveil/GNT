/** Shapes returned by the backend (DRF serializers). Money arrives as decimal strings. */

export type DashboardTotals = {
  total_outstanding_from_players: string;
  total_outstanding_to_players: string;
  debtor_count: number;
  creditor_count: number;
  main_account_balance?: string;
  total_rake_this_month?: string;
  deals_roi_this_month?: string;
};

/** A closed game-day's frozen totals (GameDaySummary); null on the GameDay while it is open. */
export type GameDaySummary = {
  num_players: number;
  chips_out_total: string;
  chips_in_total: string;
  rake_total: string;
  tips_total: string;
  /** chips out − chips in − rake − tips: positive = deficit (chips still out), negative = excess returned. */
  chips_variance: string;
  total_payments: string;
  game_balance: string;
};

export type GameDay = {
  id: number;
  number: number;
  status: 'OPEN' | 'CLOSED';
  started_at: string;
  ended_at: string | null;
  table: number | null;
  summary?: GameDaySummary | null;
  /** Several games can be open at once (2026-12-12). */
  night?: string | null;
  game_name?: string | null;
  game_kind?: 'POKER' | 'TABLE_GAME' | 'SLOTS' | 'OTHER';
  table_name?: string | null;
  is_poker?: boolean;
};

/** A player seated at a game-day (GET /game-days/{id}/players/). */
export type SeatedPlayer = { id: number; display_name: string; account_code: string };

/** A row of GET /deals/ledger/: one game-day that had Stake and Profit Split activity. */
export type DealsLedgerDay = {
  game_day_id: number;
  number: number;
  date: string;
  stake_total: string;
  roi_total: string;
  /** stake − roi: negative = the house came out ahead that night. */
  net: string;
};

/** A row of GET /deals/ledger/{game_day}/: one player's deal for that night. */
export type DealsLedgerRow = {
  player_id: number;
  player_name: string;
  chips: string;
  arrangement_id: number;
  house_stake_pct: string;
  payout_split_method: 'STAKE_RATIO' | 'CUSTOM_RATIO' | 'FIXED';
  custom_ratio_pct: string | null;
  fixed_amount: string | null;
  spa: string;
  cash_out: string;
  roi: string;
};

export type Table = { id: number; name: string; game: number };

/** A table with its editable limits (GET /tables/). Blank (null) limits mean "no override" / "no cap". */
export type GameTable = Table & {
  default_buy_in: string;
  rake_percentage: string | null;
  small_blind: string | null;
  big_blind: string | null;
  max_players: number | null;
  max_chips_issuable: string | null;
};

export type Game = { id: number; name: string };

/** GET /club-settings/ — the Owner can write every field (PATCH, partial). */
export type ClubSettings = {
  require_approval_open_game_day: boolean;
  require_approval_close_game_day: boolean;
  require_approval_issue_chips: boolean;
  require_approval_return_chips: boolean;
  require_approval_add_tip: boolean;
  require_approval_add_rake: boolean;
  payout_auto_approve_threshold: string;
  owner_dashboard_game_day_enabled: boolean;
  cashier_can_initiate_payout: boolean;
  observe_min_player_time: boolean;
  min_player_time_minutes: number;
  track_away_from_table: boolean;
  away_max_minutes: number;
  auto_issue_buy_in_on_seating: boolean;
  /** Which result the Deals list shows: the present deal only, or every deal the player has had. */
  deals_list_scope: 'CURRENT' | 'LIFETIME';
  /** Platform plan features (read-only; set from the platform portal). A missing key means on. */
  features?: Record<string, boolean>;
};

export type ConversionRate = {
  id: number;
  currency: 'USD' | 'GBP' | 'EUR' | 'OTHER' | string;
  rate_to_naira: string;
  /** null = the standing rate; set = an override for that one game-day. */
  game_day: number | null;
  created_at: string;
};

export type StaffUser = { id: number; username: string; first_name: string; last_name: string; role: string; is_active: boolean };

/** A row of GET /activity-log/ (paginated: { count, results }). */
export type ActivityLogEntry = {
  id: number;
  actor: number | null;
  actor_name: string;
  action: string;
  action_display: string;
  summary: string;
  created_at: string;
};

export type BankAccount = {
  id: number;
  bank_name: string;
  bank_code: string;
  account_number: string;
  account_name: string;
  is_default: boolean;
};

/** A Paystack bank from GET /payments/banks/. */
export type Bank = { name: string; code: string; active: boolean; currency: string; country: string };

export type Player = {
  id: number;
  display_name: string;
  account_code: string;
  account_codes?: string[];
  card_number?: string | null;
  balance: string;
  chips_limit: string | null;
  is_active: boolean;
  bank_accounts: BankAccount[];
};

/** A row of GET /game-days/{id}/players/{pid}/ledger/ — a Transaction plus its signed amount and running balance. */
export type LedgerRow = Transaction & {
  signed_amount: string;
  running_balance: string;
  /** The Stake and Profit Split deal this row belongs to (SPA Out / SPA In rows), else null. */
  profit_split_arrangement?: number | null;
};

export type TransactionStatus = 'PENDING_APPROVAL' | 'APPROVED' | 'POSTED' | 'REJECTED' | 'TRANSFER_FAILED' | string;

export type Transaction = {
  id: number;
  type: string;
  status: TransactionStatus;
  amount: string;
  requested_amount: string | null;
  player: number | null;
  created_at: string;
  approved_by: number | null;
  recorded_by_name?: string | null;
  is_voided: boolean;
  void_reason?: string | null;
  notes?: string;
};

export type ProfitSplitArrangement = {
  id: number;
  player: number;
  house_stake_pct: string;
  cap_amount: string;
  reset_cadence: 'ONE_OFF' | 'PER_GAME' | 'INDEFINITE';
  ends_at: string | null;
  max_resets: number | null;
  max_cumulative_value: string | null;
  payout_basis: 'BEFORE_BUYIN' | 'AFTER_BUYIN';
  payout_split_method: 'STAKE_RATIO' | 'CUSTOM_RATIO' | 'FIXED';
  custom_ratio_pct: string | null;
  fixed_amount: string | null;
  fixed_offset: string | null;
  is_active: boolean;
  created_at: string;
};

/** GET /deals/profit-split/{player}/ — null when the player has no active arrangement. */
export type ProfitSplitStatus = {
  arrangement: ProfitSplitArrangement;
  covered_this_period: string;
  cumulative_covered: string;
  /** What the house has taken back from this deal (its payout cuts, "SPA In"). */
  cumulative_returned: string;
  /** Returns − stake covered: positive = in profit, negative = at a loss. */
  net_result: string;
  /** Net exposure (stake covered − payout cuts, ≥ 0) for Indefinite deals; gross covered otherwise. */
  at_risk: string;
  available_stake_this_period: string;
  is_exhausted: boolean;
  exhausted_reason: string | null;
};

/** A row of GET /deals/profit-split/active/: the arrangement plus its whole-life result. */
export type ActiveDeal = ProfitSplitArrangement & {
  stake_total: string;
  return_total: string;
  /** Returns − stake: positive = in profit, negative = at a loss. */
  net: string;
  /** net as a % of stake covered; null when no stake has been covered (payout-only deal, or no activity yet). */
  net_pct: string | null;
};
